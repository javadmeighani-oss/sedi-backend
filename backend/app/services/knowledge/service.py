# app/services/knowledge/service.py
"""Knowledge Capture V1 service: create candidate, accept, reject, list facts, apply answer."""
import json
import logging
import re
from datetime import datetime, time
from typing import Any, List, Optional, Tuple

from sqlalchemy.orm import Session

from backend.app import models

logger = logging.getLogger(__name__)

SOURCES = ("chat", "form", "import", "chat_extraction_v1")
PROFILE_COLUMNS = {"birth_year", "sex", "height_cm", "weight_kg", "language", "quiet_start", "quiet_end", "quiet_hours", "addressing_preference"}
STATUSES = ("pending", "accepted", "rejected")
VERIFIED_BY = ("user", "system", "clinician")


def _sanitize_evidence(s: Optional[str], max_len: int = 500) -> Optional[str]:
    """Truncate evidence for storage; avoid PII in logs."""
    if not s or not isinstance(s, str):
        return None
    return s.strip()[:max_len] or None


def create_candidate(
    db: Session,
    user_id: int,
    source: str,
    fact_type: str,
    value_json: str,
    confidence: float,
    evidence: Optional[str] = None,
    metadata_json: Optional[str] = None,
) -> models.KcFactCandidate:
    """Create a pending fact candidate. source in (chat, form, import, chat_extraction_v1)."""
    src = (source or "chat").strip().lower()
    if src not in SOURCES:
        src = "chat"
    if not 0 <= confidence <= 1:
        confidence = max(0, min(1, confidence))
    ev = _sanitize_evidence(evidence)
    row = models.KcFactCandidate(
        user_id=user_id,
        source=src,
        fact_type=(fact_type or "").strip() or "unknown",
        value_json=value_json or "{}",
        confidence=float(confidence),
        evidence=ev,
        status="pending",
        metadata_json=metadata_json,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    logger.info("kc_candidate_created id=%s user_id=%s fact_type=%s source=%s", row.id, user_id, row.fact_type, src)
    return row


def accept_candidate(
    db: Session,
    candidate_id: int,
    verified_by: str = "system",
    *,
    owner_user_id: Optional[int] = None,
) -> Optional[models.KcUserFact]:
    """
    Accept a pending candidate: insert into kc_user_facts, close previous valid_to
    for same (user_id, fact_type). Returns new KcUserFact or None if not found/invalid.

    CR-03: when legacy kc_user_facts writes are frozen and the candidate maps to an
    I6 lifestyle/preference scalar, promote directly to UserMemoryFact (USER_CONFIRMED)
    without writing KcUserFact. Candidate becomes accepted only after promotion succeeds.

    When owner_user_id is supplied (user-scoped confirm), only that user's candidate
    may be accepted. Foreign/missing candidates return None without leaking existence.
    """
    from backend.app.services.i6.legacy_fact_freeze import (
        assert_legacy_write_allowed,
        legacy_fact_writes_frozen,
    )

    q = db.query(models.KcFactCandidate).filter(models.KcFactCandidate.id == candidate_id)
    if owner_user_id is not None:
        q = q.filter(models.KcFactCandidate.user_id == int(owner_user_id))
    cand = q.first()
    if not cand:
        return None
    if cand.status != "pending":
        logger.info("kc_accept_skipped id=%s status=%s", candidate_id, cand.status)
        return None
    vby = (verified_by or "system").strip().lower()
    if vby not in VERIFIED_BY:
        vby = "system"

    if legacy_fact_writes_frozen():
        from backend.app.services.candidate_promotion_service import (
            LIFESTYLE_SCALAR_MAP,
            promote_kc_candidate,
        )

        fact_type = (cand.fact_type or "").strip()
        if fact_type in LIFESTYLE_SCALAR_MAP:
            result = promote_kc_candidate(db, cand)
            if result.get("target") == "user_memory_facts":
                cand.status = "accepted"
                db.commit()
                logger.info(
                    "kc_candidate_accepted_i6_direct id=%s user_id=%s fact_type=%s",
                    candidate_id,
                    cand.user_id,
                    cand.fact_type,
                )
                return None
            # Promotion did not land on I6 — leave pending; no legacy write.
            logger.info(
                "kc_accept_i6_promote_skipped id=%s target=%s",
                candidate_id,
                result.get("target"),
            )
            return None
        # Non-I6-mapped types remain blocked while legacy stacks are frozen.
        assert_legacy_write_allowed("kc_user_facts")

    assert_legacy_write_allowed("kc_user_facts")
    now = datetime.utcnow()
    # Close any open fact for same user + fact_type
    prev = (
        db.query(models.KcUserFact)
        .filter(
            models.KcUserFact.user_id == cand.user_id,
            models.KcUserFact.fact_type == cand.fact_type,
            models.KcUserFact.valid_to.is_(None),
        )
        .all()
    )
    for p in prev:
        p.valid_to = now
        p.updated_at = now
    fact = models.KcUserFact(
        user_id=cand.user_id,
        fact_type=cand.fact_type,
        value_json=cand.value_json,
        verified_by=vby,
        valid_from=now,
        valid_to=None,
    )
    db.add(fact)
    cand.status = "accepted"
    db.commit()
    db.refresh(fact)
    logger.info(
        "kc_candidate_accepted id=%s user_id=%s fact_type=%s kc_user_fact_id=%s",
        candidate_id, cand.user_id, cand.fact_type, fact.id,
    )
    try:
        from backend.app.services.candidate_promotion_service import promote_after_accept
        promote_after_accept(db, candidate_id)
    except Exception as e:
        logger.debug("kc promote_after_accept failed (non-critical): %s", e)
    return fact


def reject_candidate(
    db: Session,
    candidate_id: int,
    *,
    owner_user_id: Optional[int] = None,
) -> bool:
    """Reject a pending candidate. Returns True if updated.

    When owner_user_id is supplied, only that user's candidate may be mutated.
    Foreign/missing candidates return False without leaking existence.
    """
    q = db.query(models.KcFactCandidate).filter(models.KcFactCandidate.id == candidate_id)
    if owner_user_id is not None:
        q = q.filter(models.KcFactCandidate.user_id == int(owner_user_id))
    cand = q.first()
    if not cand or cand.status != "pending":
        return False
    cand.status = "rejected"
    db.commit()
    logger.info("kc_candidate_rejected id=%s user_id=%s", candidate_id, cand.user_id)
    return True


def list_user_facts(
    db: Session,
    user_id: int,
) -> List[models.KcUserFact]:
    """List all kc_user_facts for a user, ordered by valid_from desc."""
    rows = (
        db.query(models.KcUserFact)
        .filter(models.KcUserFact.user_id == user_id)
        .order_by(models.KcUserFact.valid_from.desc())
        .all()
    )
    return list(rows)


def _value_to_json(value: Any) -> str:
    """Ensure value is stored as JSON string. Scalars wrapped as JSON."""
    if value is None:
        return "null"
    if isinstance(value, str):
        try:
            json.loads(value)
            return value
        except (TypeError, ValueError):
            pass
        return json.dumps(value)
    return json.dumps(value)


def _parse_quiet_hours(value: str) -> Tuple[Optional[time], Optional[time]]:
    """Parse '22-6' or '22:00-06:00' into (start_time, end_time)."""
    if not value or not isinstance(value, str):
        return None, None
    s = value.strip().replace(" ", "")
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*[-–]\s*(\d{1,2})(?::(\d{2}))?", s)
    if not m:
        return None, None
    try:
        sh, sm, eh, em = int(m.group(1)), int(m.group(2) or 0), int(m.group(3)), int(m.group(4) or 0)
        return time(sh, sm), time(eh, em)
    except (ValueError, TypeError):
        return None, None


def ensure_profile_core(db: Session, user_id: int) -> models.UserProfileCore:
    """Ensure user_profile_core row exists; create empty row if missing."""
    row = db.query(models.UserProfileCore).filter(models.UserProfileCore.user_id == user_id).first()
    if row:
        return row
    row = models.UserProfileCore(user_id=user_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    logger.info("kc_profile_core_created user_id=%s", user_id)
    return row


def _is_yes_answer(value: Any) -> bool:
    """Check if value indicates Yes/affirmative."""
    if value is None:
        return False
    s = str(value).strip().lower()
    if s in ("بله", "آره", "yes", "true", "1", "درسته", "بله، درسته"):
        return True
    return s.startswith("بله") or s.startswith("آره")


def _is_no_answer(value: Any) -> bool:
    """Explicit negative: fa نه, خیر; en no."""
    if value is None:
        return False
    s = str(value).strip().lower()
    return s in ("نه", "خیر", "no", "nope", "false", "0")


def _is_skip_answer(value: Any) -> bool:
    """Later / not now: بعدا, فعلا نه, not now; or empty/unknown."""
    if value is None:
        return True
    s = str(value).strip().lower()
    if not s:
        return True
    if s in ("بعدا", "فعلا نه", "فقط نه", "not now", "later", "skip"):
        return True
    if "بعدا" in s or "later" in s or "not now" in s:
        return True
    return False


def apply_answer(
    db: Session,
    user_id: int,
    field_key: Optional[str] = None,
    value: Any = None,
    candidate_id: Optional[int] = None,
    question_type: Optional[str] = None,
) -> dict:
    """
    Apply user answer: profile update, fact create+accept, or confirm_candidate Yes/No.
    Returns {"applied": "profile"|"fact"|"confirm_accepted"|"confirm_rejected", "fact_id"?: int}.

    User-scoped confirm_candidate requires candidate ownership by user_id.
    Foreign candidates yield the same opaque skipped outcome (no existence leak).
    outcome=accepted is returned only when the candidate status is accepted after
    canonical promotion succeeds.
    """
    # confirm_candidate flow
    if candidate_id is not None and (question_type or "").strip().lower() == "confirm_candidate":
        owned = (
            db.query(models.KcFactCandidate)
            .filter(
                models.KcFactCandidate.id == int(candidate_id),
                models.KcFactCandidate.user_id == int(user_id),
            )
            .first()
        )
        # Opaque: missing and foreign look identical; no mutation.
        if owned is None:
            logger.info(
                "kc_apply_answer user_id=%s candidate_id=%s applied=confirm_skipped",
                user_id,
                candidate_id,
            )
            return {"applied": "confirm_skipped", "outcome": "skipped"}

        if _is_yes_answer(value):
            fact = accept_candidate(
                db=db,
                candidate_id=candidate_id,
                verified_by="user",
                owner_user_id=user_id,
            )
            db.refresh(owned)
            if owned.status != "accepted":
                # Promotion blocked/failed/consent-denied — never claim accepted.
                logger.info(
                    "kc_apply_answer user_id=%s candidate_id=%s applied=confirm_skipped reason=promotion_incomplete",
                    user_id,
                    candidate_id,
                )
                return {"applied": "confirm_skipped", "outcome": "skipped"}
            logger.info(
                "kc_apply_answer user_id=%s candidate_id=%s applied=confirm_accepted",
                user_id,
                candidate_id,
            )
            return {
                "applied": "confirm_accepted",
                "fact_id": fact.id if fact else None,
                "outcome": "accepted",
            }
        if _is_no_answer(value):
            ok = reject_candidate(db=db, candidate_id=candidate_id, owner_user_id=user_id)
            if not ok:
                logger.info(
                    "kc_apply_answer user_id=%s candidate_id=%s applied=confirm_skipped",
                    user_id,
                    candidate_id,
                )
                return {"applied": "confirm_skipped", "outcome": "skipped"}
            logger.info(
                "kc_apply_answer user_id=%s candidate_id=%s applied=confirm_rejected",
                user_id,
                candidate_id,
            )
            return {"applied": "confirm_rejected", "outcome": "rejected"}
        # skipped: بعدا, فعلا نه, not now, empty/unknown — leave candidate pending
        logger.info("kc_apply_answer user_id=%s candidate_id=%s applied=confirm_skipped", user_id, candidate_id)
        return {"applied": "confirm_skipped", "outcome": "skipped"}

    field_key = (field_key or "").strip()
    if not field_key:
        raise ValueError("field_key required (or candidate_id+question_type for confirm_candidate)")

    if field_key in PROFILE_COLUMNS:
        profile = ensure_profile_core(db, user_id)
        if field_key == "birth_year":
            profile.birth_year = int(value) if value is not None and str(value).strip() else None
        elif field_key == "sex":
            profile.sex = str(value).strip() if value is not None and str(value).strip() else None
        elif field_key == "height_cm":
            profile.height_cm = int(float(value)) if value is not None and str(value).strip() else None
        elif field_key == "weight_kg":
            profile.weight_kg = float(value) if value is not None and str(value).strip() else None
        elif field_key == "language":
            profile.language = str(value).strip() if value is not None else None
        elif field_key == "quiet_hours":
            qs, qe = _parse_quiet_hours(str(value) if value else "")
            if qs is not None:
                profile.quiet_start = qs
            if qe is not None:
                profile.quiet_end = qe
        elif field_key in ("quiet_start", "quiet_end"):
            if value and isinstance(value, str) and ":" in value:
                parts = value.strip().split(":")
                if len(parts) >= 2:
                    h, m = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
                    t = time(h, m)
                    if field_key == "quiet_start":
                        profile.quiet_start = t
                    else:
                        profile.quiet_end = t
        profile.updated_at = datetime.utcnow()
        db.commit()
        db.refresh(profile)
        if field_key == "weight_kg" and profile.weight_kg:  # R-133 am.6: the weight history is kept for life (the progress chart); fail-open
            try:
                from backend.app.services.i8.today import log_weight

                log_weight(db, user_id, profile.weight_kg, channel="chat")
            except Exception:  # noqa: BLE001
                logger.info("weight_ledger_failed")
                db.rollback()
        logger.info("kc_apply_answer user_id=%s field_key=%s applied=profile", user_id, field_key)
        return {"applied": "profile"}

    # Else: create candidate + accept into kc_user_facts
    fact_type = field_key
    value_json = _value_to_json(value)
    cand = create_candidate(
        db=db,
        user_id=user_id,
        source="form",
        fact_type=fact_type,
        value_json=value_json,
        confidence=1.0,
        evidence=None,
    )
    fact = accept_candidate(db=db, candidate_id=cand.id, verified_by="user", owner_user_id=user_id)
    logger.info("kc_apply_answer user_id=%s field_key=%s applied=fact fact_id=%s", user_id, field_key, fact.id if fact else None)
    return {"applied": "fact", "fact_id": fact.id if fact else None}
