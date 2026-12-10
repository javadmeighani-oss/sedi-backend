"""SCIS → I5 runtime retrieval adapter (Phase1 hybrid foundation).

Canonical governed path: SCIS HYBRID (lexical + KCE 1024 semantic) with
KnowledgeUnit revalidation. OpenAI failure → SAFE_CANONICAL_LEXICAL.
Stage17 rag_embeddings and Cohere are never used here.
"""

from __future__ import annotations

from typing import Any, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from backend.app.services.i5.know02.taxonomy import resolve_verified_concept_authority
from backend.app.services.i5.runtime_eligibility_gate import evaluate_knowledge_unit_eligibility
from backend.app.services.i5.enums import KnowledgeUnitRuntimeEligibility
from backend.app.services.i5.runtime_knowledge_retrieval import RetrievedKnowledgeItem
from backend.app.services.scis import RESULT_LABEL_GOVERNED
from backend.app.services.scis.contracts import FallbackState, RetrievalMode, ScisRetrievalRequest
from backend.app.services.scis.embedding.providers import (
    ScisEmbeddingProvider,
    resolve_product_governed_embedding,
)
from backend.app.services.scis.retrieval import retrieve
from backend.app.services.scis.serving_text_guard import pick_servable_statement

# Bounded serving context (chars per evidence statement).
MAX_SERVING_CONTEXT_CHARS = 600
DEFAULT_SERVING_TOP_K = 5
# R-074 step 2: the chat may ask for more governed units than the default (ceiling, not the default).
MAX_SERVING_TOP_K = 10
# Concept authority may look past the serving cap, but never past this bound.
CONCEPT_AUTHORITY_CANDIDATE_TOP_K = 8

# Phase1 supported languages for governed semantic/hybrid retrieval.
_SUPPORTED_LANG_ROOTS = frozenset({"fa", "en", "ar"})
_SUPPORTED_LANG_ALIASES = frozenset(
    {
        "fa",
        "en",
        "ar",
        "persian",
        "farsi",
        "arabic",
        "fa-ir",
        "en-us",
        "en-gb",
        "ar-sa",
        "ar-eg",
    }
)


class UnsupportedGovernedLanguageError(ValueError):
    """Governed semantic/hybrid retrieval refused for unsupported language."""

    def __init__(self, language: str) -> None:
        self.language = language
        super().__init__(f"UNSUPPORTED_GOVERNED_LANGUAGE:{language}")


def normalize_governed_language(language: Optional[str]) -> str:
    if language is None or not str(language).strip():
        return "en"
    return str(language).strip().lower()


def is_supported_governed_language(language: Optional[str]) -> bool:
    lang = normalize_governed_language(language)
    if lang in _SUPPORTED_LANG_ALIASES:
        return True
    root = lang.split("-", 1)[0]
    return root in _SUPPORTED_LANG_ROOTS


def _lang_matches(item_lang: Optional[str], filter_lang: Optional[str]) -> bool:
    if not filter_lang:
        return True
    fl = filter_lang.strip().lower()
    il = (item_lang or "").strip().lower()
    if not fl:
        return True
    if not il:
        return False
    return il == fl or il.startswith(fl) or fl.startswith(il[:2])


def filter_scis_evidence_for_governed_boundary(
    db: Session,
    evidence: Sequence[Any],
    *,
    language: Optional[str],
    authorized_ku_ids: Optional[set[int]],
    domain: Optional[str] = None,
) -> List[Any]:
    """Shared language/concept boundary for SCIS evidence.

    R-177 step B (Codex P2, PR 294): medicine-lane units (medicine_information / dietary_supplements / herbal_products) are dropped here unless the caller
    names a medicine domain, so EVERY SCIS consumer is covered by the one choke point.

    authorized_ku_ids is None when no verified concept authority exists:
    keep the historical same-language gate (KU language or evidence language).
    An empty set is fail-closed (zero linked KUs): keep nothing.
    A non-empty set keeps only those KU ids and may cross languages.
    """
    if authorized_ku_ids is not None and not authorized_ku_ids:
        return []
    from backend.app import models

    ku_ids = [e.knowledge_unit_id for e in evidence if e.knowledge_unit_id is not None]
    units: dict[int, Any] = {}
    if ku_ids:
        for ku in db.query(models.KnowledgeUnit).filter(models.KnowledgeUnit.id.in_(ku_ids)).all():
            units[int(ku.id)] = ku
    kept: List[Any] = []
    for ev in evidence:
        if ev.knowledge_unit_id is None:
            continue
        ku = units.get(int(ev.knowledge_unit_id))
        if ku is None:
            continue
        ku_id = int(ev.knowledge_unit_id)
        from backend.app.services.i5.governed_medicine_info_eligibility import excluded_from_general_retrieval

        if excluded_from_general_retrieval(str(ku.domain), domain):
            continue
        if authorized_ku_ids is not None:
            if ku_id not in authorized_ku_ids:
                continue
        elif not _lang_matches(str(ku.language), language) and not _lang_matches(ev.language, language):
            continue
        kept.append(ev)
    return kept


def _map_evidence_to_items(
    db: Session,
    evidence: Sequence[Any],
    *,
    language: Optional[str],
    domain: Optional[str],
    top_k: int,
    mode_tag: str,
    authorized_ku_ids: Optional[set[int]] = None,
) -> List[RetrievedKnowledgeItem]:
    from backend.app import models

    evidence = filter_scis_evidence_for_governed_boundary(
        db,
        evidence,
        language=language,
        authorized_ku_ids=authorized_ku_ids,
        domain=domain,
    )
    ku_ids = [e.knowledge_unit_id for e in evidence if e.knowledge_unit_id is not None]
    units: dict[int, Any] = {}
    if ku_ids:
        for ku in db.query(models.KnowledgeUnit).filter(models.KnowledgeUnit.id.in_(ku_ids)).all():
            units[int(ku.id)] = ku

    items: List[RetrievedKnowledgeItem] = []
    seen_canon: set[str] = set()
    for ev in evidence:
        if ev.knowledge_unit_id is None:
            continue
        ku = units.get(int(ev.knowledge_unit_id))
        if ku is None:
            continue
        if domain and str(ku.domain) != domain:
            continue
        from backend.app.services.i5.governed_medicine_info_eligibility import excluded_from_general_retrieval

        if excluded_from_general_retrieval(str(ku.domain), domain):  # R-177 step B (Codex P2, PR 294): the medicine lane is read only by a caller naming its domain
            continue
        if evaluate_knowledge_unit_eligibility(ku) != KnowledgeUnitRuntimeEligibility.ELIGIBLE:
            continue
        if str(ku.runtime_eligibility) != KnowledgeUnitRuntimeEligibility.ELIGIBLE.value:
            continue
        if not bool(ku.provenance_complete):
            continue
        if getattr(ku, "retraction_reason", None):
            continue
        pub = str(getattr(ku, "publication_state", "") or "")
        if pub in {"SUPERSEDED", "WITHDRAWN"}:
            continue
        if not ev.immutable_version_id:
            continue
        canon = str(ku.canonical_unit_id)
        if canon in seen_canon:
            continue

        # R-044: serve only text that is knowledge (not an extraction tag, a link list or a bare heading).
        # Prefer the retrieved chunk, else the unit's own statement; skip the evidence (keeping the slot for real
        # content) when neither is fit. Filter only - nothing is deleted and no gate is relaxed.
        statement = pick_servable_statement(ev.content, str(ku.normalized_statement or ""))
        if statement is None:
            continue
        seen_canon.add(canon)
        if len(statement) > MAX_SERVING_CONTEXT_CHARS:
            statement = statement[: MAX_SERVING_CONTEXT_CHARS - 1].rstrip() + "…"

        prov = ev.provenance
        rank = int(ev.fusion_rank or ev.lexical_rank or ev.vector_rank or (len(items) + 1))
        branch = str(getattr(ev, "retrieval_branch", None) or "lexical")
        items.append(
            RetrievedKnowledgeItem(
                knowledge_unit_id=int(ku.id),
                canonical_unit_id=canon,
                immutable_version_id=str(ev.immutable_version_id),
                memory_item_id=f"SCIS_KCE:{int(ev.chunk_id)}",
                memory_row_id=0,
                source_profile_id=getattr(prov, "source_profile_id", None),
                provenance_id=None,
                raw_evidence_id=getattr(prov, "raw_evidence_id", None),
                domain=str(ku.domain),
                language=str(ku.language),
                topic_taxonomy=getattr(ku, "topic_taxonomy", None),
                normalized_statement=statement,
                evidence_strength=str(ku.evidence_strength),
                freshness_state=str(ku.freshness_state),
                conflict_state=str(ku.conflict_state),
                medical_safety_state=str(ku.medical_safety_state),
                runtime_eligibility=str(ku.runtime_eligibility),
                rank_score=max(1, 1000 - rank),
                inclusion_reasons=[
                    RESULT_LABEL_GOVERNED,
                    mode_tag,
                    "KU_ELIGIBLE_MATRIX",
                    "PROVENANCE_COMPLETE",
                    "CANONICAL_KU_REVALIDATED",
                    f"CHUNK:{int(ev.chunk_id)}",
                    f"BRANCH:{branch}",
                ],
            )
        )
        if len(items) >= top_k:
            break
    return items


def _retry_via_english_query(db: Session, query: str, lang: str, **kwargs: Any) -> Optional[Tuple[List[RetrievedKnowledgeItem], dict]]:
    """English keyword alternatives (aspect first, different official names), merged across hits.

    Lexical search ANDs tokens and US/UK sources name conditions differently (ALS vs motor neurone
    disease), so each alternative is searched and distinct KUs are merged in alternative order.
    """
    from backend.app.services.i5.query_translation import translate_query_alternatives

    want = max(1, min(int(kwargs.get("limit") or DEFAULT_SERVING_TOP_K), MAX_SERVING_TOP_K))
    merged: List[RetrievedKnowledgeItem] = []
    seen: set = set()
    first_meta: Optional[dict] = None
    used: List[str] = []
    per_alt = 2  # round-robin: a few distinct KUs from each alternative (overview, symptoms, treatment…)
    for english in translate_query_alternatives(query or "", lang):
        items, meta = retrieve_scis_governed_runtime_items(db, english, language="en", _via_translation=True, **kwargs)
        added = 0
        for item in items:
            key = getattr(item, "knowledge_unit_id", None)
            if key in seen:
                continue
            seen.add(key)
            merged.append(item)
            added += 1
            if added >= per_alt or len(merged) >= want:
                break
        if added:
            used.append(english)
            first_meta = first_meta or meta
        if len(merged) >= want:
            break
    if not merged or first_meta is None:
        return None
    first_meta["cross_language_via_translation"] = True
    first_meta["translated_query_used"] = True
    first_meta["translated_queries_hit"] = used
    first_meta["language"] = lang
    first_meta["cross_language_authorized"] = True
    first_meta["mapped_item_count"] = len(merged[:want])
    return merged[:want], first_meta


def retrieve_scis_governed_runtime_items(
    db: Session,
    query: str,
    *,
    language: Optional[str] = None,
    domain: Optional[str] = None,
    limit: int = DEFAULT_SERVING_TOP_K,
    allow_network: bool = True,
    provider: Optional[ScisEmbeddingProvider] = None,
    force_mode: Optional[RetrievalMode] = None,
    alias_hints: Optional[Sequence[str]] = None,
    user_authorization_context: Optional[dict] = None,
    intent: Optional[str] = None,
    safety_classification: Optional[str] = None,
    request_trace_id: Optional[str] = None,
    allowed_knowledge_classes: Optional[Sequence[str]] = None,
    _via_translation: bool = False,
) -> Tuple[List[RetrievedKnowledgeItem], dict]:
    """Canonical governed I5 runtime: HYBRID when OpenAI available, else lexical.

    Unsupported language → raises UnsupportedGovernedLanguageError (fail-closed).
    alias_hints are NONAUTHORITATIVE retrieval hints only.
    user_authorization_context is boundary-only (SediRetrievalContext serialization);
    never elevates PERSONAL → GOVERNED and never mints I8/I9/I10.
    """
    lang = normalize_governed_language(language)
    if not is_supported_governed_language(lang):
        raise UnsupportedGovernedLanguageError(lang)

    top_k = max(1, min(int(limit), MAX_SERVING_TOP_K))
    hints = list(alias_hints or [])[:4]
    meta: dict = {
        "requested_mode": None,
        "effective_mode": None,
        "fallback_state": None,
        "authority_label": RESULT_LABEL_GOVERNED,
        "openai_failure_lexical_fallback": False,
        "cohere_used": False,
        "stage17_rag_embeddings_used": False,
        "alias_authority": "NONAUTHORITATIVE",
        "alias_hint_count": len(hints),
        "authorization_boundary_present": user_authorization_context is not None,
        "concept_authority_applied": False,
        "concept_key": None,
        "concept_id": None,
        "authorized_ku_count": 0,
        "cross_language_authorized": False,
    }

    authority = resolve_verified_concept_authority(db, query or "", lang)
    if authority is None and not _via_translation and not lang.startswith("en"):
        # D-017: no verified label for this topic -> English search query (hint only), evidence
        # still comes from governed English KUs. Falls through to the same-language path if empty.
        via = _retry_via_english_query(
            db, query, lang, domain=domain, limit=limit, allow_network=allow_network, provider=provider,
            force_mode=force_mode, alias_hints=alias_hints, user_authorization_context=user_authorization_context,
            intent=intent, safety_classification=safety_classification, request_trace_id=request_trace_id,
            allowed_knowledge_classes=allowed_knowledge_classes,
        )
        if via is not None:
            return via
    authorized_ku_ids: Optional[set[int]] = None
    if authority is not None:
        meta["concept_authority_applied"] = True
        meta["concept_key"] = authority.concept_key
        meta["concept_id"] = int(authority.concept_id)
        meta["authorized_ku_count"] = len(authority.knowledge_unit_ids)
        if not authority.knowledge_unit_ids:
            meta["fallback_state"] = FallbackState.NO_RESULTS.value
            meta["effective_mode"] = RetrievalMode.LEXICAL.value
            meta["retrieval_mode"] = RetrievalMode.LEXICAL.value
            meta["mapped_item_count"] = 0
            meta["scis_evidence_count"] = 0
            return [], meta
        authorized_ku_ids = set(authority.knowledge_unit_ids)
        if not str(lang).startswith("en"):
            # Cross-language: the verified concept's own EN labels are retrieval hints
            # (non-authoritative); results stay inside the concept's linked KUs.
            from backend.app.services.i5.know02.taxonomy import verified_label_texts

            for label in verified_label_texts(db, concept_id=int(authority.concept_id), language="en"):
                if len(hints) >= 4:
                    break
                if label not in hints:
                    hints.append(label)
            meta["alias_hint_count"] = len(hints)
            meta["concept_label_hints"] = True

    retrieve_top_k = top_k
    if authorized_ku_ids:
        retrieve_top_k = max(top_k, CONCEPT_AUTHORITY_CANDIDATE_TOP_K)

    if force_mode == RetrievalMode.LEXICAL:
        mode = RetrievalMode.LEXICAL
        prov = None
    else:
        resolved, mode_name = resolve_product_governed_embedding(
            allow_network=allow_network,
            provider=provider,
        )
        mode = RetrievalMode(mode_name) if force_mode is None else force_mode
        if force_mode == RetrievalMode.HYBRID and resolved is None:
            mode = RetrievalMode.LEXICAL
        elif force_mode is None:
            mode = RetrievalMode(mode_name)
        prov = resolved

    meta["requested_mode"] = (force_mode or mode).value
    meta["effective_mode"] = mode.value

    resp = retrieve(
        db,
        ScisRetrievalRequest(
            query_text=query or "",
            query_language=lang,
            target_domain=domain,
            intent=intent,
            safety_classification=safety_classification,
            top_k=retrieve_top_k,
            retrieval_mode=mode,
            allowed_knowledge_classes=tuple(allowed_knowledge_classes)
            if allowed_knowledge_classes is not None
            else ("GLOBAL_GOVERNED_KNOWLEDGE",),
            request_trace_id=request_trace_id,
            user_authorization_context=user_authorization_context,
        ),
        provider=prov,
        alias_hints=hints or None,
    )
    meta["fallback_state"] = getattr(resp.fallback_state, "value", str(resp.fallback_state))

    # OpenAI / embedding failure → SAFE_CANONICAL_LEXICAL (never Cohere / Stage17).
    # CASE04: if explicit negation blocked lexical FTS, do not re-run unsafe inversion.
    if mode == RetrievalMode.HYBRID and resp.fallback_state in {
        FallbackState.EMBEDDING_FAILURE,
        FallbackState.VECTOR_BACKEND_UNAVAILABLE,
        FallbackState.BOTH_BRANCHES_UNAVAILABLE,
    }:
        neg_blocked = int(
            (getattr(resp, "filtered_counts", None) or {}).get("negation_lexical_fail_closed") or 0
        )
        if neg_blocked:
            meta["negation_lexical_fail_closed"] = True
            meta["openai_failure_lexical_fallback"] = False
        else:
            meta["openai_failure_lexical_fallback"] = True
            if not resp.evidence or resp.fallback_state == FallbackState.EMBEDDING_FAILURE:
                resp = retrieve(
                    db,
                    ScisRetrievalRequest(
                        query_text=query or "",
                        query_language=lang,
                        target_domain=domain,
                        top_k=retrieve_top_k,
                        retrieval_mode=RetrievalMode.LEXICAL,
                    ),
                    alias_hints=hints or None,
                )
                meta["effective_mode"] = RetrievalMode.LEXICAL.value
                meta["fallback_state"] = getattr(resp.fallback_state, "value", str(resp.fallback_state))
                if int(
                    (getattr(resp, "filtered_counts", None) or {}).get("negation_lexical_fail_closed")
                    or 0
                ):
                    meta["negation_lexical_fail_closed"] = True
                    meta["openai_failure_lexical_fallback"] = False
    # Phase2-B CASE28 — sanitized SCIS observability (no raw query/chunk/vector/secrets).
    counts = dict(getattr(resp, "candidate_counts", None) or {})
    filtered = dict(getattr(resp, "filtered_counts", None) or {})
    timings = dict(getattr(resp, "timings_ms", None) or {})
    meta["retrieval_mode"] = meta["effective_mode"]
    meta["language"] = lang
    meta["provider"] = (
        getattr(prov, "provider_name", None)
        if prov is not None
        else ("none_lexical" if meta["effective_mode"] == RetrievalMode.LEXICAL.value else None)
    )
    if meta.get("openai_failure_lexical_fallback"):
        meta["provider"] = meta.get("provider") or "openai"
        meta["provider_failure"] = getattr(resp, "error_class", None) or "EMBEDDING_OR_VECTOR_FAILURE"
    else:
        meta["provider_failure"] = getattr(resp, "error_class", None)
    meta["lexical_count"] = int(counts.get("lexical_count") or counts.get("lexical_eligible") or 0)
    meta["semantic_count"] = int(counts.get("semantic_count") or counts.get("vector_eligible") or 0)
    meta["rrf_count"] = int(counts.get("rrf_count") or 0)
    meta["timings_ms"] = {
        k: float(v)
        for k, v in timings.items()
        if isinstance(k, str) and isinstance(v, (int, float))
    }
    meta["latency_ms"] = float(sum(meta["timings_ms"].values())) if meta["timings_ms"] else None
    # governance drop reasons: sanitized reason→count only (no content).
    meta["governance_drop_counts"] = {
        str(k): int(v) for k, v in filtered.items() if isinstance(v, (int, float))
    }
    meta["scis_evidence_count"] = len(getattr(resp, "evidence", None) or [])
    resp_obs = dict(getattr(resp, "observability", None) or {})
    meta["reranker"] = resp_obs.get("reranker") or "deterministic_post_rrf"
    meta["network_call_count"] = int(resp_obs.get("network_call_count") or getattr(prov, "network_call_count", 0) or 0)
    # Never promote PERSONAL → GOVERNED; authority label is always GOVERNED for SCIS plane.
    meta["authority_label"] = RESULT_LABEL_GOVERNED
    meta["cohere_used"] = False
    meta["stage17_rag_embeddings_used"] = False

    mode_tag = (
        "SCIS_HYBRID"
        if meta["effective_mode"] == RetrievalMode.HYBRID.value
        else "SCIS_LEXICAL"
    )
    items = _map_evidence_to_items(
        db,
        resp.evidence,
        language=language,
        domain=domain,
        top_k=top_k,
        mode_tag=mode_tag,
        authorized_ku_ids=authorized_ku_ids,
    )
    if authorized_ku_ids and not _via_translation and not lang.startswith("en") and len(items) < top_k:
        # Verified concept: add aspect-oriented evidence (symptoms/treatment/causes) from English keyword
        # queries, but only from the concept's own linked units — the authority boundary is unchanged.
        extra = _retry_via_english_query(
            db, query, lang, domain=domain, limit=limit, allow_network=allow_network, provider=provider,
            force_mode=force_mode, alias_hints=alias_hints, user_authorization_context=user_authorization_context,
            intent=intent, safety_classification=safety_classification, request_trace_id=request_trace_id,
            allowed_knowledge_classes=allowed_knowledge_classes,
        )
        if extra is not None:
            have = {getattr(i, "knowledge_unit_id", None) for i in items}
            for item in extra[0]:
                kid = getattr(item, "knowledge_unit_id", None)
                if kid in authorized_ku_ids and kid not in have:
                    items.append(item)
                    have.add(kid)
                if len(items) >= top_k:
                    break
            meta["authority_supplemented_by_translation"] = True
    meta["cross_language_authorized"] = any(
        not _lang_matches(item.language, language) for item in items
    )
    meta["mapped_item_count"] = len(items)
    return items, meta


def retrieve_scis_lexical_runtime_items(
    db: Session,
    query: str,
    *,
    language: Optional[str] = None,
    domain: Optional[str] = None,
    limit: int = DEFAULT_SERVING_TOP_K,
) -> List[RetrievedKnowledgeItem]:
    """Backward-compatible lexical-only entry (explicit LEXICAL force)."""
    items, _meta = retrieve_scis_governed_runtime_items(
        db,
        query,
        language=language,
        domain=domain,
        limit=limit,
        allow_network=False,
        force_mode=RetrievalMode.LEXICAL,
    )
    return items
