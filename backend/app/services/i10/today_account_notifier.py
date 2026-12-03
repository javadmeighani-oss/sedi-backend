"""R-133 P3b (Javad 2026-12-04, am.7): the «حساب امروز» notification - the push that CONTINUES what the chat and the Lifestyle icon already hold.

ONE system, not a side channel (R-019 / R-126 am.4 / R-108): it goes through the same I10 intake as every proactive message (gate4 policy, send guard, reactions R-023/R-039/R-058),
rides the existing I8 scan tick (no new scheduler), is flag-gated (``SEDI_I8_TODAY_NOTIFY_ENABLED``, default OFF) and reads the SAME ``today_state`` account the chat and the icon read:
  morning  (09:00, shifted to 10:30 after dislikes) - «today's account is ready»;
  evening  (19:30, shifted to 18:00 after dislikes) - only when the day still has something open (nothing eaten reported / exercise still due): ONE gentle question.
The LOCK SCREEN carries no calorie figure (the push is the doorway); the chat opened from it (``family_opener``) states the numbers and asks ONE question, and the user's short answer
(«ناهار قورمه سبزی خوردم», «نیم ساعت پیاده‌روی کردم») is recorded by the chat handlers into the SAME ledger - so the next push already knows. Nothing is sent to a user whose calorie
numbers are withheld (an eating-disorder signal, a child), to anyone who never touched lifestyle in the last 30 days, or when the user has already told Sedi today.
Reactions adapt, never stop (R-023): after dislikes the TIME shifts and the gap widens."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from backend.app import models, sedi_copy
from backend.app.schemas.notification import NotificationPayload
from backend.app.services.gate4.notification_context import (
    NotificationCategory,
    NotificationRiskLevel,
    NotificationSourceType,
    sanitize_notification_context,
)
from backend.app.services.i10.policy_types import I10SemanticFamily
from backend.app.services.i10.self_producer_adapter import enqueue_self_scheduler_notification
from backend.app.services.section10.feature_flags import _env_flag_enabled

logger = logging.getLogger(__name__)

KINDS = ("morning", "evening")
ALERT_CODE = "i8_today_account"
SEND_TIMES = {"morning": "09:00", "evening": "19:30"}
SHIFTED_TIMES = {"morning": "10:30", "evening": "18:00"}
WINDOW_HOURS = 3
ACTIVE_DAYS = 30  # only users who touched lifestyle (a report, a meal, a weight, an energy answer) in the last month
LEDGER_TYPES = ("lifestyle_activity", "lifestyle_meal", "lifestyle_weight", "lifestyle_energy")


def today_notify_enabled() -> bool:
    return _env_flag_enabled("SEDI_I8_TODAY_NOTIFY_ENABLED")


def template_key(kind: str) -> str:
    return f"today_account_{kind}"


# ---- the decision (pure) -----------------------------------------------------------------------------------------------------------------------------
def _in_window(local_now: datetime, hhmm: str) -> bool:
    hh, mm = (int(x) for x in hhmm.split(":"))
    start = local_now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return start <= local_now <= start + timedelta(hours=WINDOW_HOURS)


def decide(local_now: datetime, state: dict, *, sent_today: set, shifted: bool = False) -> Optional[str]:
    """The kind due now («morning» / «evening») or None. ``state`` = the ``today_state`` read model; ``sent_today`` = the kinds already sent on the user's local day.
    Pure: withheld / unknown ranges and days with nothing open send nothing."""
    energy = state.get("energy") or {}
    account = state.get("account") or {}
    if energy.get("state") == "withheld":
        return None
    burn = (account.get("burn") or {}).get("left_kcal")
    intake = account.get("intake") or {}
    if energy.get("state") != "ok" and not burn:
        return None  # nothing to say yet: the chat asks the missing facts when the user talks
    times = SHIFTED_TIMES if shifted else SEND_TIMES
    told = intake.get("eaten_kcal") or (account.get("burn") or {}).get("done_kcal") or (state.get("today") or {}).get("reports")  # Codex P2, PR 252: an activity report without minutes counts too
    if "morning" not in sent_today and _in_window(local_now, times["morning"]) and not told:
        return "morning"
    nothing_eaten = energy.get("state") == "ok" and not intake.get("eaten_kcal")
    if "evening" not in sent_today and _in_window(local_now, times["evening"]) and (nothing_eaten or burn):
        return "evening"
    return None


def build_text(kind: str, lang: str) -> tuple[str, str]:
    """(title, body) of the push - lock-screen safe: no calorie figure, no illness (R-084 relaxation does not apply: nothing here names an item)."""
    return sedi_copy.t(f"today.notify.{kind}.title", lang), sedi_copy.t(f"today.notify.{kind}.body", lang)


def _payload(uid: int, kind: str, lang: str, key: str) -> NotificationPayload:
    title, body = build_text(kind, lang)
    return NotificationPayload(
        user_id=uid,
        type="connection_ping",
        title=title,
        body=body,
        priority="normal",
        dedupe_key=key,
        metadata={"alert_code": ALERT_CODE, "kind": kind, "action_domain": "lifestyle"},
        category=NotificationCategory.CARE_FOLLOW_UP.value,
        source_type=NotificationSourceType.USER_GOAL.value,
        source_id=f"today_account:{kind}",
        risk_level=NotificationRiskLevel.INFORMATIONAL.value,
        template_key=template_key(kind),
        context=sanitize_notification_context({"template_key": template_key(kind), "trigger_reason": ALERT_CODE, "action_hint": "lifestyle"}),
        privacy_class="PRIVATE",
    )


# ---- the chat opened from the push (R-052) ----------------------------------------------------------------------------------------------------------
def opener(db: Session, user_id: int, notification: models.Notification, lang: str) -> Optional[str]:
    """The specific opener: the numbers of today's account (the push carried none) and ONE question; None = the generic opener stays (withheld / nothing to say)."""
    try:
        from backend.app.services.i8 import today as td

        kind = "evening" if (notification.template_key or "").endswith("_evening") else "morning"
        state = td.today_state(db, int(user_id), lang)
        energy = state.get("energy") or {}
        if energy.get("state") == "withheld":
            return None
        account = state.get("account") or {}
        burn = (account.get("burn") or {}).get("left_kcal")
        intake = account.get("intake") or {}
        if kind == "morning":
            if energy.get("state") == "ok" and burn:
                return sedi_copy.t("today.notify.opener.morning", lang, low=energy["low"], high=energy["high"], burn=burn)
            if energy.get("state") == "ok":
                return sedi_copy.t("today.notify.opener.morning_intake", lang, low=energy["low"], high=energy["high"])
            return sedi_copy.t("today.notify.opener.burn_only", lang, burn=burn) if burn else None
        if energy.get("state") == "ok" and not intake.get("eaten_kcal"):
            return sedi_copy.t("today.notify.opener.evening_meals", lang)
        if burn:
            return sedi_copy.t("today.notify.opener.evening_burn", lang, burn=burn)
        return None
    except Exception:  # noqa: BLE001
        logger.info("today_account_opener_failed")
        return None


# ---- the tick ------------------------------------------------------------------------------------------------------------------------------------------
def _recent_user_ids(db: Session, since: datetime, limit: int, *, now_utc: Optional[datetime] = None) -> list[int]:
    """The active users one tick looks at: at most ``limit``; when there are more, the window ROTATES with the clock (a different slice every minute, stable order), so every
    active user is reached within a few ticks instead of the same first ``limit`` forever (Codex P2, PR 252). Ids only - cheap."""
    rows = (
        db.query(models.InteractionEvent.user_id)
        .filter(models.InteractionEvent.event_type.in_(LEDGER_TYPES), models.InteractionEvent.created_at >= since)
        .distinct()
        .order_by(models.InteractionEvent.user_id)
        .all()
    )
    ids = [int(r[0]) for r in rows if r[0]]
    if len(ids) <= limit:
        return ids
    start = ((int((now_utc or datetime.now(timezone.utc)).timestamp()) // 60) * limit) % len(ids)
    return (ids + ids)[start:start + limit]


def _sent_kinds(db: Session, user_id: int, local_midnight_utc: datetime) -> set:
    rows = (
        db.query(models.Notification.template_key)
        .filter(models.Notification.user_id == int(user_id), models.Notification.created_at >= local_midnight_utc,
                models.Notification.template_key.in_([template_key(k) for k in KINDS]))
        .all()
    )
    return {str(r[0])[len("today_account_"):] for r in rows}


def process_today_account(db: Session, *, now_utc: Optional[datetime] = None, force: bool = False, limit: int = 300) -> int:
    """Send the «حساب امروز» pushes that are due. Returns how many were enqueued. Flag OFF = 0."""
    if not force and not today_notify_enabled():
        return 0
    from zoneinfo import ZoneInfo

    from backend.app.services.i10.motivation_notifier import kind_reaction_state  # noqa: F401  (the same reaction vocabulary)
    from backend.app.services.i10.plan_progress import feedback_state
    from backend.app.services.i8 import today as td
    from backend.app.services.i8.local_day import local_today_for_user

    when = now_utc or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    since = when.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(days=ACTIVE_DAYS)
    sent = 0
    for uid in _recent_user_ids(db, since, limit, now_utc=when):
        try:
            tz_name, today = local_today_for_user(db, uid, now_utc=when)
            local_now = when.astimezone(ZoneInfo(tz_name))
            midnight_utc = local_now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
            row = db.query(models.User.preferred_language).filter(models.User.id == uid).first()
            lang = ((row[0] if row and row[0] else "fa") or "fa").strip().lower().split("-")[0]
            lang = lang if lang in ("fa", "en", "ar") else "en"
            fb = feedback_state(db, uid, when)
            state = td.today_state(db, uid, lang, now=when)
            kind = decide(local_now, state, sent_today=_sent_kinds(db, uid, midnight_utc), shifted=bool(fb.get("shift_time")))
            if kind is None:
                continue
            key = f"i10:self:today_account:{uid}:{kind}:{today.isoformat()}"
            notif = enqueue_self_scheduler_notification(
                db, user_id=uid, payload=_payload(uid, kind, lang, key),
                semantic_family=I10SemanticFamily.EXERCISE_PLAN_FOLLOW_UP, candidate_key=key, source_type="i8_today_account", source_id=f"{kind}:{today.isoformat()}")
            if notif is not None:
                sent += 1
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("[I8-today-account] user=%s failed", uid)
    return sent
