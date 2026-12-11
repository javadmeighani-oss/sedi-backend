# app/routers/memory.py
"""
Memory router: daily summary (save/latest) + chat history from Memory table.
GET /memory/history - grouped conversation history for UI (daily/weekly/monthly/yearly).
"""
from collections import defaultdict
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, HTTPException, Request
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from backend.app.database import get_db
from backend.app import models
from backend.app.schemas import APIResponse, ErrorInfo
from backend.app.schemas.memory import (
    HistoryResponse,
    HistoryGroupItem,
    HistoryTurnItem,
    MemorySaveRequest,
    MemoryFactEditRequest,
    LifeEventCreateRequest,
    LifeEventUpdateRequest,
    MemoryTurnEditRequest,
    DayNoteCreateRequest,
    DayNoteUpdateRequest,
)
from backend.app.routers.auth_otp import get_current_user
from backend.app.services.gate4.policy_prefs_bridge import (
    get_local_now,
    resolve_validated_user_timezone,
)
from backend.app.services.i6.consent_service import (
    get_memory_consent_status,
    grant_memory_consent,
    revoke_memory_consent,
)

router = APIRouter()

# Max rows to fetch from DB for grouping (avoid loading unbounded history)
_HISTORY_FETCH_CAP = 1000

GroupKind = Literal["daily", "weekly", "monthly", "yearly"]


def _reject_legacy_user_id_query(request: Request) -> None:
    """Reject legacy user_id query param; identity comes from JWT only."""
    if request.query_params.get("user_id") is not None:
        raise HTTPException(
            status_code=422,
            detail=[
                {
                    "type": "extra_forbidden",
                    "loc": ["query", "user_id"],
                    "msg": "Extra inputs are not permitted",
                    "input": request.query_params.get("user_id"),
                }
            ],
        )


def _as_utc_aware(created_at: datetime | None) -> datetime:
    """Treat naive DB timestamps as UTC; return timezone-aware UTC."""
    if created_at is None:
        return datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        return created_at.replace(tzinfo=timezone.utc)
    return created_at.astimezone(timezone.utc)


def _group_key_local(local_dt: datetime, group: GroupKind) -> str:
    """Return grouping key for a user-local datetime."""
    if group == "daily":
        return local_dt.strftime("%Y-%m-%d")
    if group == "weekly":
        year, week, _ = local_dt.isocalendar()
        return f"{year}-W{week:02d}"
    if group == "monthly":
        return local_dt.strftime("%Y-%m")
    if group == "yearly":
        return local_dt.strftime("%Y")
    return local_dt.strftime("%Y-%m-%d")


def _group_key_from_utc(created_at: datetime, group: GroupKind, tz_name: str) -> str:
    """Group a UTC (or naive-as-UTC) timestamp in the user's resolved timezone."""
    utc_dt = _as_utc_aware(created_at)
    local_dt = get_local_now(utc_dt, tz_name)
    return _group_key_local(local_dt, group)


def _current_group_key(now_utc: datetime, group: GroupKind, tz_name: str) -> str:
    """Current grouping bucket key from UTC now converted to user timezone."""
    local_now = get_local_now(now_utc, tz_name)
    return _group_key_local(local_now, group)


@router.get("/consent", response_model=APIResponse)
def get_memory_consent(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Current memory-consent status for the authenticated user (JWT only)."""
    return APIResponse(ok=True, data=get_memory_consent_status(db, auth_user.id))


@router.post("/consent/grant", response_model=APIResponse)
def grant_memory_consent_endpoint(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Grant memory consent for the authenticated user (JWT only)."""
    grant_memory_consent(db, auth_user.id, commit=True)
    return APIResponse(ok=True, data=get_memory_consent_status(db, auth_user.id))


@router.post("/consent/revoke", response_model=APIResponse)
def revoke_memory_consent_endpoint(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke memory consent for the authenticated user (JWT only)."""
    revoked = revoke_memory_consent(db, auth_user.id, commit=True)
    status = get_memory_consent_status(db, auth_user.id)
    return APIResponse(ok=True, data={"revoked": revoked, **status})


@router.get("/consent/learning", response_model=APIResponse)
def get_learning_consent(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-181: whether the user opted in to the use of their anonymised data for Sedi's improvement datasets (default off)."""
    from backend.app.services.i6 import consent_service as cs

    return APIResponse(ok=True, data={"granted": cs.has_learning_consent(db, auth_user.id)})


@router.post("/consent/learning/grant", response_model=APIResponse)
def grant_learning_consent_endpoint(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i6 import consent_service as cs

    cs.grant_learning_consent(db, auth_user.id, commit=True)
    return APIResponse(ok=True, data={"granted": cs.has_learning_consent(db, auth_user.id)})


@router.post("/consent/learning/revoke", response_model=APIResponse)
def revoke_learning_consent_endpoint(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i6 import consent_service as cs

    revoked = cs.revoke_learning_consent(db, auth_user.id, commit=True)
    return APIResponse(ok=True, data={"revoked": revoked, "granted": cs.has_learning_consent(db, auth_user.id)})


@router.get("/history", response_model=HistoryResponse)
def get_chat_history(
    auth_user: models.User = Depends(get_current_user),
    _: None = Depends(_reject_legacy_user_id_query),
    group: GroupKind = Query("daily", description="Group by: daily | weekly | monthly | yearly"),
    limit: int = Query(200, ge=1, le=500, description="Max number of groups to return"),
    offset: int = Query(0, ge=0, description="Skip this many groups (pagination)"),
    db: Session = Depends(get_db),
):
    """
    Fetch chat history from Memory table, grouped by day/week/month/year.
    Requires Bearer JWT; user identity is derived from the token only.
    """
    tz_name = resolve_validated_user_timezone(db, auth_user.id)
    now_utc = datetime.now(timezone.utc)

    from backend.app.services.i7.retention import query_eligible_raw

    rows = query_eligible_raw(db, auth_user.id, now=now_utc, limit=_HISTORY_FETCH_CAP)

    rows_asc = list(reversed(rows))
    buckets = defaultdict(list)
    for m in rows_asc:
        key = _group_key_from_utc(m.created_at, group, tz_name)
        buckets[key].append(m)

    sorted_keys = sorted(buckets.keys(), reverse=True)
    paginated_keys = sorted_keys[offset : offset + limit]

    items = []
    for key in paginated_keys:
        turns = [
            HistoryTurnItem(
                id=m.id,
                created_at=_as_utc_aware(m.created_at),
                user_message=m.user_message or "",
                sedi_response=m.sedi_response,
                language=m.language or "en",
            )
            for m in buckets[key]
        ]
        items.append(HistoryGroupItem(key=key, turns=turns))

    return HistoryResponse(
        group=group,
        timezone=tz_name,
        current_group_key=_current_group_key(now_utc, group, tz_name),
        items=items,
    )


@router.post("/save", response_model=APIResponse)
def save_memory(
    body: MemorySaveRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Retire new product writes to legacy DailyMemorySummary.
    Canonical daily owner is UserPeriodSummary DAILY (I7-DEC-06).
    """
    from backend.app.services.i7.hierarchy import build_daily_from_raw

    try:
        row = build_daily_from_raw(db, auth_user.id, finalize=False, commit=True)
    except Exception as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    # Optional narrative overlay when client still posts a summary string
    if body.summary:
        row.narrative_summary = body.summary
        db.commit()
        db.refresh(row)
    return APIResponse(
        ok=True,
        data={
            "memory_id": row.id,
            "canonical_owner": "UserPeriodSummary.DAILY",
            "legacy_dms_write": False,
        },
    )


@router.get("/latest", response_model=APIResponse)
def get_latest_memory(
    auth_user: models.User = Depends(get_current_user),
    _: None = Depends(_reject_legacy_user_id_query),
    db: Session = Depends(get_db),
):
    """Return the latest canonical UPS DAILY summary for the authenticated user."""
    from backend.app.services.i7.hierarchy import get_canonical_daily

    record = get_canonical_daily(db, auth_user.id)
    if not record:
        return APIResponse(ok=False, error=ErrorInfo(code="NO_MEMORY", message="No memory record found."))

    data = {
        "summary": record.narrative_summary,
        "mood": None,
        "context": record.structured_summary_json,
        "last_interaction": record.generated_at.isoformat() if record.generated_at else None,
        "canonical_owner": "UserPeriodSummary.DAILY",
        "period_start": record.period_start.isoformat() if record.period_start else None,
        "finalized_at": record.finalized_at.isoformat() if record.finalized_at else None,
    }
    return APIResponse(ok=True, data=data)


@router.get("/period-summary", response_model=APIResponse)
def get_period_summary(
    auth_user: models.User = Depends(get_current_user),
    summary_type: str = Query("DAILY"),
    db: Session = Depends(get_db),
):
    """JWT-scoped historical period summary recall (summary != transcript)."""
    st = (summary_type or "DAILY").upper()
    if st not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        raise HTTPException(status_code=422, detail="Invalid summary_type")
    row = (
        db.query(models.UserPeriodSummary)
        .filter(
            models.UserPeriodSummary.user_id == auth_user.id,
            models.UserPeriodSummary.summary_type == st,
            models.UserPeriodSummary.status == "active",
        )
        .order_by(models.UserPeriodSummary.period_start.desc())
        .first()
    )
    if row is None:
        return APIResponse(ok=False, error=ErrorInfo(code="NO_SUMMARY", message="No period summary found."))
    return APIResponse(
        ok=True,
        data={
            "id": row.id,
            "summary_type": row.summary_type,
            "narrative_summary": row.narrative_summary,
            "structured_summary_json": row.structured_summary_json,
            "period_start": row.period_start.isoformat() if row.period_start else None,
            "period_end": row.period_end.isoformat() if row.period_end else None,
            "period_timezone": row.period_timezone,
            "period_week_start": row.period_week_start,
            "finalized_at": row.finalized_at.isoformat() if row.finalized_at else None,
            "not_transcript": True,
        },
    )


@router.get("/lifelong", response_model=APIResponse)
def get_lifelong_recall(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = (
        db.query(models.UserLifelongProfile)
        .filter(
            models.UserLifelongProfile.user_id == auth_user.id,
            models.UserLifelongProfile.status == "active",
        )
        .order_by(models.UserLifelongProfile.version.desc())
        .first()
    )
    if row is None:
        return APIResponse(ok=False, error=ErrorInfo(code="NO_LIFELONG", message="No lifelong profile found."))
    return APIResponse(
        ok=True,
        data={
            "id": row.id,
            "version": row.version,
            "narrative_compact": row.narrative_compact,
            "structured_profile_json": row.structured_profile_json,
            "not_transcript": True,
        },
    )


@router.post("/export", response_model=APIResponse)
def create_memory_export(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.export_jobs import create_export_job

    job = create_export_job(db, auth_user.id, actor_user_id=auth_user.id, commit=True)
    return APIResponse(ok=True, data={"job_id": job.id, "status": job.status})


@router.post("/forget", response_model=APIResponse)
def forget_memory_turn(
    memory_id: int = Query(...),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ownership-scoped delete/forget; purge when eligible, else explicit user forget."""
    import json
    from datetime import datetime, timezone

    from backend.app.services.i6.consent_service import PERM_FORGET, require_permission
    from backend.app.services.i7.purge import purge_expired_raw_turn

    require_permission(db, auth_user.id, PERM_FORGET)
    owned = (
        db.query(models.Memory)
        .filter(models.Memory.id == memory_id, models.Memory.user_id == auth_user.id)
        .first()
    )
    result = purge_expired_raw_turn(db, user_id=auth_user.id, memory_id=memory_id, commit=True)
    if result.purged:
        return APIResponse(ok=True, data={"forgotten": True, "reason": result.reason})
    if owned is None:
        raise HTTPException(status_code=404, detail="Memory not found for user")
    if result.reason in (
        "NOT_EXPIRED",
        "DAILY_NOT_FINALIZED",
        "PROVENANCE_MISSING",
        "NOT_DURABLE_GOVERNED",
    ):
        key = f"purge:user:{auth_user.id}:memory:{memory_id}"
        existing = (
            db.query(models.UserMemoryPurgeReceipt)
            .filter(models.UserMemoryPurgeReceipt.purge_key == key)
            .first()
        )
        if existing is None:
            receipt = models.UserMemoryPurgeReceipt(
                user_id=auth_user.id,
                memory_id=memory_id,
                local_period_date=owned.local_period_date,
                purge_key=key,
                purged_at=datetime.now(timezone.utc),
                reason="USER_FORGET",
                integrity_sha256=None,
                provenance_json=owned.provenance_json or json.dumps({"reason": "USER_FORGET"}),
            )
            db.delete(owned)
            db.add(receipt)
            db.commit()
        return APIResponse(ok=True, data={"forgotten": True, "reason": "USER_FORGET"})
    raise HTTPException(status_code=409, detail=result.reason)



# ---------------------------------------------------------------------------------------------------------------------
# R-021 / M1 — the user's memory, visible and correctable. I7 owns this API; facts stay owned by I6 (consent, provenance);
# life events live on the I7 timeline. JWT identity only; every call is ownership-scoped and consent-gated.
# ---------------------------------------------------------------------------------------------------------------------
# R-130 (Codex P2): structured facts are changed only through their own endpoint (the generic text editor would replace the points with plain text)
_STRUCTURED_FACT_KEYS = frozenset({("social", "places")})
_LIST_FACT_KEYS = frozenset({("medical", "health_concerns"), ("medical", "symptom_episodes"), ("medical", "family_history"), ("preferences", "interests")})


def _fact_dict(row: models.UserMemoryFact) -> dict:
    from backend.app.services.memory.memory_contract import MemoryContract, render_stated_value

    permitted, _ = MemoryContract.i6_write_permitted(row.domain, row.key)
    return {
        "id": int(row.id),
        "domain": row.domain,
        "key": row.key,
        "value": render_stated_value(row.value_json),
        "source": row.source,
        "provenance_class": row.provenance_class,
        "editable": bool(permitted) and (row.domain, row.key) not in _STRUCTURED_FACT_KEYS,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("/overview", response_model=APIResponse)
def memory_overview(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """What Sedi remembers about me: the overall summary, the remembered facts and my life timeline."""
    from backend.app.services.i6.consent_service import PERM_READ, has_permission
    from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty
    from backend.app.services.i7.life_events import list_life_events
    from backend.app.services.profile.a3_profile_summary import build_a3_profile_summary

    if not has_permission(db, auth_user.id, PERM_READ):
        return APIResponse(ok=True, data={"consent": False, "summary": "", "facts": [], "timeline": []})
    facts = [_fact_dict(r) for r in list_facts_readonly_or_empty(db, auth_user.id)]
    return APIResponse(
        ok=True,
        data={
            "consent": True,
            "summary": build_a3_profile_summary(db, auth_user.id).get("summary", ""),
            "facts": facts,
            "timeline": list_life_events(db, auth_user.id, limit=100),
        },
    )


@router.patch("/facts/{fact_id}", response_model=APIResponse)
def memory_edit_fact(
    fact_id: int,
    body: MemoryFactEditRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """My correction wins: stored as USER_STATED / source user_edit (supersedes whatever was extracted)."""
    from backend.app.services.i6.consent_service import ConsentDenied
    from backend.app.services.i6.memory_writes import MemoryWriteError, assert_user_isolation, write_fact
    from backend.app.services.memory.memory_contract import MemoryContract

    try:
        row = assert_user_isolation(db, auth_user.id, fact_id)
    except ConsentDenied:
        raise HTTPException(status_code=404, detail="FACT_NOT_FOUND")
    permitted, _err = MemoryContract.i6_write_permitted(row.domain, row.key)
    if not permitted or row.fact_status != "active" or (row.domain, row.key) in _STRUCTURED_FACT_KEYS:
        raise HTTPException(status_code=409, detail="FACT_NOT_EDITABLE")
    text = " ".join(body.value.split())
    parts = [p.strip() for p in text.replace(",", chr(0x60C)).split(chr(0x60C)) if p.strip()]
    value = parts if (row.domain, row.key) in _LIST_FACT_KEYS else text
    try:
        updated = write_fact(db, auth_user.id, row.domain, row.key, value, provenance_class="USER_STATED", source="user_edit", commit=True)
    except ConsentDenied:
        raise HTTPException(status_code=403, detail="MEMORY_WRITE_NOT_GRANTED")
    except MemoryWriteError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return APIResponse(ok=True, data=_fact_dict(updated))


@router.delete("/facts/{fact_id}", response_model=APIResponse)
def memory_delete_fact(
    fact_id: int,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i6.consent_service import ConsentDenied
    from backend.app.services.i6.memory_writes import assert_user_isolation, delete_fact

    try:
        row = assert_user_isolation(db, auth_user.id, fact_id)
    except ConsentDenied:
        raise HTTPException(status_code=404, detail="FACT_NOT_FOUND")
    try:
        done = delete_fact(db, auth_user.id, row.domain, row.key, reason="user_deleted", commit=True)
    except ConsentDenied:
        raise HTTPException(status_code=403, detail="MEMORY_FORGET_NOT_GRANTED")
    return APIResponse(ok=True, data={"deleted": bool(done)})


@router.post("/events", response_model=APIResponse)
def memory_add_event(
    body: LifeEventCreateRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.life_events import record_life_event

    ev = record_life_event(
        db, auth_user.id, kind=body.kind, summary=body.summary, occurred_at=body.occurred_at,
        precision=body.precision, subject=body.subject, source="manual",
    )
    if ev is None:
        raise HTTPException(status_code=403, detail="MEMORY_WRITE_NOT_GRANTED")
    return APIResponse(ok=True, data=ev)


@router.patch("/events/{event_id}", response_model=APIResponse)
def memory_edit_event(
    event_id: int,
    body: LifeEventUpdateRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.life_events import update_life_event

    ev = update_life_event(
        db, auth_user.id, event_id, summary=body.summary, occurred_at=body.occurred_at, kind=body.kind,
        subject=body.subject, precision=body.precision,
    )
    if ev is None:
        raise HTTPException(status_code=404, detail="EVENT_NOT_FOUND_OR_NOT_PERMITTED")
    return APIResponse(ok=True, data=ev)


@router.delete("/events/{event_id}", response_model=APIResponse)
def memory_delete_event(
    event_id: int,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.life_events import delete_life_event

    if not delete_life_event(db, auth_user.id, event_id):
        raise HTTPException(status_code=404, detail="EVENT_NOT_FOUND_OR_NOT_PERMITTED")
    return APIResponse(ok=True, data={"deleted": True})


# ---------------------------------------------------------------------------------------------------------------------
# H1 — memory explorer. I7 owns the read model (services/i7/memory_explorer.py); raw chat text is shown and editable only
# inside the 30-day retention window, older days come from derived summaries / events / facts. JWT identity only.
# ---------------------------------------------------------------------------------------------------------------------
def _parse_day(value: str):
    from datetime import date as _date

    try:
        return _date.fromisoformat(value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="INVALID_DATE")


@router.get("/calendar", response_model=APIResponse)
def memory_calendar(
    from_: str = Query(..., alias="from", description="YYYY-MM-DD (user-local)"),
    to: str = Query(..., description="YYYY-MM-DD (user-local), at most 70 days after from"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Days that hold a memory (counts only, no text) — drives the calendar dots."""
    from backend.app.services.i7.memory_explorer import get_calendar

    start, end = _parse_day(from_), _parse_day(to)
    if end < start or (end - start).days > 70:
        raise HTTPException(status_code=422, detail="INVALID_RANGE")
    return APIResponse(ok=True, data=get_calendar(db, auth_user.id, start, end))


@router.get("/day", response_model=APIResponse)
def memory_day(
    date: str = Query(..., description="YYYY-MM-DD (user-local)"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One local day: turns (<=30 days only), Sedi's derived summary, events, my notes/corrections and learned facts."""
    from backend.app.services.i7.memory_explorer import get_day

    return APIResponse(ok=True, data=get_day(db, auth_user.id, _parse_day(date)))


@router.get("/search", response_model=APIResponse)
def memory_search(
    q: str = Query(..., min_length=2, max_length=80),
    from_: Optional[str] = Query(None, alias="from"),
    to: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=50),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Keyword search over my memory. Days older than 30 are searched through summaries, events, notes and facts only."""
    from backend.app.services.i7.memory_explorer import search

    start = _parse_day(from_) if from_ else None
    end = _parse_day(to) if to else None
    return APIResponse(ok=True, data=search(db, auth_user.id, q, from_day=start, to_day=end, limit=limit))


@router.patch("/turns/{memory_id}", response_model=APIResponse)
def memory_edit_turn(
    memory_id: int,
    body: MemoryTurnEditRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.memory_explorer import edit_turn

    if body.user_message is None and body.sedi_response is None:
        raise HTTPException(status_code=422, detail="NOTHING_TO_UPDATE")
    turn = edit_turn(db, auth_user.id, memory_id, user_message=body.user_message, sedi_response=body.sedi_response)
    if turn is None:
        raise HTTPException(status_code=404, detail="TURN_NOT_FOUND_OR_NOT_EDITABLE")
    return APIResponse(ok=True, data=turn)


@router.delete("/turns/{memory_id}", response_model=APIResponse)
def memory_delete_turn(
    memory_id: int,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Forget one chat turn (same guarded path as /memory/forget), then re-derive that day's summary."""
    from backend.app.services.i7.memory_explorer import refresh_day_summary

    owned = db.query(models.Memory).filter(models.Memory.id == memory_id, models.Memory.user_id == auth_user.id).first()
    created_at = owned.created_at if owned is not None else None
    result = forget_memory_turn(memory_id=memory_id, auth_user=auth_user, db=db)
    refresh_day_summary(db, auth_user.id, created_at)
    return result


@router.post("/day-notes", response_model=APIResponse)
def memory_add_day_note(
    body: DayNoteCreateRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.memory_explorer import add_day_note

    note = add_day_note(db, auth_user.id, day=_parse_day(body.day), text=body.text, kind=body.kind)
    if note is None:
        raise HTTPException(status_code=403, detail="MEMORY_WRITE_NOT_GRANTED")
    return APIResponse(ok=True, data=note)


@router.patch("/day-notes/{note_id}", response_model=APIResponse)
def memory_edit_day_note(
    note_id: int,
    body: DayNoteUpdateRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.memory_explorer import update_day_note

    note = update_day_note(db, auth_user.id, note_id, text=body.text)
    if note is None:
        raise HTTPException(status_code=404, detail="NOTE_NOT_FOUND_OR_NOT_PERMITTED")
    return APIResponse(ok=True, data=note)


@router.delete("/day-notes/{note_id}", response_model=APIResponse)
def memory_delete_day_note(
    note_id: int,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i7.memory_explorer import delete_day_note

    if not delete_day_note(db, auth_user.id, note_id):
        raise HTTPException(status_code=404, detail="NOTE_NOT_FOUND_OR_NOT_PERMITTED")
    return APIResponse(ok=True, data={"deleted": True})
