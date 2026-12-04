"""R-149: the times of a programme become REAL reminders in the one reminder owner (My Schedule v2 = ``UserEvent`` + recurrence_rule, delivered by I10).

No second scheduler and no new notification family: every timed step of an active programme is ONE recurring ``UserEvent`` (source ``conversation``,
shown on the schedule page as «از چت») whose title names the programme and the step (R-111 precision). The marker ``programme:<id>:<item key>`` in
``notes`` ties the event to its programme, so editing / pausing / archiving the programme replaces or cancels exactly its own reminders.
Fail-open: a problem here never breaks the programme or the chat (the card still exists, only the reminders are missing)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Optional

from backend.app import models, sedi_copy

logger = logging.getLogger(__name__)

_BYDAY = {1: "MO", 2: "TU", 3: "WE", 4: "TH", 5: "FR", 6: "SA", 7: "SU"}


def marker(programme_id: str, item_key: str = "") -> str:
    return f"programme:{programme_id}:{item_key}"


def rule_for(days: list) -> Optional[str]:
    """The recurrence shape the scheduler understands for these ISO weekdays (1 = Monday ... 7 = Sunday); every day = ``FREQ=DAILY``."""
    ordered = sorted({int(d) for d in days or [] if int(d) in _BYDAY})
    if not ordered:
        return None
    if len(ordered) == 7:
        return "FREQ=DAILY"
    return "FREQ=WEEKLY;BYDAY=" + ",".join(_BYDAY[d] for d in ordered)


def first_start_local(days: list, hhmm: str, tz_name: str, now_utc: Optional[datetime] = None) -> Optional[datetime]:
    """The next local occurrence (a chosen weekday at ``hhmm``) strictly after now, as the naive LOCAL wall-clock time the schedule owner stores
    (``UserEvent.starts_at`` is local wall-clock and is localized with ``UserEvent.timezone``); None when the inputs are unusable."""
    try:
        import pytz

        hour, minute = (int(x) for x in hhmm.split(":"))
        try:
            tz = pytz.timezone(tz_name)
        except Exception:  # noqa: BLE001
            tz = pytz.timezone("Asia/Tehran")
        now = (now_utc or datetime.utcnow()).replace(tzinfo=pytz.utc).astimezone(tz)
        wanted = {int(d) for d in days} or set(range(1, 8))
        for offset in range(0, 8):
            day = (now + timedelta(days=offset)).replace(hour=hour, minute=minute, second=0, microsecond=0, tzinfo=None)
            if day.isoweekday() in wanted and tz.localize(day) > now:
                return day
    except Exception:  # noqa: BLE001
        logger.info("programme_reminder_start_failed")
    return None


def _title(programme: dict, item: dict, lang: str) -> str:
    name = item.get("name") or ""
    if not name:
        try:
            from backend.app.services.i8 import programmes as pg

            name = pg._item_name(programme, item, lang)
        except Exception:  # noqa: BLE001
            name = ""
    return sedi_copy.t("programme.reminder.title", lang, title=programme.get("title") or "", item=name or programme.get("title") or "")[:256]


def cancel(db, user_id: int, programme_id: str) -> int:
    """Cancel every reminder of this programme (soft, like the schedule page's delete); returns how many were cancelled."""
    count = 0
    try:
        from backend.app.services.gate2_data_service import delete_event

        rows = (db.query(models.UserEvent)
                .filter(models.UserEvent.user_id == int(user_id), models.UserEvent.status != "cancelled",
                        models.UserEvent.notes.like(marker(programme_id) + "%")).all())
        for row in rows:
            delete_event(db, int(user_id), row.id)
            count += 1
    except Exception:  # noqa: BLE001
        logger.info("programme_reminder_cancel_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    return count


def sync(db, user_id: int, programme: dict, lang: str = "fa", *, now_utc: Optional[datetime] = None) -> int:
    """Make the reminders match the programme: cancel the old ones, then (only while the programme is ACTIVE) one recurring reminder per timed step.
    Returns the number of reminders now set. Never raises."""
    try:
        cancel(db, user_id, programme["id"])
        if programme.get("status") != "active":
            return 0
        from backend.app.schemas.gate2 import EventCreateIn
        from backend.app.services.gate2_data_service import create_event
        from backend.app.services.gate4.user_chat_reminder import _load_timezone

        tz_name = _load_timezone(db, int(user_id))
        made = 0
        for item in programme.get("items") or []:
            time = item.get("time")
            days = item.get("days") or []
            rule = rule_for(days)
            start = first_start_local(days, time, tz_name, now_utc) if time else None
            if not (time and rule and start):
                continue
            create_event(db, int(user_id), EventCreateIn(
                title=_title(programme, item, lang), event_domain="lifestyle", event_type="other", starts_at=start, timezone=tz_name,
                source="conversation", reminder_enabled=True, recurrence_rule=rule, importance="normal",
                description="R-149 programme reminder", notes=marker(programme["id"], str(item.get("key") or ""))))
            made += 1
        return made
    except Exception:  # noqa: BLE001
        logger.info("programme_reminder_sync_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return 0
