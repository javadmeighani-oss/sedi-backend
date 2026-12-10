"""Section 15-I2 — connected authorized context adapters (request-scoped)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from sqlalchemy.orm import Session

from backend.app.services.intelligence.context_types import (
    DEFAULT_CONTEXT_BUDGETS,
    SOURCE_SORT_RANK,
    USER_CONTEXT_PACK_UNSET,
    ConsentState,
    ContextBudgets,
    ContextItem,
    ContextProvenance,
    ContextSource,
    FreshnessState,
    SensitivityClass,
)

# Keys already injected by ConversationBrain._format_notification_context_block /
# Gate4 build_safe_chat_context. Unknown keys are ignored (no open dump).
SAFE_NOTIFICATION_LLM_KEYS = frozenset(
    {
        "category",
        "template_key",
        "risk_level",
        "source_type",
        "source_id",
        "notification_title",
        "notification_summary",
        "conversation_id",
        "interaction_source",
    }
)


def _utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _freshness(observed_at: Optional[datetime]) -> FreshnessState:
    # I2: no invented expiry; missing or present stamp → unknown without domain rule.
    return "unknown"


def _slug(text: str, *, max_len: int = 64) -> str:
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in text.strip().lower())
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned.strip("_")[:max_len] or "item"


_SENSITIVITY_RANK: dict[str, int] = {
    "low": 0,
    "medium": 1,
    "high": 2,
    "critical": 3,
}


def _normalized_row_sensitivity(row: Any) -> str:
    raw = getattr(row, "sensitivity_class", None)
    if raw is None:
        return ""
    return str(raw).strip().casefold()


def _effective_i6_sensitivity(
    domain_sensitivity: SensitivityClass, row: Any
) -> SensitivityClass:
    """Domain sensitivity is the floor; row high/critical may elevate, never downgrade."""
    effective: SensitivityClass = domain_sensitivity
    row_norm = _normalized_row_sensitivity(row)
    if row_norm in ("high", "critical"):
        if _SENSITIVITY_RANK[row_norm] > _SENSITIVITY_RANK.get(effective, 0):
            effective = row_norm  # type: ignore[assignment]
    return effective


def _row_epistemic_class(row: Any) -> Optional[str]:
    raw = getattr(row, "provenance_class", None)
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def _item(
    *,
    canonical_key: str,
    section: str,
    source: ContextSource,
    value: Any,
    display_text: str,
    owner_user_id: int,
    query_label: str,
    observed_at: Optional[datetime],
    sensitivity: SensitivityClass,
    may_send_to_llm: bool = True,
    consent: ConsentState = "legacy_scope",
    epistemic_class: Optional[str] = None,
    freshness: Optional[FreshnessState] = None,
    conflicted: bool = False,
) -> ContextItem:
    return ContextItem(
        canonical_key=canonical_key,
        section=section,  # type: ignore[arg-type]
        source=source,
        structured_value=value,
        display_text=display_text.strip()[:500],
        provenance=ContextProvenance(
            source=source,
            owner_user_id=owner_user_id,
            query_label=query_label,
        ),
        observed_at=_utc(observed_at),
        freshness=freshness if freshness is not None else _freshness(observed_at),
        sensitivity=sensitivity,
        consent=consent,
        may_send_to_llm=may_send_to_llm,
        sort_rank=SOURCE_SORT_RANK[source],
        epistemic_class=epistemic_class,
        conflicted=conflicted,
    )


# which context label each user-stated health key gets (a symptom episode is NOT family history - Codex P2, PR 195)
_STATED_HEALTH_LABELS = {
    "lab_results": "documented_lab_results",
    "prescribed_medications": "documented_prescribed_medications",
    "imaging_reports": "documented_imaging_reports",
    "screening_history": "stated_screening_history",
    "pain_log": "stated_pain_log",
    "medicines_shown": "documented_medicine_packs",
    "medicine_use": "stated_medicine_use",
    "symptom_episodes": "stated_symptom_episodes",
}


class ProfileContextAdapter:
    """Basic USER_CONTEXT profile fields + USER_PROFILE knowledge already on brain path."""

    def load(
        self,
        db: Session,
        *,
        authenticated_user_id: int,
        user_context_pack: Any = USER_CONTEXT_PACK_UNSET,
    ) -> list[ContextItem]:
        if user_context_pack is USER_CONTEXT_PACK_UNSET:
            from backend.app.services.user_context import UserContextService

            pack = UserContextService(db).get_user_context(authenticated_user_id)
        else:
            pack = user_context_pack

        items: list[ContextItem] = []
        if pack is not None:
            if getattr(pack, "preferred_name", None):
                items.append(
                    _item(
                        canonical_key="profile.preferred_name",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=pack.preferred_name,
                        display_text=f"preferred_name={pack.preferred_name}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserContextService.get_user_context",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
            if getattr(pack, "birth_year", None) is not None:
                items.append(
                    _item(
                        canonical_key="profile.birth_year",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=pack.birth_year,
                        display_text=f"birth_year={pack.birth_year}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserContextService.get_user_context",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
            if getattr(pack, "sex", None):
                items.append(
                    _item(
                        canonical_key="profile.sex",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=pack.sex,
                        display_text=f"sex={pack.sex}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserContextService.get_user_context",
                        observed_at=None,
                        sensitivity="high",
                    )
                )
            if getattr(pack, "addressing_preference", None):
                items.append(
                    _item(
                        canonical_key="profile.addressing_preference",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=pack.addressing_preference,
                        display_text=f"addressing={pack.addressing_preference}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserContextService.get_user_context",
                        observed_at=None,
                        sensitivity="low",
                    )
                )
            if getattr(pack, "height_cm", None) is not None:
                items.append(
                    _item(
                        canonical_key="profile.height_cm",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=pack.height_cm,
                        display_text=f"height_cm={pack.height_cm}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserContextService.get_user_context",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
            if getattr(pack, "weight_kg", None) is not None:
                items.append(
                    _item(
                        canonical_key="profile.weight_kg",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=pack.weight_kg,
                        display_text=f"weight_kg={pack.weight_kg}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserContextService.get_user_context",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )

        items.extend(
            self._load_user_profile_knowledge(db, authenticated_user_id=authenticated_user_id)
        )
        return items

    def _load_user_profile_knowledge(
        self, db: Session, *, authenticated_user_id: int
    ) -> list[ContextItem]:
        """Mirror ConversationBrain._build_user_knowledge_context (legacy [USER_PROFILE])."""
        items: list[ContextItem] = []
        try:
            from backend.app import models
        except Exception:
            return items

        try:
            profile = (
                db.query(models.UserProfileKnowledge)
                .filter(models.UserProfileKnowledge.user_id == authenticated_user_id)
                .first()
            )
        except Exception as exc:
            raise RuntimeError("profile_knowledge_query_failed") from exc

        if profile is not None:
            if profile.baseline_summary and str(profile.baseline_summary).strip():
                text = str(profile.baseline_summary).strip()[:400]
                items.append(
                    _item(
                        canonical_key="profile.knowledge.baseline",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=text,
                        display_text=f"baseline={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserProfileKnowledge.baseline_summary",
                        observed_at=None,
                        sensitivity="high",
                    )
                )
            if profile.goals_json and str(profile.goals_json).strip():
                text = str(profile.goals_json).strip()[:300]
                items.append(
                    _item(
                        canonical_key="profile.knowledge.goals",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=text,
                        display_text=f"knowledge_goals={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserProfileKnowledge.goals_json",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
            if profile.constraints_json and str(profile.constraints_json).strip():
                text = str(profile.constraints_json).strip()[:300]
                items.append(
                    _item(
                        canonical_key="profile.knowledge.constraints",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=text,
                        display_text=f"constraints={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserProfileKnowledge.constraints_json",
                        observed_at=None,
                        sensitivity="high",
                    )
                )
            if profile.preferences_json and str(profile.preferences_json).strip():
                text = str(profile.preferences_json).strip()[:300]
                items.append(
                    _item(
                        canonical_key="profile.knowledge.preferences",
                        section="profile",
                        source=ContextSource.PROFILE,
                        value=text,
                        display_text=f"preferences={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserProfileKnowledge.preferences_json",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )

        try:
            facts = (
                db.query(models.UserFact)
                .filter(models.UserFact.user_id == authenticated_user_id)
                .order_by(models.UserFact.updated_at.desc())
                .limit(30)
                .all()
            )
        except Exception as exc:
            raise RuntimeError("profile_facts_query_failed") from exc

        for fact in facts:
            key = str(getattr(fact, "key", "") or "").strip()
            val = str(getattr(fact, "value_json", "") or "").strip()
            if not key or not val:
                continue
            if len(val) > 80:
                val = val[:77] + "..."
            items.append(
                _item(
                    canonical_key=f"profile.fact.{_slug(key)}",
                    section="profile",
                    source=ContextSource.PROFILE,
                    value=val,
                    display_text=f"fact_{key}={val}",
                    owner_user_id=authenticated_user_id,
                    query_label="UserFact.key_value",
                    observed_at=getattr(fact, "updated_at", None),
                    sensitivity="high",
                )
            )

        try:
            from backend.app.services.user_profile_fact_service import (
                get_profile_facts_for_context,
            )

            identity = get_profile_facts_for_context(db, authenticated_user_id, limit=10) or []
        except Exception:
            identity = []
        for raw in identity:
            text = str(raw).strip()
            if not text:
                continue
            items.append(
                _item(
                    canonical_key=f"profile.identity.{_slug(text)}",
                    section="profile",
                    source=ContextSource.PROFILE,
                    value=text[:200],
                    display_text=f"profile_fact={text[:200]}",
                    owner_user_id=authenticated_user_id,
                    query_label="get_profile_facts_for_context",
                    observed_at=None,
                    sensitivity="medium",
                )
            )
        return items


class LifestyleContextAdapter:
    """Goals / lifestyle / Gate2 habits+restrictions already injected via USER_CONTEXT / RAG."""

    def load(
        self,
        db: Session,
        *,
        authenticated_user_id: int,
        user_context_pack: Any = USER_CONTEXT_PACK_UNSET,
    ) -> list[ContextItem]:
        if user_context_pack is USER_CONTEXT_PACK_UNSET:
            from backend.app.services.user_context import UserContextService

            pack = UserContextService(db).get_user_context(authenticated_user_id)
        else:
            pack = user_context_pack

        items: list[ContextItem] = []
        if pack is not None:
            goals_obj = getattr(pack, "goals", None)
            goal_items = []
            if goals_obj is not None:
                goal_items = list(getattr(goals_obj, "items", None) or [])
            for goal in goal_items[:5]:
                text = str(goal).strip()
                if not text:
                    continue
                items.append(
                    _item(
                        canonical_key=f"lifestyle.goal.{_slug(text)}",
                        section="lifestyle",
                        source=ContextSource.LIFESTYLE,
                        value=text,
                        display_text=f"goal={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="UserContextService.goals",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
            lifestyle = getattr(pack, "lifestyle", None)
            lifestyle_text = None
            if lifestyle is not None:
                lifestyle_text = getattr(lifestyle, "text", None)
            if lifestyle_text:
                line = str(lifestyle_text).strip().splitlines()[0][:200]
                if line:
                    items.append(
                        _item(
                            canonical_key="lifestyle.summary",
                            section="lifestyle",
                            source=ContextSource.LIFESTYLE,
                            value=line,
                            display_text=f"lifestyle={line}",
                            owner_user_id=authenticated_user_id,
                            query_label="UserContextService.lifestyle",
                            observed_at=None,
                            sensitivity="medium",
                        )
                    )

        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty
        from backend.app.services.memory.memory_contract import MemoryContract

        # Existing I6 lifestyle projection (canonical domain.key for NBQ alignment).
        for row in list_facts_readonly_or_empty(
            db, authenticated_user_id, domain="lifestyle"
        )[:6]:
            key = str(getattr(row, "key", "") or "").strip()
            raw = str(getattr(row, "value_json", "") or "").strip()
            if not key or not raw:
                continue
            if not MemoryContract.is_i6_context_projectable("lifestyle", key):
                continue
            items.append(
                _item(
                    canonical_key=f"lifestyle.{key}",
                    section="lifestyle",
                    source=ContextSource.LIFESTYLE,
                    value=raw[:200],
                    display_text=f"{key}={raw[:120]}",
                    owner_user_id=authenticated_user_id,
                    query_label="I6.list_facts_readonly_or_empty",
                    observed_at=getattr(row, "updated_at", None),
                    sensitivity="medium",
                    may_send_to_llm=True,
                )
            )

        # R-149: the programmes Sedi built with the user (name + this week / this month progress) - the chat knows them like any memory.
        try:
            from backend.app.services.i8 import programmes as _programmes

            for _n, line in enumerate(_programmes.summary_lines(db, authenticated_user_id)[:3]):  # Codex P2, PR 280: ONE key per line - different values of one key are a conflict
                items.append(
                    _item(
                        canonical_key=f"lifestyle.programme.{_n}",
                        section="lifestyle",
                        source=ContextSource.LIFESTYLE,
                        value=line[:200],
                        display_text=f"programme={line[:160]}",
                        owner_user_id=authenticated_user_id,
                        query_label="I8.programmes.summary_lines",
                        observed_at=None,
                        sensitivity="medium",
                        may_send_to_llm=True,
                    )
                )
            for _n, line in enumerate(_programmes.content_lines(db, authenticated_user_id)[:3]):  # R-166: what the programmes ACTUALLY contain (days, time, moves / meals + kcal)
                items.append(
                    _item(
                        canonical_key=f"lifestyle.programme.plan.{_n}",
                        section="lifestyle",
                        source=ContextSource.LIFESTYLE,
                        value=line[:320],
                        display_text=f"programme_plan={line[:300]}",
                        owner_user_id=authenticated_user_id,
                        query_label="I8.programmes.content_lines",
                        observed_at=None,
                        sensitivity="medium",
                        may_send_to_llm=True,
                    )
                )
        except Exception:  # noqa: BLE001 - fail-open: the chat just does not mention programmes
            import logging as _logging

            _logging.getLogger(__name__).info("programme_context_failed")

        # CR-01: bounded consent-aware projection of additional I6 understanding domains.
        items.extend(
            self._load_i6_user_understanding_facts(
                db, authenticated_user_id=authenticated_user_id
            )
        )

        items.extend(
            self._load_gate2_lifestyle(db, authenticated_user_id=authenticated_user_id)
        )
        return items

    def _load_i6_user_understanding_facts(
        self, db: Session, *, authenticated_user_id: int
    ) -> list[ContextItem]:
        """Project preferences/routines/work/education/social/values/barriers.

        Bounded ordinary known-context: max 3 items per domain and max 12 total.
        Uses the I6 read-only list path only (canonical memory authority).

        CR-04F.2 / CR-04F.2.1: STALE + relationship CONFLICT confirmation evidence
        is composed independently of ordinary budgets (own bounded cap), so
        confirmation targets cannot disappear under domain/total saturation.
        """
        from backend.app.services.i6.memory_writes import (
            list_facts_readonly_or_empty,
            list_stale_facts_readonly,
        )
        from backend.app.services.i6.relationship_discovery import SUPPORTED_TARGETS
        from backend.app.services.memory.memory_contract import MemoryContract

        # Adaptive/control prefs stay in the snapshot for pure resolvers,
        # but must never enter generic LLM compatibility projection.
        adaptive_only_keys = frozenset(
            {
                "preferences.response_length",
                "preferences.listen_before_advice",
                "preferences.follow_up_preference",
                "preferences.proactive_checkin_preference",
            }
        )
        # Sole low-risk barriers exception for ordinary LLM known-context.
        # Domain floor for barriers.* remains high; this key alone starts at medium.
        # Row high/critical still elevates via _effective_i6_sensitivity (fail-closed).
        barriers_llm_medium_keys = frozenset({"barriers.time_constraints"})

        # (domain, section, sensitivity)
        domain_specs: tuple[tuple[str, str, str], ...] = (
            ("preferences", "profile", "medium"),
            ("routines", "lifestyle", "medium"),
            ("lifestyle", "lifestyle", "medium"),
            ("work", "lifestyle", "medium"),
            ("education", "lifestyle", "medium"),
            ("social", "lifestyle", "high"),
            ("values", "lifestyle", "high"),
            ("barriers", "lifestyle", "high"),
        )
        max_per_domain = 3
        max_total = 12
        # Independent of ordinary known-context slots; sized to F2 confirm targets.
        max_confirmation = len(SUPPORTED_TARGETS)

        out: list[ContextItem] = []
        for domain, section, sensitivity in domain_specs:
            if len(out) >= max_total:
                break
            domain_added = 0
            for row in list_facts_readonly_or_empty(
                db, authenticated_user_id, domain=domain
            ):
                if domain_added >= max_per_domain or len(out) >= max_total:
                    break
                key = str(getattr(row, "key", "") or "").strip()
                raw = str(getattr(row, "value_json", "") or "").strip()
                if not key or not raw:
                    continue
                if not MemoryContract.is_i6_context_projectable(domain, key):
                    continue
                canonical_key = f"{domain}.{key}"
                # Domain sensitivity is the floor; row high/critical elevates.
                # Effective high/critical is never LLM-eligible (fail-closed).
                base_sens = (
                    "medium"
                    if canonical_key in barriers_llm_medium_keys
                    else sensitivity
                )
                effective_sens = _effective_i6_sensitivity(
                    base_sens,  # type: ignore[arg-type]
                    row,
                )
                may_send = effective_sens not in ("high", "critical")
                if canonical_key in adaptive_only_keys:
                    may_send = False
                out.append(
                    _item(
                        canonical_key=canonical_key,
                        section=section,  # type: ignore[arg-type]
                        source=(
                            ContextSource.PROFILE
                            if section == "profile"
                            else ContextSource.LIFESTYLE
                        ),
                        value=raw[:200],
                        display_text=f"{key}={raw[:120]}",
                        owner_user_id=authenticated_user_id,
                        query_label="I6.list_facts_readonly_or_empty",
                        observed_at=getattr(row, "updated_at", None),
                        sensitivity=effective_sens,
                        may_send_to_llm=may_send,
                        consent="legacy_scope",
                        epistemic_class=_row_epistemic_class(row),
                    )
                )
                domain_added += 1

        # Stage 06 / B1: user-stated body-function facts (<= 11) get their own block; high sensitivity,
        # never sent to the LLM — they only tailor deterministic plans and coverage.
        function_rows = 0
        plan_rows = [
            ("function", r) for r in list_facts_readonly_or_empty(db, authenticated_user_id, domain="function")
        ] + [
            ("intake", r) for r in list_facts_readonly_or_empty(db, authenticated_user_id, domain="intake")
        ]
        for fact_domain, row in plan_rows:
            if function_rows >= 20:
                break
            key = str(getattr(row, "key", "") or "").strip()
            raw = str(getattr(row, "value_json", "") or "").strip()
            if not key or not raw or not MemoryContract.is_i6_context_projectable(fact_domain, key):
                continue
            if fact_domain == "intake" and key == "goal":
                # The stated goal also satisfies the nutrition/activity readiness goal requirement.
                out.append(
                    _item(
                        canonical_key="lifestyle.goal.stated",
                        section="lifestyle",  # type: ignore[arg-type]
                        source=ContextSource.LIFESTYLE,
                        value=raw[:200],
                        display_text=f"goal={raw[:120]}",
                        owner_user_id=authenticated_user_id,
                        query_label="I6.list_facts_readonly_or_empty",
                        observed_at=getattr(row, "updated_at", None),
                        sensitivity=_effective_i6_sensitivity("medium", row),  # type: ignore[arg-type]
                        may_send_to_llm=True,
                        consent="legacy_scope",
                        epistemic_class=_row_epistemic_class(row),
                    )
                )
            out.append(
                _item(
                    canonical_key=f"{fact_domain}.{key}",
                    section="lifestyle",  # type: ignore[arg-type]
                    source=ContextSource.LIFESTYLE,
                    value=raw[:200],
                    display_text=f"{key}={raw[:120]}",
                    owner_user_id=authenticated_user_id,
                    query_label="I6.list_facts_readonly_or_empty",
                    observed_at=getattr(row, "updated_at", None),
                    sensitivity=_effective_i6_sensitivity("high", row),  # type: ignore[arg-type]
                    # R-021 / M3: what the user told Sedi about their body/plan (function + intake facts) is the heart of
                    # the second memory, so it reaches the model — memory.read consent already gated the read above.
                    # (The goal is sent once, as lifestyle.goal.stated.)
                    may_send_to_llm=not (fact_domain == "intake" and key == "goal"),
                    consent="legacy_scope",
                    epistemic_class=_row_epistemic_class(row),
                )
            )
            function_rows += 1

        # CR-04F.2.1: confirmation evidence does not consume ordinary slots.
        confirmation: list[ContextItem] = []
        confirmation_keys: set[str] = set()

        # CONFLICT first (matches NBQ confirmation priority over STALE).
        conflicts = self._load_relationship_conflict_evidence(
            db,
            authenticated_user_id=authenticated_user_id,
            budget=max_confirmation,
        )
        for item in conflicts:
            confirmation.append(item)
            confirmation_keys.add(item.canonical_key)

        # Explicit valid_until expiry → STALE coverage (not LLM).
        for domain, section, sensitivity in domain_specs:
            if len(confirmation) >= max_confirmation:
                break
            for row in list_stale_facts_readonly(
                db, authenticated_user_id, domain=domain
            ):
                if len(confirmation) >= max_confirmation:
                    break
                key = str(getattr(row, "key", "") or "").strip()
                raw = str(getattr(row, "value_json", "") or "").strip()
                if not key or not raw:
                    continue
                if not MemoryContract.is_i6_context_projectable(domain, key):
                    continue
                canonical_key = f"{domain}.{key}"
                # CR-04F.2.2: only F2 confirmation targets become STALE evidence.
                if canonical_key not in SUPPORTED_TARGETS:
                    continue
                if canonical_key in confirmation_keys:
                    continue
                effective_sens = _effective_i6_sensitivity(
                    sensitivity,  # type: ignore[arg-type]
                    row,
                )
                confirmation.append(
                    _item(
                        canonical_key=canonical_key,
                        section=section,  # type: ignore[arg-type]
                        source=(
                            ContextSource.PROFILE
                            if section == "profile"
                            else ContextSource.LIFESTYLE
                        ),
                        value=raw[:200],
                        display_text=f"{key}={raw[:120]}",
                        owner_user_id=authenticated_user_id,
                        query_label="I6.list_stale_facts_readonly",
                        observed_at=getattr(row, "updated_at", None),
                        sensitivity=effective_sens,
                        may_send_to_llm=False,
                        consent="legacy_scope",
                        epistemic_class=_row_epistemic_class(row),
                        freshness="stale",
                    )
                )
                confirmation_keys.add(canonical_key)

        out.extend(confirmation)
        return out

    def _load_relationship_conflict_evidence(
        self,
        db: Session,
        *,
        authenticated_user_id: int,
        budget: int,
    ) -> list[ContextItem]:
        """Request-local CONFLICTED evidence from RD pending candidates only.

        Candidate raw values must not enter generic LLM projection/display text.
        Cross-user candidates are invisible (query scoped to authenticated user).
        Budget is the independent confirmation-evidence cap (not ordinary slots).
        """
        if budget <= 0:
            return []
        import json

        from backend.app import models
        from backend.app.services.i6.relationship_discovery import SUPPORTED_TARGETS

        rows = (
            db.query(models.KcFactCandidate)
            .filter(
                models.KcFactCandidate.user_id == authenticated_user_id,
                models.KcFactCandidate.status == "pending",
                models.KcFactCandidate.metadata_json.isnot(None),
            )
            .order_by(models.KcFactCandidate.id.asc())
            .all()
        )
        out: list[ContextItem] = []
        emitted: set[str] = set()
        for row in rows:
            if len(out) >= budget:
                break
            try:
                meta = json.loads(row.metadata_json or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if not isinstance(meta, dict):
                continue
            if meta.get("needs_confirmation") is not True:
                continue
            if meta.get("source") != "relationship_discovery":
                continue
            target_key = str(meta.get("target_key") or "").strip()
            if not target_key or target_key not in SUPPORTED_TARGETS:
                continue
            if target_key in emitted:
                continue
            # Opaque placeholder — never the candidate raw value.
            key_tail = target_key.split(".", 1)[-1]
            section = "profile" if target_key.startswith("preferences.") else "lifestyle"
            out.append(
                _item(
                    canonical_key=target_key,
                    section=section,  # type: ignore[arg-type]
                    source=(
                        ContextSource.PROFILE
                        if section == "profile"
                        else ContextSource.LIFESTYLE
                    ),
                    value=None,
                    display_text=f"{key_tail}=needs_confirmation",
                    owner_user_id=authenticated_user_id,
                    query_label="KC.relationship_discovery.pending_confirmation",
                    observed_at=getattr(row, "created_at", None),
                    sensitivity="medium",
                    may_send_to_llm=False,
                    consent="legacy_scope",
                    conflicted=True,
                )
            )
            emitted.add(target_key)
        return out

    def _load_gate2_lifestyle(
        self, db: Session, *, authenticated_user_id: int
    ) -> list[ContextItem]:
        """Authorized subset already serialized by RAG_CONTEXT (not doctors/care_plan dump)."""
        items: list[ContextItem] = []
        try:
            from backend.app.services.gate2_data_service import (
                list_goals,
                list_habits,
                list_restrictions,
                list_events,
            )
        except Exception:
            return items

        try:
            g2_goals = [
                g["title"]
                for g in list_goals(db, authenticated_user_id)[:5]
                if g.get("status") == "active" and g.get("title")
            ]
            for title in g2_goals:
                text = str(title).strip()
                items.append(
                    _item(
                        canonical_key=f"lifestyle.goal.{_slug(text)}",
                        section="lifestyle",
                        source=ContextSource.LIFESTYLE,
                        value=text,
                        display_text=f"goal={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="gate2.list_goals",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
            habits = [
                h["name"]
                for h in list_habits(db, authenticated_user_id)[:5]
                if h.get("status") == "active" and h.get("name")
            ]
            for name in habits:
                text = str(name).strip()
                items.append(
                    _item(
                        canonical_key=f"lifestyle.habit.{_slug(text)}",
                        section="lifestyle",
                        source=ContextSource.LIFESTYLE,
                        value=text,
                        display_text=f"habit={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="gate2.list_habits",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
            restrictions = [
                f"{r.get('restriction_type')}: {r.get('title')}"
                for r in list_restrictions(db, authenticated_user_id)[:5]
                if r.get("status") == "active" and r.get("title")
            ]
            for text in restrictions:
                text = str(text).strip()
                items.append(
                    _item(
                        canonical_key=f"lifestyle.restriction.{_slug(text)}",
                        section="lifestyle",
                        source=ContextSource.LIFESTYLE,
                        value=text,
                        display_text=f"restriction={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="gate2.list_restrictions",
                        observed_at=None,
                        sensitivity="high",
                    )
                )
            upcoming = list_events(db, authenticated_user_id, upcoming_only=True)[:5]
            for event in upcoming:
                title = str(event.get("title") or "").strip()
                if not title:
                    continue
                domain = event.get("event_domain") or ""
                etype = event.get("event_type") or ""
                text = f"{title} ({domain}/{etype})"
                items.append(
                    _item(
                        canonical_key=f"lifestyle.event.{_slug(title)}",
                        section="lifestyle",
                        source=ContextSource.LIFESTYLE,
                        value=text,
                        display_text=f"upcoming={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="gate2.list_events",
                        observed_at=None,
                        sensitivity="medium",
                    )
                )
        except Exception as exc:
            raise RuntimeError("lifestyle_gate2_failed") from exc
        return items


class HealthContextAdapter:
    """Conditions/medications already injected via RAG_CONTEXT (same helpers/strings)."""

    def load(self, db: Session, *, authenticated_user_id: int) -> list[ContextItem]:
        items: list[ContextItem] = []
        try:
            from backend.app.services.rag_context.rag_context_builder import (
                MEDICATIONS_CONTEXT_MAX,
                _get_medical_conditions_for_user,
                _get_user_medications_for_context,
            )
        except Exception:
            return items

        try:
            conditions = _get_medical_conditions_for_user(db, authenticated_user_id) or []
        except Exception as exc:
            raise RuntimeError("health_adapter_conditions_failed") from exc
        for name in list(conditions)[:10]:
            text = str(name).strip()
            if not text:
                continue
            items.append(
                _item(
                    canonical_key=f"health.condition.{_slug(text)}",
                    section="health",
                    source=ContextSource.HEALTH,
                    value=text,
                    display_text=f"condition={text}",
                    owner_user_id=authenticated_user_id,
                    query_label="rag_context_builder.conditions",
                    observed_at=None,
                    sensitivity="high",
                )
            )

        try:
            meds = _get_user_medications_for_context(db, authenticated_user_id) or []
        except Exception as exc:
            raise RuntimeError("health_adapter_medications_failed") from exc
        # Proven legacy RAG path already projects name + optional dosage + schedule times.
        for med in list(meds)[:MEDICATIONS_CONTEXT_MAX]:
            text = str(med).strip()
            if not text:
                continue
            items.append(
                _item(
                    canonical_key=f"health.medication.{_slug(text, max_len=80)}",
                    section="health",
                    source=ContextSource.HEALTH,
                    value=text,
                    display_text=f"medication={text[:200]}",
                    owner_user_id=authenticated_user_id,
                    query_label="rag_context_builder.medications",
                    observed_at=None,
                    sensitivity="high",
                )
            )
        have = {i.canonical_key for i in items}
        items.extend(i for i in self._user_stated_health(db, authenticated_user_id) if i.canonical_key not in have)
        return items

    @staticmethod
    def _user_stated_health(db: Session, authenticated_user_id: int) -> list[ContextItem]:
        """R-014 second memory: what the USER said about their health / family history (I6, consent-gated read)."""
        out: list[ContextItem] = []
        try:
            from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty
            from backend.app.services.memory.memory_contract import (
                I6_USER_STATED_HEALTH_KEYS,
                render_stated_value,
            )

            rows = list_facts_readonly_or_empty(db, authenticated_user_id, domain="medical")
        except Exception:
            return out
        allowed = {k for _d, k in I6_USER_STATED_HEALTH_KEYS}
        for row in rows:
            key = str(getattr(row, "key", "") or "").strip()
            if key not in allowed:
                continue
            text = render_stated_value(getattr(row, "value_json", None))
            if not text:
                continue
            if key == "health_concerns":
                # One condition item each, under the SAME key family as table conditions, so plan intake and
                # function-domain mapping treat a stated condition as known (no re-asking "do you have a condition?").
                for name in [t.strip() for t in text.split("،") if t.strip()][:10]:
                    out.append(
                        _item(
                            canonical_key=f"health.condition.{_slug(name)}",
                            section="health",
                            source=ContextSource.HEALTH,
                            value=name,
                            display_text=f"condition={name} (stated by the user)",
                            owner_user_id=authenticated_user_id,
                            query_label="I6.user_stated_health",
                            observed_at=getattr(row, "updated_at", None),
                            sensitivity="high",
                            epistemic_class=_row_epistemic_class(row),
                        )
                    )
                continue
            label = _STATED_HEALTH_LABELS.get(key, "stated_family_history")
            out.append(
                _item(
                    canonical_key=f"health.{label}",
                    section="health",
                    source=ContextSource.HEALTH,
                    value=text[:600],
                    display_text=f"{label}={text[:600]}",
                    owner_user_id=authenticated_user_id,
                    query_label="I6.user_stated_health",
                    observed_at=getattr(row, "updated_at", None),
                    sensitivity="high",
                    epistemic_class=_row_epistemic_class(row),
                )
            )
        try:
            # R-021 / M1: the user's life-event timeline (I7) so Sedi knows the story, not only the facts.
            from backend.app.services.i7.life_events import list_life_events

            for ev in list_life_events(db, authenticated_user_id, limit=6):
                when = str(ev.get("occurred_at") or "")[:10]
                out.append(
                    _item(
                        canonical_key=f"health.life_event.{ev['id']}",
                        section="health",
                        source=ContextSource.HEALTH,
                        value=ev["title"],
                        display_text=f"life_event={ev['title']} ({ev['kind']}, {when})",
                        owner_user_id=authenticated_user_id,
                        query_label="I7.life_events",
                        observed_at=None,
                        sensitivity="high",
                    )
                )
        except Exception:
            pass
        return out


class CurrentMemoryContextAdapter:
    """DailyMemorySummary (USER_CONTEXT Recent) + bounded recent Memory turns."""

    def load(
        self,
        db: Session,
        *,
        authenticated_user_id: int,
        user_context_pack: Any = USER_CONTEXT_PACK_UNSET,
        budgets: Optional[ContextBudgets] = None,
    ) -> list[ContextItem]:
        budgets = budgets or DEFAULT_CONTEXT_BUDGETS
        items: list[ContextItem] = []

        from backend.app.services.i6.consent_service import (
            PERM_READ,
            has_permission_readonly,
        )

        if not has_permission_readonly(db, authenticated_user_id, PERM_READ):
            return items

        # Assembler always passes pack (object or None). Only standalone adapter
        # calls omit it (UNSET) and may load UCS once themselves.
        pack = user_context_pack
        if pack is USER_CONTEXT_PACK_UNSET:
            from backend.app.services.user_context import UserContextService

            pack = UserContextService(db).get_user_context(authenticated_user_id)

        from backend.app.services.i7.derived_continuity import should_project_derived_continuity

        project_derived = False
        try:
            project_derived = should_project_derived_continuity(db, authenticated_user_id)
        except Exception:
            project_derived = False

        daily_text = None
        daily_observed = None
        if project_derived and pack is not None:
            daily_text = getattr(pack, "daily_memory_summary", None)
        if project_derived and daily_text and str(daily_text).strip():
            summary = str(daily_text).strip()[:150]
            items.append(
                _item(
                    canonical_key="memory.daily_summary",
                    section="memory",
                    source=ContextSource.MEMORY,
                    value=summary,
                    display_text=f"recent={summary}",
                    owner_user_id=authenticated_user_id,
                    query_label="UserContextPack.daily_memory_summary",
                    observed_at=None,
                    sensitivity="medium",
                )
            )
        elif project_derived:
            from backend.app.services.i7.hierarchy import get_canonical_daily

            ups = get_canonical_daily(db, authenticated_user_id)
            if ups is not None and getattr(ups, "narrative_summary", None):
                summary = str(ups.narrative_summary).strip()[:150]
                if summary:
                    daily_observed = getattr(ups, "generated_at", None)
                    items.append(
                        _item(
                            canonical_key="memory.daily_summary",
                            section="memory",
                            source=ContextSource.MEMORY,
                            value=summary,
                            display_text=f"recent={summary}",
                            owner_user_id=authenticated_user_id,
                            query_label="UserPeriodSummary.DAILY.latest",
                            observed_at=daily_observed,
                            sensitivity="medium",
                        )
                    )
        if project_derived:
            try:
                from backend.app.services.i7.derived_continuity import get_bounded_continuity_topic

                topic = get_bounded_continuity_topic(db, authenticated_user_id)
                if topic:
                    items.append(
                        _item(
                            canonical_key="memory.derived_continuity",
                            section="memory",
                            source=ContextSource.MEMORY,
                            value=topic[:150],
                            display_text=f"continuity={topic[:150]}",
                            owner_user_id=authenticated_user_id,
                            query_label="UserPeriodSummary.DAILY.bounded_continuity",
                            observed_at=None,
                            sensitivity="medium",
                        )
                    )
            except Exception:
                pass

        from backend.app.core.conversation.memory import ConversationMemory

        mem = ConversationMemory(db)
        recent = mem.get_recent_messages(
            authenticated_user_id, limit=budgets.max_memory_turns
        )
        ordered = list(reversed(list(recent)))
        for idx, row in enumerate(ordered):
            user_msg = (getattr(row, "user_message", None) or "").strip()
            sedi_msg = (getattr(row, "sedi_response", None) or "").strip()
            if not user_msg and not sedi_msg:
                continue
            created = getattr(row, "created_at", None)
            if user_msg:
                items.append(
                    _item(
                        canonical_key=f"memory.turn.{idx}.user",
                        section="memory",
                        source=ContextSource.MEMORY,
                        value=user_msg[:500],
                        display_text=f"user_turn={user_msg[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="ConversationMemory.get_recent_messages",
                        observed_at=created,
                        sensitivity="high",
                        may_send_to_llm=True,
                    )
                )
            if sedi_msg:
                items.append(
                    _item(
                        canonical_key=f"memory.turn.{idx}.assistant",
                        section="memory",
                        source=ContextSource.MEMORY,
                        value=sedi_msg[:500],
                        display_text=f"assistant_turn={sedi_msg[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="ConversationMemory.get_recent_messages",
                        observed_at=created,
                        sensitivity="high",
                        may_send_to_llm=True,
                    )
                )
        return items


class SafeNotificationContextAdapter:
    """Safe notification origin already verified by A1 / build_safe_chat_context."""

    def load(
        self,
        *,
        authenticated_user_id: int,
        notification_context: Optional[Mapping[str, Any]],
        source_notification_id: Optional[int],
    ) -> list[ContextItem]:
        items: list[ContextItem] = []
        if source_notification_id is None and not notification_context:
            return items
        if source_notification_id is not None:
            items.append(
                _item(
                    canonical_key="notification.source_notification_id",
                    section="notification",
                    source=ContextSource.NOTIFICATION,
                    value=source_notification_id,
                    display_text=f"source_notification_id={source_notification_id}",
                    owner_user_id=authenticated_user_id,
                    query_label="verified_notification_origin",
                    observed_at=None,
                    sensitivity="low",
                    may_send_to_llm=True,
                    consent="legacy_scope",
                )
            )
        if not notification_context:
            return items

        for key in sorted(SAFE_NOTIFICATION_LLM_KEYS):
            if key not in notification_context:
                continue
            val = notification_context.get(key)
            if val is None:
                continue
            text = str(val).strip()
            if not text:
                continue
            items.append(
                _item(
                    canonical_key=f"notification.{key}",
                    section="notification",
                    source=ContextSource.NOTIFICATION,
                    value=text[:256],
                    display_text=f"{key}={text[:200]}",
                    owner_user_id=authenticated_user_id,
                    query_label="build_safe_chat_context",
                    observed_at=None,
                    sensitivity="medium",
                    may_send_to_llm=True,
                )
            )

        hints = notification_context.get("context_hints")
        if isinstance(hints, dict):
            for hint_key in sorted(hints.keys()):
                hint_value = hints.get(hint_key)
                if hint_value is None:
                    continue
                text = str(hint_value).strip()
                if not text:
                    continue
                items.append(
                    _item(
                        canonical_key=f"notification.hint.{_slug(str(hint_key))}",
                        section="notification",
                        source=ContextSource.NOTIFICATION,
                        value=text[:256],
                        display_text=f"hint_{hint_key}={text[:200]}",
                        owner_user_id=authenticated_user_id,
                        query_label="build_safe_chat_context.context_hints",
                        observed_at=None,
                        sensitivity="medium",
                        may_send_to_llm=True,
                    )
                )
        return items
