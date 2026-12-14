"""R-138: ONE entry point for «may this user start this task today?» and the usage ledger.

Two independent flags, both default OFF (fail-open: any error here lets the task run):
- SEDI_USAGE_METERING_ENABLED  -> record() writes ledger rows;
- SEDI_ENTITLEMENT_ENFORCE_ENABLED -> require() refuses over-limit tasks (HTTP 429).
Free kinds (chat, notification, voice_message, gadget_connect, gadget_data) are never counted or refused.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.app import models
from backend.app.services.plans import catalog

log = logging.getLogger(__name__)


def _on(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def metering_enabled() -> bool:
    return _on("SEDI_USAGE_METERING_ENABLED")


def enforcement_enabled() -> bool:
    return _on("SEDI_ENTITLEMENT_ENFORCE_ENABLED")


def tehran_day(now_utc: Optional[datetime] = None) -> date:
    """The user's «day» for limits: Asia/Tehran calendar date (R-138; naive datetimes are treated as UTC)."""
    from datetime import timezone

    now = now_utc or datetime.utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(ZoneInfo(catalog.load().get("day_timezone", "Asia/Tehran"))).date()


def _safe_rollback(db: Session) -> None:
    try:
        db.rollback()
    except Exception:
        pass


def current_plan(db: Session, user_id: int, now_utc: Optional[datetime] = None) -> str:
    now = now_utc or datetime.utcnow()
    try:
        row = (
            db.query(models.PlanSubscription)
            .filter(models.PlanSubscription.user_id == user_id, models.PlanSubscription.status == "active")
            .filter((models.PlanSubscription.period_end.is_(None)) | (models.PlanSubscription.period_end > now))
            .order_by(models.PlanSubscription.id.desc())
            .first()
        )
        return catalog.normalize_plan(row.plan) if row else "free"
    except Exception:
        _safe_rollback(db)
        log.warning("plans.current_plan failed; using free", exc_info=False)
        return "free"


def used_today(db: Session, user_id: int, day: Optional[date] = None, exclude_kinds: Optional[list] = None,
               only_kind: Optional[str] = None) -> int:
    d = day or tehran_day()
    q = db.query(func.coalesce(func.sum(models.UsageLedger.weight), 0)).filter(
        models.UsageLedger.user_id == user_id, models.UsageLedger.day == d
    )
    if exclude_kinds:  # R-186 am.2: kinds with their own cap leave the shared pool
        q = q.filter(~models.UsageLedger.kind.in_(list(exclude_kinds)))
    if only_kind:
        q = q.filter(models.UsageLedger.kind == only_kind)
    return int(q.scalar() or 0)


def _session_active(user_id: int, kind: str, now: datetime, window: int):
    """One rolling-window predicate for eligibility checks and ledger inserts."""
    last = (
        select(models.UsageLedger.created_at)
        .where(models.UsageLedger.user_id == user_id, models.UsageLedger.kind == kind)
        .order_by(models.UsageLedger.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return last > now.replace(tzinfo=None) - timedelta(minutes=window)


def in_session(db: Session, user_id: int, kind: str, now_utc: Optional[datetime] = None) -> bool:
    """A reply strictly inside the window of the last reply continues that conversation."""
    window = catalog.session_window_min(kind)
    if not window:
        return False
    return bool(db.scalar(select(_session_active(user_id, kind, now_utc or datetime.utcnow(), window))))


@dataclass
class Decision:
    allowed: bool
    plan: str
    kind: str
    weight: int
    limit: Optional[int]
    used: int
    remaining: Optional[int]
    reason: str = "ok"  # ok | free_kind | unmetered | limit_reached | fair_use


def check(db: Session, user_id: int, kind: str, now_utc: Optional[datetime] = None) -> Decision:
    """Pure decision (does not write). Always allowed when the kind is free, both flags are OFF (no query at all, so a
    database still on revision 090 is never touched) or the lookup fails."""
    plan_id = "free"
    if not (metering_enabled() or enforcement_enabled()):
        return Decision(True, plan_id, kind, 0, None, 0, None, "unmetered")
    try:
        if catalog.is_free_kind(kind):
            return Decision(True, current_plan(db, user_id, now_utc), kind, 0, None, 0, None, "free_kind")
        weight = catalog.kind_weight(kind)
        plan_id = current_plan(db, user_id, now_utc)
        p = catalog.plan(plan_id)
        if weight and in_session(db, user_id, kind, now_utc):
            weight = 0  # R-186 am.2: this call continues a conversation already counted; it is never refused
        kind_cap = catalog.kind_daily_cap(plan_id, kind)
        if kind_cap is not None:  # R-186 am.2: this kind has its own daily cap on this plan; the shared pool is not consulted
            used_k = used_today(db, user_id, tehran_day(now_utc), only_kind=kind)
            if weight and used_k + weight > kind_cap:
                return Decision(False, plan_id, kind, weight, kind_cap, used_k, max(0, kind_cap - used_k), "limit_reached")
            return Decision(True, plan_id, kind, weight, kind_cap, used_k, max(0, kind_cap - used_k), "ok")
        used = used_today(db, user_id, tehran_day(now_utc), exclude_kinds=catalog.capped_kinds(plan_id))
        limit = p.get("daily_limit")
        cap = p.get("internal_abuse_cap")
        if limit is None:
            if cap is not None and weight and used + weight > int(cap):
                return Decision(False, plan_id, kind, weight, None, used, None, "fair_use")
            return Decision(True, plan_id, kind, weight, None, used, None, "ok")
        limit = int(limit)
        if weight and used + weight > limit:
            return Decision(False, plan_id, kind, weight, limit, used, max(0, limit - used), "limit_reached")
        return Decision(True, plan_id, kind, weight, limit, used, max(0, limit - used), "ok")
    except Exception:
        _safe_rollback(db)  # a failed statement must not poison the caller's PostgreSQL transaction
        log.warning("plans.check failed; allowing (fail-open)", exc_info=False)
        return Decision(True, plan_id, kind, 0, None, 0, None, "unmetered")


def estimate_cost_micro(kind: str, model: Optional[str], tokens_in: Optional[int], tokens_out: Optional[int]) -> Optional[int]:
    """Estimated cost in micro-USD: token price table (YAML) + the kind's fixed per-call cost."""
    cfg = catalog.load()
    micro = 0.0
    spec = (cfg.get("models") or {}).get(model or "")
    if spec and (tokens_in or tokens_out):
        micro += (tokens_in or 0) * float(spec.get("in_usd_per_m", 0)) + (tokens_out or 0) * float(spec.get("out_usd_per_m", 0))
    fixed = ((cfg.get("kinds") or {}).get(kind) or {}).get("fixed_micro")
    if fixed:
        micro += float(fixed)
    return int(round(micro)) if micro else None


def record(db: Session, user_id: int, kind: str, *, model: Optional[str] = None, tokens_in: Optional[int] = None,
           tokens_out: Optional[int] = None, now_utc: Optional[datetime] = None) -> bool:
    """Write one ledger row (only when metering is ON and the kind is not free). Never raises."""
    if not metering_enabled() or catalog.is_free_kind(kind):
        return False
    try:
        weight = catalog.kind_weight(kind)
        window = catalog.session_window_min(kind)
        if window:
            if db.get_bind().dialect.name == "postgresql":
                # The first reply has no ledger row to lock. Take a transaction lock
                # before the INSERT so READ COMMITTED sees the preceding writer's row.
                db.execute(select(func.pg_advisory_xact_lock(func.hashtext("sedi:usage:" + kind), user_id)))
            # SQLite serializes writers. Keep the lookup inside the INSERT so two
            # connections cannot both decide to charge before either writes.
            now_utc = now_utc or datetime.utcnow()
            weight = case((_session_active(user_id, kind, now_utc, window), 0), else_=weight)
        extra: Dict[str, Any] = {}
        if now_utc is not None:  # an explicit clock (tests, replays) also stamps the row so the conversation window reads the same clock
            extra["created_at"] = now_utc.replace(tzinfo=None) if now_utc.tzinfo is not None else now_utc
        db.add(models.UsageLedger(
            user_id=user_id, kind=kind[:32], weight=weight, day=tehran_day(now_utc),
            tokens_in=tokens_in, tokens_out=tokens_out, cost_micro=estimate_cost_micro(kind, model, tokens_in, tokens_out),
            model=(model or None) and model[:48], **extra,
        ))
        db.commit()
        return True
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        log.warning("plans.record failed (ignored)", exc_info=False)
        return False


class PlanLimitReached(Exception):
    def __init__(self, decision: Decision):
        super().__init__("PLAN_LIMIT_REACHED" if decision.reason != "fair_use" else "FAIR_USE_LIMIT")
        self.decision = decision


def limit_payload(d: Decision) -> Dict[str, Any]:
    """429 body: stable code + the catalog box text in every language (the app shows the box with «upgrade» / «later»)."""
    from backend.app import sedi_copy as copy

    key = "plans.limit.fair_use" if d.reason == "fair_use" else ("plans.limit.free" if d.plan == "free" else "plans.limit.plus")
    hidden = d.reason == "fair_use"
    return {
        "detail": "FAIR_USE_LIMIT" if hidden else "PLAN_LIMIT_REACHED",
        "plan": d.plan, "kind": d.kind,
        "limit": None if hidden else d.limit, "used": None if hidden else d.used,
        "message_key": key,
        "messages": {lang: copy.t(key, lang) for lang in ("fa", "ar", "en")},
        "cta": {"upgrade": {lang: copy.t("plans.limit.cta.upgrade", lang) for lang in ("fa", "ar", "en")},
                "later": {lang: copy.t("plans.limit.cta.later", lang) for lang in ("fa", "ar", "en")}} if not hidden else None,
    }


def require(db: Session, user_id: int, kind: str) -> Decision:
    """Router helper: raises PlanLimitReached only when enforcement is ON and the decision is a refusal."""
    d = check(db, user_id, kind)
    if enforcement_enabled() and not d.allowed:
        raise PlanLimitReached(d)
    return d


def usage_view(db: Session, user_id: int, language: str = "fa") -> Dict[str, Any]:
    """What the profile icon shows: plan, today's limit/used/remaining, this month's total (no internal cap)."""
    day = tehran_day()
    plan_id = current_plan(db, user_id)
    p = catalog.plan(plan_id)
    limit = p.get("daily_limit")
    month_start = day.replace(day=1)
    kind_usage: Dict[str, Any] = {}
    try:
        capped = catalog.capped_kinds(plan_id)
        used = used_today(db, user_id, day, exclude_kinds=capped)  # Codex P2: a kind with its own cap is not part of the shared pool shown here
        for k in capped:
            cap = int(catalog.kind_daily_cap(plan_id, k))
            u = used_today(db, user_id, day, only_kind=k)
            kind_usage[k] = {"limit": cap, "used": u, "remaining": max(0, cap - u)}
        month_total = (
            db.query(func.coalesce(func.sum(models.UsageLedger.weight), 0))
            .filter(models.UsageLedger.user_id == user_id, models.UsageLedger.day >= month_start)
            .scalar()
        )
    except Exception:  # tables not migrated yet (revision 090): show zero usage instead of failing
        _safe_rollback(db)
        used, month_total = 0, 0
    return {
        "plan": plan_id,
        "plan_name": (p.get("name") or {}).get(language if language in ("fa", "ar", "en") else "fa") or plan_id,
        "day": day.isoformat(),
        "daily_limit": limit,
        "unlimited": limit is None,
        "used_today": used,
        "remaining_today": None if limit is None else max(0, int(limit) - used),
        "used_this_month": int(month_total or 0),
        "kind_usage": kind_usage,  # R-186 am.2: per-kind caps and their use (empty while no cap is set)
        "metering_on": metering_enabled(),
        "enforcement_on": enforcement_enabled(),
    }


def grant(db: Session, user_id: int, plan_id: str, days: int = 30, *, provider: str = "manual", provider_ref: Optional[str] = None,
          commit: bool = True) -> models.PlanSubscription:
    """Activate a paid plan period (used by the payment layer after a verified payment, or manually). Replaces older active rows."""
    plan_id = catalog.normalize_plan(plan_id)
    now = datetime.utcnow()
    for old in db.query(models.PlanSubscription).filter(models.PlanSubscription.user_id == user_id, models.PlanSubscription.status == "active").all():
        old.status = "expired" if old.period_end and old.period_end <= now else "canceled"
    sub = models.PlanSubscription(user_id=user_id, plan=plan_id, status="active", period_start=now,
                                  period_end=now + timedelta(days=days), provider=provider, provider_ref=provider_ref)
    db.add(sub)
    if commit:
        db.commit()
        db.refresh(sub)
    else:
        db.flush()  # the caller commits payment + activation together
    return sub
