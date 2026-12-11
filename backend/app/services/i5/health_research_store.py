"""R-153 brick 2b-2 - what an explicit «search it» health answer found is KEPT in the I5 library as a CANDIDATE.

Writer for ``health_research`` (2b-1). One finding = one ``KnowledgeUnit`` under the topic (``disease_or_health_condition`` + taxonomy
``web_research/<topic>``) with its ``KnowledgeProvenance`` (source site, url, date, tier). A stored finding is NEVER ELIGIBLE: it is
``REVIEW_REQUIRED`` / ``NOT_REVIEWED`` / ``DRAFT``, so chat retrieval (which serves ELIGIBLE units only) cannot reach it until the governed review
path (two independent sources, R-082) promotes it. Nothing about the user is stored: only the recognised health topic, the language, the
statement the source made (no dose, no prescription - already filtered by ``health_research.validate``) and the source.

Flag ``SEDI_HEALTH_RESEARCH_STORE_ENABLED`` (default OFF) and a per-day cap. Fail-open: any error rolls back its own savepoint and the chat answer
is untouched. Registered in ``know05/write_path_guard.ALLOWED_WRITER_FILES``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timedelta
from typing import Any, Sequence
from urllib.parse import urlparse

from backend.app import models
from backend.app.services.i5.enums import (
    ConflictState,
    EvidenceStrength,
    FreshnessState,
    KnowledgeType,
    KnowledgeUnitRuntimeEligibility,
    MedicalSafetyState,
    PublicationState,
    ReviewState,
)

logger = logging.getLogger(__name__)

STORE_FLAG = "SEDI_HEALTH_RESEARCH_STORE_ENABLED"
DAILY_CAP_ENV = "SEDI_HEALTH_RESEARCH_STORE_DAILY_CAP"
DEFAULT_DAILY_CAP = 100
DOMAIN = "health_education_web"
MEDICINE_DOMAIN = "medicine_information"  # R-177 step C: what a medicine web search found; a CANDIDATE (never eligible until reviewed), read only by the medicine path
EXERCISE_DOMAIN = "exercise_howto_web"  # R-158: how a home / sports move is done (own library domain; never ELIGIBLE until reviewed)
RETRIEVAL_METHOD = "health_research_web_search"
SOURCE_KEY_PREFIX = "web_research:"
MAX_STATEMENT_CHARS = 400


def enabled() -> bool:
    return os.getenv(STORE_FLAG, "").strip().lower() in {"1", "true", "yes", "on"}


def _daily_cap() -> int:
    try:
        return max(1, int(os.getenv(DAILY_CAP_ENV, "") or DEFAULT_DAILY_CAP))
    except ValueError:
        return DEFAULT_DAILY_CAP


def _host(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _statement(topic: str, item: dict) -> str:
    fact = " ".join(str(item.get("fact") or "").split())
    return f"{topic}: {fact}"[:MAX_STATEMENT_CHARS]


def _dedupe_key(topic: str, url: str, fact: str = "") -> str:
    """One finding per (topic, page); the medicine lane stores SEVERAL distinct facts from one page, so its key also carries the fact text (Codex P2, PR 295)."""
    tail = f"|{' '.join(fact.split()).lower()}" if fact else ""
    return hashlib.sha256(f"r153:web_research:{topic.strip().lower()}|{url.split('#')[0]}{tail}".encode("utf-8")).hexdigest()  # the lane is part of the topic text («plank» vs a condition)


def _stored_today(db: Any) -> int:
    since = datetime.utcnow() - timedelta(days=1)
    return (
        db.query(models.KnowledgeProvenance)
        .filter(models.KnowledgeProvenance.retrieval_method == RETRIEVAL_METHOD, models.KnowledgeProvenance.created_at >= since)
        .count()
    )


def _source_profile(db: Any, host: str) -> models.GovernedSourceProfile:
    from backend.app.services.i5.know01.registry_service import ensure_gsp

    return ensure_gsp(db, canonical_key=f"{SOURCE_KEY_PREFIX}{host}", locator=f"https://{host}/")


def requester_ref(user_id: Any) -> str:
    """R-180: WHO asked, as a pseudonymous reference («u-» + 12 hex of an HMAC-SHA256 keyed with a deployment secret). The raw user id and the user's name never
    enter the shared library. Codex P2, PR 302: with NO secret available the reference is EMPTY (no attribution) - never a public-constant hash of the id."""
    try:
        if user_id in (None, "", 0):
            return ""
        import hmac

        secret = os.getenv("SEDI_LIBRARY_REF_SALT", "")
        if not secret:
            from backend.app.core.security import SECRET_KEY as secret  # the server's existing signing secret: nothing new to configure, never printed
        if not secret:
            return ""
        return "u-" + hmac.new(str(secret).encode("utf-8"), f"sedi-library-ref-v1:{int(user_id)}".encode("utf-8"), hashlib.sha256).hexdigest()[:12]
    except Exception:  # noqa: BLE001
        return ""


def store_findings(db: Any, topic: str, language: str, results: Sequence[dict], lane: str = "health", requested_by: Any = None, reason: str = "") -> int:
    """Store the validated findings of one search as candidates. Returns how many NEW units were written (0 when off / capped / failed).
    R-180: every kept unit records WHO asked (pseudonymous ``requested_by``) and WHY (a short fixed ``reason`` code, never the user's words) in its provenance."""
    try:
        if db is None or not enabled() or not topic or not results:
            return 0
        domain = EXERCISE_DOMAIN if lane == "exercise" else MEDICINE_DOMAIN if lane == "medicine" else DOMAIN
        room = _daily_cap() - _stored_today(db)
        written = 0
        for item in results:
            if written >= room:
                break
            url = str(item.get("source_url") or "").strip()
            host = _host(url)
            if not host or not str(item.get("fact") or "").strip():
                continue
            dedupe = _dedupe_key(topic, url, str(item.get("fact") or "") if lane == "medicine" else "")
            if db.query(models.KnowledgeUnit).filter_by(deduplication_key=dedupe).first() is not None:
                continue
            statement = _statement(topic, item)
            with db.begin_nested():  # a failed row never disturbs the chat transaction
                source = _source_profile(db, host)
                ku = models.KnowledgeUnit(
                    canonical_unit_id=dedupe[:32],
                    immutable_version_id="v1",
                    domain=domain,
                    topic_taxonomy=(f"web_research/exercise/{topic.strip().lower()}" if lane == "exercise" else f"web_research/medicine/{topic.strip().lower()}" if lane == "medicine" else f"web_research/{topic.strip().lower()}")[:256],
                    disease_or_health_condition=topic.strip()[:256],
                    language=(language or "en")[:32],
                    knowledge_type=KnowledgeType.FACT.value,
                    normalized_statement=statement,
                    evidence_strength=EvidenceStrength.UNKNOWN.value,
                    medical_safety_state=MedicalSafetyState.UNKNOWN.value,
                    conflict_state=ConflictState.NONE.value,
                    freshness_state=FreshnessState.CURRENT.value,
                    review_state=ReviewState.NOT_REVIEWED.value,
                    publication_state=PublicationState.DRAFT.value,
                    runtime_eligibility=KnowledgeUnitRuntimeEligibility.REVIEW_REQUIRED.value,
                    provenance_complete=False,
                    canonical_hash=hashlib.sha256(statement.encode("utf-8")).hexdigest(),
                    deduplication_key=dedupe,
                    hash_algorithm="SHA-256",
                    canonicalization_version="v1",
                )
                db.add(ku)
                db.flush()
                db.add(
                    models.KnowledgeProvenance(
                        knowledge_unit_id=ku.id,
                        source_profile_id=source.id,
                        source_document_id=url[:128],
                        source_version_id=str(item.get("observed_date") or "")[:40] or None,
                        retrieval_method=RETRIEVAL_METHOD,
                        access_route="PUBLIC_WEB_SEARCH",
                        content_hash=hashlib.sha256(statement.encode("utf-8")).hexdigest(),
                        extraction_process="health_research_validate_v1",
                        normalization_process="health_research_store_v1",
                        attribution_data=json.dumps(
                            {
                                "url": url,
                                "site": host,
                                "title": str(item.get("title") or "")[:120],
                                "observed_date": str(item.get("observed_date") or "")[:40],
                                "tier": int(item.get("tier") or 2),
                                "raw_retention": "DENIED",
                                "requested_by": requester_ref(requested_by),
                                "reason": str(reason or "")[:60],
                                "needs": "two_independent_sources_and_review",
                            },
                            sort_keys=True,
                            ensure_ascii=False,
                        ),
                    )
                )
            written += 1
        return written
    except Exception:  # noqa: BLE001 - optional enrichment; the chat must never break
        logger.warning("health_research_store failed", exc_info=True)
        return 0
