"""R-145 / R-146 / R-147 / R-148 (Javad 2026-12-05): DURABLE PROGRAMMES - the exercise and nutrition programmes Sedi prepares WITH the user.

* ONE store: the consent-gated I6 fact ``preferences.programmes`` (JSON, vocabulary-only - NO migration, no new table), the same place
  ``plan_settings`` lives. Chat, the Lifestyle pages, notifications and reports all read it; nothing is copied.
* A programme is made by Sedi in conversation (chat or voice) - there is NO manual setup in the app and no public «create» endpoint.
  :func:`create_programme` is the internal door the conversation layer calls; it validates everything and FAILS CLOSED:
  weight loss / gain obey the energy guard (no reduction for a teen / older adult / pregnancy / an eating-disorder signal), the allergy
  answer comes first, foods and activities must exist in the catalogs (real figures only), and a care programme for a condition needs the
  clinical safety clearance (``safety_cleared``) from the caller - never a drug start / stop / dose.
* Every programme is its own CARD: ``kind``, ``title``, items (exercise: activity, days, time, sets x reps or minutes; nutrition: meal slot,
  time, real foods + portions), the session kcal COMPUTED from the same MET / food tables the ledger uses, and its own progress.
* «Done» and the user's FEEDBACK go to the one lifelong ledger (``interaction_events``) with the programme id, so the per-programme chart,
  the general chart, chat and I7 read the same facts (R-108 / R-115). Feedback = easy | ok | hard | unsuitable | pain.
* Deterministic, fail-open for reads (an error returns an empty answer, never breaks the caller), no model call.
"""
from __future__ import annotations

import json
import logging
import math
import re
import uuid
import zlib
from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app import models, sedi_copy
from backend.app.services.i8 import body_model as bm
from backend.app.services.i8 import food_energy as fe
from backend.app.services.i8 import today as td

logger = logging.getLogger(__name__)

FACT_DOMAIN = "preferences"
FACT_KEY = "programmes"
LEDGER_FEEDBACK = "lifestyle_programme_feedback"
LEDGER_CHANGED = "lifestyle_programme_changed"  # R-166: a programme was replaced / paused / finished / archived - I7 timeline keeps every change
LEDGER_SKIP = "lifestyle_programme_skip"  # R-159: «not done» + the bounded reason
SKIP_REASONS = ("no_time", "tired", "pain", "too_hard", "other")
MAX_SKIPS = 90
LOG_DAYS = 7

DOMAINS = ("nutrition", "exercise")
KINDS = {
    "nutrition": ("weight_loss", "weight_gain", "maintenance", "condition_care", "other"),
    "exercise": ("physio", "gym", "home", "sport", "walking", "other"),
}
SOURCES = ("chat", "physio", "coach", "doctor")
STATUSES = ("active", "paused", "done", "archived")
RATINGS = ("easy", "ok", "hard", "unsuitable", "pain")
SLOTS = ("breakfast", "lunch", "dinner", "snack", "drink")

MAX_PROGRAMMES = 20
MAX_ITEMS = 30
MAX_FEEDBACK = 60
MAX_TITLE = 80
MAX_TEXT = 300
MAX_NOTE = 1500  # R-163: the programme note carries the explained proposal (why for the job / area + the safety lines) whole
MAX_MINUTES = 600
SECONDS_PER_REP, REST_SECONDS_PER_SET = 4, 60  # the honest estimate of a set when only sets x reps are known


class ProgrammeError(ValueError):
    """``code`` is machine-readable (``DOMAIN_INVALID``, ``ALLERGY_FIRST``, ``SAFETY_GATE_REQUIRED`` ...)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------------------------------------------------------------------------------------- store
def _stored(db: Session, user_id: int) -> dict:
    """The raw blob ``{"v": 1, "items": [...]}``; ``{}`` when nothing is stored or reading is not permitted. Never raises."""
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=FACT_DOMAIN):
            if row.key == FACT_KEY:
                data = json.loads(row.value_json or "{}")
                return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        logger.info("programmes_read_failed")
    return {}


def _write(db: Session, user_id: int, blob: dict) -> None:
    """Consent-gated I6 write (raises ConsentDenied / MemoryWriteError to the caller)."""
    from backend.app.services.i6.memory_writes import write_fact

    write_fact(db, int(user_id), FACT_DOMAIN, FACT_KEY, blob, commit=True)


def _items(db: Session, user_id: int) -> list[dict]:
    raw = _stored(db, user_id).get("items")
    return [p for p in raw if isinstance(p, dict) and p.get("id")] if isinstance(raw, list) else []


def _today(db: Session, user_id: int, now: Optional[datetime]) -> date:
    return td._local_today(db, int(user_id), now)


# ----------------------------------------------------------------------------------------------------------------------------------------- validation
def _clip(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _valid_hhmm(value: Any) -> Optional[str]:
    text = str(value or "").strip()
    if not re.fullmatch(r"\d{2}:\d{2}", text):
        return None
    return text if int(text[:2]) <= 23 and int(text[3:]) <= 59 else None


def _days(value: Any) -> list[int]:
    if value in (None, [], ()):
        return [1, 2, 3, 4, 5, 6, 7]
    if not isinstance(value, (list, tuple)):
        raise ProgrammeError("DAYS_INVALID")
    try:
        days = sorted({int(d) for d in value})
    except (TypeError, ValueError) as exc:
        raise ProgrammeError("DAYS_INVALID") from exc
    if not days or any(d < 1 or d > 7 for d in days):
        raise ProgrammeError("DAYS_INVALID")
    return days


def _minutes_of(sets: Optional[int], reps: Optional[int], minutes: Optional[int]) -> Optional[int]:
    if minutes is not None:
        return minutes
    if sets and reps:
        return max(1, int(math.ceil(sets * (reps * SECONDS_PER_REP + REST_SECONDS_PER_SET) / 60.0)))
    return None


def _clean_exercise_item(raw: Any, index: int) -> dict:
    if not isinstance(raw, dict):
        raise ProgrammeError("ITEM_INVALID")
    activity = str(raw.get("activity") or "").strip()
    if activity not in bm.ACTIVITIES:
        raise ProgrammeError("ACTIVITY_UNKNOWN")
    sets, reps, minutes = raw.get("sets"), raw.get("reps"), raw.get("minutes")
    for number, low, high in ((sets, 1, 20), (reps, 1, 200), (minutes, 1, MAX_MINUTES)):
        if number is not None and not (isinstance(number, int) and not isinstance(number, bool) and low <= number <= high):
            raise ProgrammeError("NUMBER_INVALID")
    total = _minutes_of(sets, reps, minutes)
    if total is None or total > MAX_MINUTES:
        raise ProgrammeError("MINUTES_REQUIRED")
    time = raw.get("time")
    if time not in (None, "") and _valid_hhmm(time) is None:
        raise ProgrammeError("TIME_INVALID")
    item = {"key": f"i{index + 1}", "activity": activity, "days": _days(raw.get("days")), "time": _valid_hhmm(time),
            "sets": sets, "reps": reps, "minutes": total, "note": _clip(raw.get("note"), MAX_TEXT) or None}
    if raw.get("role") == "warm_up":  # R-164: the session's own warm-up step (a named card of its own, not a library move)
        item["role"] = "warm_up"
    move = str(raw.get("move") or "").strip()
    if move:  # R-162: the library move behind the step, so the card can show HOW to do it (unknown ids are dropped, never an error)
        try:
            from backend.app.services.i8 import move_library as ml

            if move in ml.MOVES:
                item["move"] = move
        except Exception:  # noqa: BLE001
            pass
    return item


def _clean_nutrition_item(raw: Any, index: int, allergens: set) -> dict:
    if not isinstance(raw, dict):
        raise ProgrammeError("ITEM_INVALID")
    slot = str(raw.get("slot") or "").strip()
    if slot not in SLOTS:
        raise ProgrammeError("SLOT_INVALID")
    foods = raw.get("foods")
    if not isinstance(foods, list) or not foods or len(foods) > 12:
        raise ProgrammeError("FOODS_REQUIRED")
    clean = []
    for f in foods:
        if not isinstance(f, dict) or f.get("food") not in fe.FOODS:
            raise ProgrammeError("FOOD_UNKNOWN")
        try:
            qty = float(f.get("qty") or 1.0)
        except (TypeError, ValueError) as exc:
            raise ProgrammeError("NUMBER_INVALID") from exc
        if not (0.25 <= qty <= 20):
            raise ProgrammeError("NUMBER_INVALID")
        if fe.FOODS[f["food"]]["allergens"] & allergens:
            raise ProgrammeError("ALLERGEN_BLOCKED")
        clean.append({"food": f["food"], "qty": qty})
    time = raw.get("time")
    if time not in (None, "") and _valid_hhmm(time) is None:
        raise ProgrammeError("TIME_INVALID")
    out = {"key": f"i{index + 1}", "slot": slot, "days": _days(raw.get("days")), "time": _valid_hhmm(time), "foods": clean,
           "note": _clip(raw.get("note"), MAX_TEXT) or None}
    try:  # R-163: the approximate energy of a protein supplement taken with this meal (not a table food); counted wherever the meal's energy is read
        extra = int(raw.get("extra_kcal") or 0)
    except (TypeError, ValueError):
        extra = 0
    if 0 < extra <= 400:
        out["extra_kcal"] = extra
    alternatives = []  # R-163: the substitutes of a meal - same kind of energy, other foods; never an allergen (the same checks as the meal itself)
    for alt in (raw.get("alternatives") or [])[:3] if isinstance(raw.get("alternatives"), list) else []:
        if not isinstance(alt, dict) or alt.get("food") not in fe.FOODS or fe.FOODS[alt["food"]]["allergens"] & allergens:
            continue
        try:
            qty = float(alt.get("qty") or 1.0)
        except (TypeError, ValueError):
            continue
        if 0.25 <= qty <= 20:
            alternatives.append({"food": alt["food"], "qty": qty})
    if alternatives:
        out["alternatives"] = alternatives
    return out


def _guard_goal(db: Session, user_id: int, kind: str, today: date) -> None:
    """The R-133 energy guard: a reduction / gain programme is allowed only where the energy budget would allow the same goal."""
    from backend.app.services.i8 import energy_budget as eb

    profile = eb.get_profile(db, user_id)
    if profile.get("ed_signal"):
        raise ProgrammeError("EATING_DISORDER_SIGNAL")
    prof = td._profile(db, user_id, today)
    goal = "lose" if kind == "weight_loss" else "gain"
    allowed, _reasons = eb.effective_goal(goal, prof.get("stage"), prof.get("sex"), profile.get("pregnant"))
    if allowed != goal:
        raise ProgrammeError("GOAL_NOT_ALLOWED")


def create_programme(db: Session, user_id: int, *, domain: str, kind: str, title: str, items: list, source: str = "chat",
                     label: Optional[str] = None, note: Optional[str] = None, safety_cleared: bool = False,
                     now: Optional[datetime] = None, group: Optional[str] = None) -> dict:
    """Validate and store ONE programme (the conversation layer's door). A second call with the same domain + kind + title REPLACES it
    (its id, creation day and feedback history stay). Raises :class:`ProgrammeError`; consent errors propagate from the I6 write."""
    if domain not in DOMAINS:
        raise ProgrammeError("DOMAIN_INVALID")
    if kind not in KINDS[domain]:
        raise ProgrammeError("KIND_INVALID")
    if source not in SOURCES:
        raise ProgrammeError("SOURCE_INVALID")
    title = _clip(title, MAX_TITLE)
    if not title:
        raise ProgrammeError("TITLE_REQUIRED")
    if not isinstance(items, list) or not items or len(items) > MAX_ITEMS:
        raise ProgrammeError("ITEMS_REQUIRED")
    label = _clip(label, MAX_TITLE) or None
    if kind == "condition_care":
        if not label:
            raise ProgrammeError("LABEL_REQUIRED")
        if not safety_cleared:  # fail closed: a care programme for a condition needs the clinical gate (I5 knowledge + I4 safety)
            raise ProgrammeError("SAFETY_GATE_REQUIRED")
    day = _today(db, user_id, now)
    if domain == "nutrition":
        if kind in ("weight_loss", "weight_gain"):
            _guard_goal(db, user_id, kind, day)
        from backend.app.services.i8 import food_chat as fc

        known, allergens = fc._allergens(db, user_id)
        if not known:
            raise ProgrammeError("ALLERGY_FIRST")  # R-008: no food plan by guess - the allergy answer comes first, asked in chat
        clean = [_clean_nutrition_item(it, i, allergens) for i, it in enumerate(items)]
    else:
        clean = [_clean_exercise_item(it, i) for i, it in enumerate(items)]
    stamp = (now or datetime.utcnow()).replace(microsecond=0).isoformat()
    blob = _stored(db, user_id)
    programmes = _items(db, user_id)
    same = next((p for p in programmes if p.get("domain") == domain and p.get("kind") == kind and str(p.get("title", "")).lower() == title.lower()), None)
    if same is None and len(programmes) >= MAX_PROGRAMMES:
        raise ProgrammeError("TOO_MANY_PROGRAMMES")
    programme = {"id": same["id"] if same else uuid.uuid4().hex[:12], "domain": domain, "kind": kind, "title": title, "label": label,
                 "status": "active", "source": source, "note": _clip(note, MAX_NOTE) or None, "items": clean,
                 "created_day": same.get("created_day") if same else day.isoformat(), "created_at": same.get("created_at") if same else stamp,
                 "updated_at": stamp, "feedback": list(same.get("feedback") or []) if same else [],
                 "group": (_clip(group, 40) or None) if group else (same.get("group") if same else None)}  # R-162: programmes of one merged fitness plan share a group
    programmes = [p for p in programmes if p.get("id") != programme["id"]] + [programme]
    _write(db, user_id, {"v": 1, "items": programmes})
    if same is not None:
        _note_change(db, user_id, programme, "replaced")
    return programme


def _note_change(db: Session, user_id: int, programme: dict, action: str) -> None:
    """R-166: every change of a programme (replaced by a new version, paused, resumed, finished, archived) is a ledger row, so the I7 timeline never loses it. Fail-open."""
    try:
        _event(db, user_id, LEDGER_CHANGED, f"programme:{programme['id']}:{action}:{str(programme.get('updated_at') or '')[:19]}",
               {"programme_id": programme["id"], "domain": programme.get("domain"), "kind": programme.get("kind"), "title": _clip(programme.get("title"), 60), "action": action,
                "items": len(programme.get("items") or [])}, "chat")
    except Exception:  # noqa: BLE001 - the programme is saved; the timeline row is a follow-on
        logger.info("programme_change_event_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


def _replace(db: Session, user_id: int, programme: dict) -> None:
    programmes = [programme if p.get("id") == programme["id"] else p for p in _items(db, user_id)]
    _write(db, user_id, {"v": 1, "items": programmes})


def find(db: Session, user_id: int, programme_id: str) -> Optional[dict]:
    return next((p for p in _items(db, user_id) if p.get("id") == programme_id), None)


def set_status(db: Session, user_id: int, programme_id: str, status: str, *, now: Optional[datetime] = None, lang: str = "fa") -> dict:
    """Pause / resume / finish / archive. The programme's REAL reminders follow its status (R-149): only an active programme reminds."""
    if status not in STATUSES:
        raise ProgrammeError("STATUS_INVALID")
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    programme["status"] = status
    if status != "archived":
        programme.pop("deleted_at", None)  # R-168: any other status brings a deleted programme back
    programme["updated_at"] = (now or datetime.utcnow()).replace(microsecond=0).isoformat()
    _replace(db, user_id, programme)
    _note_change(db, user_id, programme, status)
    try:
        from backend.app.services.i8 import programme_reminders as pr

        pr.sync(db, user_id, programme, lang if lang in ("fa", "ar", "en") else "fa")
    except Exception:  # noqa: BLE001 - the status is saved; the reminders are a follow-on
        logger.info("programme_status_reminders_failed")
    return programme


def rename(db: Session, user_id: int, programme_id: str, title: str, *, now: Optional[datetime] = None, lang: str = "fa") -> dict:
    """R-168: the user gives an existing programme a new name (id, items and history stay). Two programmes of the same kind never share a name."""
    title = _clip(title, MAX_TITLE)
    if not title:
        raise ProgrammeError("TITLE_REQUIRED")
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    clash = next((p for p in _items(db, user_id) if p.get("id") != programme_id and p.get("domain") == programme.get("domain")
                  and p.get("kind") == programme.get("kind") and str(p.get("title", "")).lower() == title.lower() and p.get("status") != "archived"), None)
    if clash is not None:
        raise ProgrammeError("TITLE_TAKEN")
    programme["title"] = title
    programme["updated_at"] = (now or datetime.utcnow()).replace(microsecond=0).isoformat()
    _replace(db, user_id, programme)
    _note_change(db, user_id, programme, "renamed")
    return programme


def retime(db: Session, user_id: int, programme_id: str, *, time: Optional[str] = None, days: Optional[list] = None, slot: Optional[str] = None,
           only_time: Optional[str] = None, now: Optional[datetime] = None, lang: str = "fa") -> dict:
    """R-168: the user changes WHEN a programme happens - the clock time of its timed steps and / or its weekdays - in chat. ``slot`` limits a time change to
    one meal slot of a nutrition programme. Validated like creation; the real reminders follow (programme_reminders.sync). Raises ProgrammeError."""
    if time is None and days is None:
        raise ProgrammeError("NOTHING_TO_CHANGE")
    if time is not None and _valid_hhmm(time) is None:
        raise ProgrammeError("TIME_INVALID")
    new_days = _days(days) if days is not None else None
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    changed = 0
    for item in programme.get("items") or []:
        if new_days is not None:
            item["days"] = list(new_days)
            changed += 1
        if time is not None and item.get("time") and (slot is None or item.get("slot") == slot) and (only_time is None or item.get("time") == only_time):
            item["time"] = _valid_hhmm(time)
            changed += 1
    if not changed:
        raise ProgrammeError("NOTHING_TO_CHANGE")
    programme["updated_at"] = (now or datetime.utcnow()).replace(microsecond=0).isoformat()
    _replace(db, user_id, programme)
    _note_change(db, user_id, programme, "edited")
    try:
        from backend.app.services.i8 import programme_reminders as pr

        pr.sync(db, user_id, programme, lang if lang in ("fa", "ar", "en") else "fa")
    except Exception:  # noqa: BLE001 - the change is saved; the reminders are a follow-on
        logger.info("programme_retime_reminders_failed")
    return programme


def delete(db: Session, user_id: int, programme_id: str, *, now: Optional[datetime] = None, lang: str = "fa") -> dict:
    """R-168: a SOFT delete - the programme leaves every list and stops reminding, but its history stays in memory (R-166) and ``restore`` brings it back."""
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    programme["deleted_at"] = (now or datetime.utcnow()).replace(microsecond=0).isoformat()
    _replace(db, user_id, programme)
    set_status(db, user_id, programme_id, "archived", now=now, lang=lang)
    return find(db, user_id, programme_id) or programme


def restore(db: Session, user_id: int, programme_id: str, *, now: Optional[datetime] = None, lang: str = "fa") -> dict:
    """R-168: take a deleted (archived) programme back."""
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    programme.pop("deleted_at", None)
    _replace(db, user_id, programme)
    return set_status(db, user_id, programme_id, "active", now=now, lang=lang)


def deleted_recently(db: Session, user_id: int, *, now: Optional[datetime] = None, hours: int = 24) -> Optional[dict]:
    """The programme the user deleted last (within ``hours``) - what «bring it back» means."""
    cutoff = ((now or datetime.utcnow()) - timedelta(hours=hours)).replace(microsecond=0).isoformat()
    rows = [p for p in _items(db, user_id) if p.get("deleted_at") and str(p["deleted_at"]) >= cutoff and p.get("status") == "archived"]
    rows.sort(key=lambda p: str(p.get("deleted_at")), reverse=True)
    return rows[0] if rows else None


# ---------------------------------------------------------------------------------------------------------------------------------- ledger writes
def _event(db: Session, user_id: int, event_type: str, source_id: str, meta: dict, channel: str) -> None:
    from backend.app.services.gate4.interaction_event_service import create_interaction_event

    create_interaction_event(db, user_id=int(user_id), event_type=event_type, source=channel, source_type="lifestyle", source_id=source_id, metadata=meta)
    db.commit()


def add_feedback(db: Session, user_id: int, programme_id: str, rating: str, text: Optional[str] = None, *, item_key: Optional[str] = None,
                 channel: str = "schedule", now: Optional[datetime] = None, lang: Optional[str] = None) -> dict:
    """Keep the user's feedback on a programme (and one of its items): on the programme card AND in the ledger Sedi reads everywhere.
    Returns ``{"programme", "line"}`` - ``line`` is Sedi's catalog answer (pain / dizziness -> stop and a doctor, never a prescription)."""
    if rating not in RATINGS:
        raise ProgrammeError("RATING_INVALID")
    if channel not in td.CHANNELS:
        raise ProgrammeError("CHANNEL_INVALID")
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    if item_key is not None and item_key not in {i.get("key") for i in programme.get("items") or []}:
        raise ProgrammeError("ITEM_NOT_FOUND")
    day = _today(db, user_id, now)
    entry = {"day": day.isoformat(), "rating": rating, "text": _clip(text, MAX_TEXT) or None, "item": item_key}
    programme["feedback"] = (list(programme.get("feedback") or []) + [entry])[-MAX_FEEDBACK:]
    programme["updated_at"] = (now or datetime.utcnow()).replace(microsecond=0).isoformat()
    _replace(db, user_id, programme)
    try:
        _event(db, user_id, LEDGER_FEEDBACK, f"programme:{programme_id}:{day.isoformat()}",
               {"programme_id": programme_id, "domain": programme["domain"], "item": item_key, "rating": rating, "day": day.isoformat()}, channel)
    except Exception:  # noqa: BLE001 - the card already holds it; the ledger copy must never break the answer
        logger.info("programme_feedback_ledger_failed")
    return {"programme": programme, "line": feedback_line(rating, lang or "fa")}


def record_skip(db: Session, user_id: int, programme_id: str, item_key: str, reason: str, *, channel: str = "schedule", now: Optional[datetime] = None,
                lang: Optional[str] = None) -> dict:
    """R-159 / R-160: the user did NOT do an item today, with a bounded reason. Kept on the card, in the ledger Sedi reads in chat and notifications, and in I7
    («not done» + reason, the same memory the tray answers use). A hard / painful reason also becomes the programme feedback, so tomorrow's load and the care line
    follow it. Once per item and day; a DONE item is never turned into «not done». Returns ``{"programme", "line"}``."""
    if reason not in SKIP_REASONS:
        raise ProgrammeError("REASON_INVALID")
    if channel not in td.CHANNELS:
        raise ProgrammeError("CHANNEL_INVALID")
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    if programme.get("status") != "active":
        raise ProgrammeError("PROGRAMME_NOT_ACTIVE")
    if item_key not in {i.get("key") for i in programme.get("items") or []}:
        raise ProgrammeError("ITEM_NOT_FOUND")
    day = _today(db, user_id, now)
    if any(r.get("item") == item_key for r in _done_rows(db, user_id, programme, day, day)):
        raise ProgrammeError("ITEM_ALREADY_DONE")
    skips = [s for s in programme.get("skips") or [] if not (s.get("day") == day.isoformat() and s.get("item") == item_key)]
    skips.append({"day": day.isoformat(), "item": item_key, "reason": reason})
    programme["skips"] = skips[-MAX_SKIPS:]
    programme["updated_at"] = (now or datetime.utcnow()).replace(microsecond=0).isoformat()
    _replace(db, user_id, programme)
    try:
        _event(db, user_id, LEDGER_SKIP, f"programme:{programme_id}:{item_key}:{day.isoformat()}",
               {"programme_id": programme_id, "domain": programme["domain"], "item": item_key, "reason": reason, "day": day.isoformat()}, channel)
    except Exception:  # noqa: BLE001 - the card already holds it
        logger.info("programme_skip_ledger_failed")
    try:  # I7: the same «not done» + reason memory the notification answers write
        from backend.app.services.i7 import user_done

        user_done.record_not_done(db, user_id, kind="plan", ref_id=zlib.crc32(f"{programme_id}:{item_key}".encode()) % 2_000_000_000, day=day, hhmm=None,
                                  domain="plan", reason=reason, replace_reason=True)
        db.commit()
    except Exception:  # noqa: BLE001
        logger.info("programme_skip_i7_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    if reason in ("pain", "too_hard"):
        try:
            programme = add_feedback(db, user_id, programme_id, "pain" if reason == "pain" else "hard", item_key=item_key, channel=channel, now=now, lang=lang)["programme"]
        except Exception:  # noqa: BLE001
            logger.info("programme_skip_feedback_failed")
    return {"programme": programme, "line": sedi_copy.t(f"programme.skip.{reason}", lang if lang in ("fa", "ar", "en") else "fa")}


def feedback_line(rating: str, lang: str) -> str:
    lang = lang if lang in ("fa", "ar", "en") else "fa"
    return sedi_copy.t(f"programme.feedback.{rating}", lang)


def record_done(db: Session, user_id: int, programme_id: str, item_key: str, *, minutes: Optional[int] = None,
                energy_before: Optional[int] = None, energy_after: Optional[int] = None, feedback: Optional[str] = None,
                channel: str = "schedule", now: Optional[datetime] = None) -> dict:
    """The user did one item of the programme: ONE ledger row through the same owners as a free report (so the general chart, the
    day's energy account and I7 see it) tagged with the programme, then the optional feedback on the card. Returns ``{"report"}``."""
    if feedback and feedback not in RATINGS:  # refuse BEFORE the ledger row is written, so a refused call leaves nothing behind
        raise ProgrammeError("RATING_INVALID")
    programme = find(db, user_id, programme_id)
    if programme is None:
        raise ProgrammeError("PROGRAMME_NOT_FOUND")
    if programme.get("status") != "active":
        raise ProgrammeError("PROGRAMME_NOT_ACTIVE")
    item = next((i for i in programme.get("items") or [] if i.get("key") == item_key), None)
    if item is None:
        raise ProgrammeError("ITEM_NOT_FOUND")
    day_now = _today(db, user_id, now)
    if any(r.get("item") == item_key for r in _done_rows(db, user_id, programme, day_now, day_now)):
        # R-162: the same item is ticked once a day, whoever ticks it first (the app, the chat or the notification) - never counted twice
        out = {"report": None, "already": True}
        if feedback:
            out.update(add_feedback(db, user_id, programme_id, feedback, item_key=item_key, channel=channel, now=now))
        return out
    extra = {"programme_id": programme_id, "item": item_key}
    try:
        if programme["domain"] == "exercise":
            report = td.log_activity(db, user_id, item["activity"], minutes or item.get("minutes"), channel=channel, energy_before=energy_before,
                                     energy_after=energy_after, now=now, extra=extra)
        else:
            kcal = meal_kcal(item)
            report = td.log_meal(db, user_id, item["foods"], kcal, slot=item["slot"] if item["slot"] != "drink" else None, channel=channel, now=now, extra=extra)
            if report is None:
                raise ProgrammeError("NOTHING_TO_RECORD")
    except ValueError as exc:
        raise ProgrammeError(str(exc)) from exc
    out = {"report": report}
    day_iso = _today(db, user_id, now).isoformat()
    try:  # R-160: a «not done» the user answered earlier today is superseded by the completion, so I7 and the weekly report agree with the card
        if any(x.get("day") == day_iso and x.get("item") == item_key for x in programme.get("skips") or []):  # only then (no double count of a plain completion)
            from backend.app.services.i7 import user_done

            user_done.record(db, user_id, kind="plan", ref_id=zlib.crc32(f"{programme_id}:{item_key}".encode()) % 2_000_000_000, day=date.fromisoformat(day_iso),
                             hhmm=None, domain="plan", done=True)
            db.commit()
    except Exception:  # noqa: BLE001 - the ledger row above is the truth; memory reconcile must never break the answer
        logger.info("programme_done_i7_reconcile_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    if feedback:
        out.update(add_feedback(db, user_id, programme_id, feedback, item_key=item_key, channel=channel, now=now))
    return out


# --------------------------------------------------------------------------------------------------------------------------- ticks from the chat and the notification
_EVENT_MARK = "programme:"
_TRAY_TO_SKIP = {"no_time": "no_time", "busy_now": "no_time", "wrong_timing": "no_time", "tired": "tired", "not_feeling_well": "tired", "rest_time": "tired",
                 "pain": "pain", "too_hard": "too_hard", "dont_like": "other", "not_in_mood": "other"}


def skip_reason_from(reason: Optional[str]) -> str:
    """The bounded reason of a tray / chat answer mapped onto the five reasons of a programme item («other» when unknown)."""
    return _TRAY_TO_SKIP.get(str(reason or "").strip().lower(), "other")


def _planned_items(programme: dict, day: date) -> list:
    return [it for it in programme.get("items") or [] if day.isoweekday() in (it.get("days") or [])]


def tick(db: Session, user_id: int, programme_id: str, item_key: Optional[str] = None, *, done: bool, reason: Optional[str] = None, channel: str = "chat",
         now: Optional[datetime] = None, lang: str = "fa") -> Optional[dict]:
    """R-162: ONE door for the ticks that do not come from the app - Sedi's chat and the notification tray. ``item_key`` = the step the reminder / sentence is about;
    a TIMED session step carries the whole session (its untimed sibling moves that day); no key = every step planned today. Idempotent (a step already done is
    not counted again, a step already answered is not asked again). Returns ``{"programme", "items", "done"}`` (the steps changed) or None."""
    try:
        programme = find(db, user_id, programme_id)
        if programme is None or programme.get("status") != "active":
            return None
        day = _today(db, user_id, now)
        planned = _planned_items(programme, day)
        if item_key:
            lead = next((it for it in programme.get("items") or [] if it.get("key") == item_key), None)
            if lead is None:
                return None
            steps = [lead]
            if programme.get("domain") == "exercise" and lead.get("time"):
                steps += [it for it in planned if it is not lead and not it.get("time")]
        else:
            steps = planned
        changed = []
        for it in steps:
            try:
                if done:
                    out = record_done(db, user_id, programme_id, it["key"], channel=channel, now=now)
                    if not out.get("already"):
                        changed.append(it)
                else:
                    record_skip(db, user_id, programme_id, it["key"], skip_reason_from(reason), channel=channel, now=now, lang=lang)
                    changed.append(it)
            except ProgrammeError:
                continue  # already done / not planned: nothing to record for this step
        return {"programme": find(db, user_id, programme_id) or programme, "items": changed, "done": done}
    except Exception:  # noqa: BLE001 - the answer itself was recorded by its owner; the programme copy is an extra
        logger.info("programme_tick_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


def tick_from_event_notes(db: Session, user_id: int, notes: Optional[str], *, done: bool, reason: Optional[str] = None, channel: str = "notification",
                          now: Optional[datetime] = None) -> Optional[dict]:
    """The reminder (a UserEvent whose notes carry ``programme:<id>:<item>``) was answered done / not done: the programme itself is ticked too."""
    text = str(notes or "")
    if not text.startswith(_EVENT_MARK):
        return None
    parts = text.split(":")
    if len(parts) < 3 or not parts[1]:
        return None
    return tick(db, user_id, parts[1], parts[2] or None, done=done, reason=reason, channel=channel, now=now)


def find_open_for_chat(db: Session, user_id: int, *, activity: Optional[str] = None, domain: str = "exercise", slot: Optional[str] = None,
                       now: Optional[datetime] = None) -> Optional[tuple]:
    """(programme, item) planned TODAY and still open that a sentence in the chat is about: an exercise step of the named activity, or a meal step of the named
    slot. None when nothing matches exactly (then the chat records a free report as before, or asks)."""
    try:
        day = _today(db, user_id, now)
        for p in sorted(_items(db, user_id), key=lambda x: str(x.get("created_at") or ""), reverse=True):
            if p.get("status") != "active" or p.get("domain") != domain:
                continue
            done = {r.get("item") for r in _done_rows(db, user_id, p, day, day)}
            for it in _planned_items(p, day):
                if it.get("key") in done:
                    continue
                if domain == "exercise" and activity and it.get("activity") == activity:
                    return p, it
                if domain == "nutrition" and slot and it.get("slot") == slot:
                    return p, it
        return None
    except Exception:  # noqa: BLE001
        return None


def open_today(db: Session, user_id: int, domain: str = "exercise", *, now: Optional[datetime] = None) -> list:
    """Active programmes of a domain that have steps planned today that are not done yet (newest first)."""
    out = []
    try:
        day = _today(db, user_id, now)
        for p in sorted(_items(db, user_id), key=lambda x: str(x.get("created_at") or ""), reverse=True):
            if p.get("status") != "active" or p.get("domain") != domain:
                continue
            done = {r.get("item") for r in _done_rows(db, user_id, p, day, day)}
            if any(it.get("key") not in done for it in _planned_items(p, day)):
                out.append(p)
    except Exception:  # noqa: BLE001
        return []
    return out


# --------------------------------------------------------------------------------------------------------------------------- views and progress
def meal_kcal(item: dict) -> int:
    """The energy of one meal step: its table foods + the approximate energy of a supplement taken with it (R-163, ``extra_kcal``)."""
    return int(fe.energy(item.get("foods") or [])) + int(item.get("extra_kcal") or 0)


def _item_kcal(programme: dict, item: dict, weight: Optional[float]) -> Optional[int]:
    if programme["domain"] == "nutrition":
        return meal_kcal(item)
    return bm.energy_kcal(item.get("activity"), item.get("minutes"), weight)


def _planned_between(programme: dict, first: date, last: date) -> int:
    """How many sessions the programme asked for in [first, last] (never before it was made)."""
    try:
        start = max(first, date.fromisoformat(str(programme.get("created_day"))))
    except ValueError:
        start = first
    count, d = 0, start
    while d <= last:
        count += sum(1 for it in programme.get("items") or [] if d.isoweekday() in (it.get("days") or []))
        d += timedelta(days=1)
    return count


def _done_rows(db: Session, user_id: int, programme: dict, first: date, last: date) -> list[dict]:
    event = td.LEDGER_ACTIVITY if programme["domain"] == "exercise" else td.LEDGER_MEAL
    return [r for r in td._rows(db, user_id, event, first, last) if r.get("programme_id") == programme["id"]]


def _adherence(db: Session, user_id: int, programme: dict, today: date, days: int) -> dict:
    first = today - timedelta(days=days - 1)
    planned = _planned_between(programme, first, today)
    done = len({(r["_day"], r.get("item")) for r in _done_rows(db, user_id, programme, first, today)})
    return {"planned": planned, "done": done, "percent": None if planned <= 0 else min(100, int(round(100.0 * done / planned)))}


def _item_name(programme: dict, item: dict, lang: str) -> str:
    """The words the card shows for one item: the activity name, or the foods of the meal (catalog names in the user's language)."""
    try:
        if programme["domain"] == "nutrition":
            names = [fe.name(f.get("food"), lang) for f in item.get("foods") or [] if isinstance(f, dict)]
            return ("، " if lang in ("fa", "ar") else ", ").join(n for n in names if n)
        if item.get("role") == "warm_up":
            return sedi_copy.t("programme.item.warm_up", lang if lang in ("fa", "ar", "en") else "fa")
        if item.get("move"):  # R-164: a move card carries the MOVE's name («پلانک»), not the generic «تمرین در خانه»
            name = sedi_copy.t(f"move.{item['move']}.name", lang if lang in ("fa", "ar", "en") else "fa")
            if name:
                return name
        return bm.name("activity", item.get("activity"), lang)
    except Exception:  # noqa: BLE001
        return ""


def _alternatives_view(item: dict, lang: str) -> list:
    """R-163: the substitutes of a meal for the card - name, portion and kcal (catalog names in the user's language)."""
    out = []
    for alt in item.get("alternatives") or []:
        try:
            if isinstance(alt, dict) and alt.get("food") in fe.FOODS:
                out.append({"name": fe.name(alt["food"], lang), "qty": float(alt.get("qty") or 1.0), "unit": fe.FOODS[alt["food"]]["unit"], "unit_label": sedi_copy.t(f"today.food.unit.{fe.FOODS[alt['food']]['unit']}", lang),
                        "kcal": fe.energy([alt])})
        except Exception:  # noqa: BLE001
            continue
    return out


def _item_logs(db: Session, user_id: int, programme: dict, today: date) -> dict:
    """Per item, the last LOG_DAYS days on which it was planned: ``[{"day", "state": done|skipped|missed|today, "reason"}]`` (oldest first)."""
    try:
        first = today - timedelta(days=LOG_DAYS - 1)
        try:
            created = date.fromisoformat(str(programme.get("created_day")))
        except ValueError:
            created = first
        done = {(r["_day"], r.get("item")) for r in _done_rows(db, user_id, programme, first, today)}
        skipped = {(s.get("day"), s.get("item")): s.get("reason") for s in programme.get("skips") or []}
        out: dict = {}
        for it in programme.get("items") or []:
            rows = []
            d = max(first, created)
            while d <= today:
                if d.isoweekday() in (it.get("days") or []):
                    key = (d.isoformat(), it.get("key"))
                    if (d, it.get("key")) in done or key in done:
                        state, reason = "done", None
                    elif key in skipped:
                        state, reason = "skipped", skipped[key]
                    else:
                        state, reason = ("today" if d == today else "missed"), None
                    rows.append({"day": d.isoformat(), "state": state, "reason": reason})
                d += timedelta(days=1)
            out[it.get("key")] = rows
        return out
    except Exception:  # noqa: BLE001
        return {}


def history(db: Session, user_id: int, programme: dict, *, today: Optional[date] = None, now: Optional[datetime] = None, lang: str = "fa", max_days: int = 366) -> list:
    """R-168: the WHOLE record of a programme for the exported file - every day since it was made (at most ``max_days``), each with its steps:
    ``[{"day", "entries": [{"item", "name", "state": done|skipped|missed|today, "reason", "minutes", "kcal"}]}]`` (oldest first). A step that was DONE
    on a day it was not planned is kept too: all done work is recorded. Reads the ledger once; [] on any problem."""
    try:
        day = today or _today(db, user_id, now)
        try:
            created = date.fromisoformat(str(programme.get("created_day")))
        except ValueError:
            created = day
        first = max(created, day - timedelta(days=max(1, int(max_days)) - 1))
        done: dict = {}
        for row in _done_rows(db, user_id, programme, first, day):
            done.setdefault((row["_day"].isoformat(), row.get("item")), row)
        skipped = {(s.get("day"), s.get("item")): s.get("reason") for s in programme.get("skips") or []}
        items = {it.get("key"): it for it in programme.get("items") or []}
        days: dict = {}

        def entry(d: date, key: str, state: str, reason: Optional[str] = None, row: Optional[dict] = None) -> None:
            it = items.get(key) or {}
            days.setdefault(d.isoformat(), {})[key] = {"item": key, "name": _item_name(programme, it, lang) if it else str(key), "state": state, "reason": reason,
                                                       "minutes": (row or {}).get("minutes"), "kcal": (row or {}).get("energy_kcal") or (row or {}).get("kcal")}

        d = first
        while d <= day:
            for it in programme.get("items") or []:
                if d.isoweekday() in (it.get("days") or []):
                    mark = (d.isoformat(), it.get("key"))
                    if mark in done:
                        entry(d, it["key"], "done", row=done[mark])
                    elif mark in skipped:
                        entry(d, it["key"], "skipped", skipped[mark])
                    else:
                        entry(d, it["key"], "today" if d == day else "missed")
            d += timedelta(days=1)
        for (iso, key), row in done.items():  # done on an unplanned day: still recorded
            if key in items and key not in days.get(iso, {}):
                entry(date.fromisoformat(iso), key, "done", row=row)
        order = {it.get("key"): n for n, it in enumerate(programme.get("items") or [])}
        return [{"day": iso, "entries": sorted(days[iso].values(), key=lambda e: order.get(e["item"], 99))} for iso in sorted(days)]
    except Exception:  # noqa: BLE001
        logger.info("programme_history_failed")
        return []


def _how(item: dict, lang: str) -> Optional[str]:
    """R-162: how to do the step - the library answer of its move (steps, common mistake, easier version, dose); None when the step has no library move."""
    slot = item.get("slot")
    if slot in SLOTS:  # R-162: a meal step - how to eat it, with Sedi's own portion and calories (the numbers sit on the step itself)
        return sedi_copy.t(f"programme.how.meal.{slot}", lang if lang in ("fa", "ar", "en") else "fa")
    if item.get("role") == "warm_up":
        return item.get("note") or sedi_copy.t("programme.move.warm_up", lang if lang in ("fa", "ar", "en") else "fa")
    move = item.get("move")
    if not move:
        return None
    try:
        from backend.app.services.i8 import move_library as ml

        return ml.brief(move, lang if lang in ("fa", "ar", "en") else "fa")  # R-164: the steps and the dose - fewer words on the card
    except Exception:  # noqa: BLE001
        return None


def view(db: Session, user_id: int, programme: dict, *, today: Optional[date] = None, weight: Optional[float] = None, now: Optional[datetime] = None,
         lang: str = "fa") -> dict:
    """The card: the programme with the session kcal + name of every item and its weekly / monthly progress percent."""
    day = today or _today(db, user_id, now)
    if weight is None:
        weight = td._profile(db, user_id, day).get("weight_kg")
    logs = _item_logs(db, user_id, programme, day)
    items = [{**it, "kcal": _item_kcal(programme, it, weight), "name": _item_name(programme, it, lang), "log": logs.get(it.get("key"), []),
              "how": _how(it, lang), **({"alternatives": _alternatives_view(it, lang)} if it.get("alternatives") else {})} for it in programme.get("items") or []]
    week, month = _adherence(db, user_id, programme, day, 7), _adherence(db, user_id, programme, day, 30)
    return {"id": programme["id"], "domain": programme["domain"], "kind": programme["kind"], "title": programme["title"], "label": programme.get("label"),
            "status": programme.get("status", "active"), "source": programme.get("source", "chat"), "note": programme.get("note"),
            "created_day": programme.get("created_day"), "group": programme.get("group"), "items": items, "week": week, "month": month,
            "last_feedback": (programme.get("feedback") or [None])[-1]}


def list_programmes(db: Session, user_id: int, domain: Optional[str] = None, *, include_archived: bool = False, now: Optional[datetime] = None,
                    lang: str = "fa") -> list[dict]:
    """All the user's programme cards (newest first); [] on any problem."""
    try:
        day = _today(db, user_id, now)
        weight = td._profile(db, user_id, day).get("weight_kg")
        rows = [p for p in _items(db, user_id) if (domain is None or p.get("domain") == domain) and (include_archived or p.get("status") != "archived")]
        rows.sort(key=lambda p: str(p.get("created_at") or ""), reverse=True)
        return [view(db, user_id, p, today=day, weight=weight, lang=lang) for p in rows]
    except Exception:  # noqa: BLE001
        logger.info("programmes_list_failed")
        return []


def progress(db: Session, user_id: int, programme_id: str, days: int = 30, *, now: Optional[datetime] = None) -> Optional[dict]:
    """The chart OF THIS PROGRAMME (R-148): the ledger rows tagged with the programme, the same bucket logic as the general chart,
    plus planned-vs-done and the weekly / monthly percent. None when the programme does not exist; never raises."""
    try:
        from backend.app.services.i8.progress import DAILY_UP_TO, MAX_DAYS, MIN_DAYS, _bucket_ends

        programme = find(db, user_id, programme_id)
        if programme is None:
            return None
        days = max(MIN_DAYS, min(MAX_DAYS, int(days)))
        today = _today(db, user_id, now)
        first = today - timedelta(days=days - 1)
        weight = td._profile(db, user_id, today).get("weight_kg")
        rows = _done_rows(db, user_id, programme, first, today)
        points, prev_end = [], first - timedelta(days=1)
        weights = td.weight_history(db, user_id, first - timedelta(days=3650), today) if programme["domain"] == "nutrition" else []
        for end in _bucket_ends(today, days):
            start, prev_end = prev_end + timedelta(days=1), end
            rs = [r for r in rows if start <= r["_day"] <= end]
            known = [w["kg"] for w in weights if w["day"] <= end.isoformat()]
            point = {"day": end.isoformat(), "sessions": len({(r["_day"], r.get("item")) for r in rs}),
                     "planned": _planned_between(programme, start, end)}
            if programme["domain"] == "exercise":
                point.update({"burn_kcal": sum(int(r.get("energy_kcal") or 0) for r in rs), "minutes": sum(int(r.get("minutes") or 0) for r in rs)})
            else:
                point.update({"intake_kcal": sum(int(r.get("kcal") or 0) for r in rs), "weight_known_kg": known[-1] if known else None})
            points.append(point)
        done = len({(r["_day"], r.get("item")) for r in rows})
        planned = _planned_between(programme, first, today)
        feedback = [f for f in programme.get("feedback") or [] if f.get("day") and f["day"] >= first.isoformat()]
        card = view(db, user_id, programme, today=today, weight=weight)
        return {"programme": {k: card[k] for k in ("id", "domain", "kind", "title", "label", "status")}, "days": days,
                "step": 1 if days <= DAILY_UP_TO else 7, "from": first.isoformat(), "to": today.isoformat(), "points": points,
                "summary": {"sessions_done": done, "sessions_planned": planned, "percent": None if planned <= 0 else min(100, int(round(100.0 * done / planned))),
                            "week": card["week"], "month": card["month"], "feedback_count": len(feedback),
                            "feedback": {r: sum(1 for f in feedback if f.get("rating") == r) for r in RATINGS}}}
    except Exception:  # noqa: BLE001
        logger.info("programme_progress_failed")
        return None


def summary_lines(db: Session, user_id: int, lang: Optional[str] = None) -> list[str]:
    """One catalog line per ACTIVE programme for chat / notifications / reports («برنامهٔ X: این هفته ۶۰٪ انجام شد»); [] when none."""
    code = lang if lang in ("fa", "ar", "en") else "fa"
    out = []
    for card in list_programmes(db, user_id):
        if card["status"] != "active":
            continue
        pct = card["week"]["percent"]
        out.append(sedi_copy.t("programme.summary.week" if pct is not None else "programme.summary.new", code, title=card["title"], percent=pct if pct is not None else 0))
        recent = sorted((r for it in card["items"] for r in it.get("log") or [] if r["state"] == "skipped"), key=lambda r: r["day"])
        if recent:  # R-160: what the user said about the last skipped session is known to chat and notifications
            out.append(sedi_copy.t("programme.summary.skipped", code, title=card["title"], reason=sedi_copy.t(f"programme.skip.reason.{recent[-1]['reason']}", code)))
    return out



def _when_text(items: list, code: str) -> str:
    days = sorted({int(d) for it in items for d in it.get("days") or []})
    head = sedi_copy.t("programme.content.days.all", code) if len(days) >= 7 else sedi_copy.t("programme.content.days.n", code, n=len(days))
    times = sorted({it.get("time") for it in items if it.get("time")})
    return head + (", " if code == "en" else "، ") + sedi_copy.t("programme.content.at", code, time=times[0]) if times else head


def _kcal_withheld(db: Session, user_id: int, code: str) -> bool:
    """Codex P1, PR 280: the energy owner's withholding policy (a sign of an eating disorder / a child / no safe profile) applies to REMEMBERED meal plans too - no calorie figure then.
    Fail-closed: when the state cannot be read, no figure is shown."""
    try:
        from backend.app.services.i8 import food_chat as fc

        return bool(fc._withheld(fc._state(db, user_id, code)))
    except Exception:  # noqa: BLE001
        return True


def _sessions(items: list, code: str) -> list[str]:
    """Codex P2, PR 280: sessions are kept together - the moves of one (days, time) group with their own minutes, never a union of different days / the earliest clock. Steps without a
    clock of their own (the moves after the timed warm-up) belong to the first timed step on the same days."""
    by_days: dict = {}
    for it in items:
        by_days.setdefault(tuple(sorted(int(d) for d in it.get("days") or [])), []).append(it)
    sep = ", " if code == "en" else "، "
    out = []
    for days, group in sorted(by_days.items()):
        times = sorted({it["time"] for it in group if it.get("time")})
        buckets = {t: [] for t in times} if times else {"": []}
        for it in group:
            buckets[it.get("time") or (times[0] if times else "")].append(it)
        for t, part in sorted(buckets.items(), key=lambda kv: kv[0] or "99:99"):
            names = []
            for it in part:
                if it.get("name") and it["name"] not in names:
                    names.append(it["name"])
            out.append(sedi_copy.t("programme.content.session", code, when=_when_text(part, code), minutes=sum(int(i.get("minutes") or 0) for i in part), moves=sep.join(names[:10])))
    return out


def content_lines(db: Session, user_id: int, lang: Optional[str] = None, cards: Optional[list] = None) -> list[str]:
    """R-166: ONE readable line per ACTIVE programme with its CONTENT (each session's days / time / minutes / moves, or the meals with foods and - unless withheld - kcal) - the chat,
    the care state and the notification openers all read the same sentence, so Sedi always knows what the user's programmes actually are. [] when none; never raises."""
    code = lang if lang in ("fa", "ar", "en") else "fa"
    out: list[str] = []
    try:
        withheld = None
        for card in cards if cards is not None else list_programmes(db, user_id, lang=code):
            items = card.get("items") or []
            if card.get("status") != "active" or not items:
                continue
            if card.get("domain") == "exercise":
                out.append(sedi_copy.t("programme.content.exercise", code, title=card["title"], sessions=("; " if code == "en" else "؛ ").join(_sessions(items, code))))
            else:
                if withheld is None:
                    withheld = _kcal_withheld(db, user_id, code)
                meals = []
                for it in sorted(items, key=lambda i: SLOTS.index(i["slot"]) if i.get("slot") in SLOTS else 9):
                    when = []
                    if len(it.get("days") or []) < 7:
                        when.append(sedi_copy.t("programme.content.days.n", code, n=len(it.get("days") or [])))
                    if it.get("time"):
                        when.append(sedi_copy.t("programme.content.at", code, time=it["time"]))
                    at = (" (" + (", " if code == "en" else "، ").join(when) + ")") if when else ""
                    key = "programme.content.meal.nokcal" if withheld else "programme.content.meal"
                    meals.append(sedi_copy.t(key, code, slot=sedi_copy.t(f"programme.slot.{it.get('slot')}", code), at=at, foods=it.get("name") or "", kcal=int(it.get("kcal") or 0)))
                out.append(sedi_copy.t("programme.content.nutrition", code, title=card["title"], meals=("; " if code == "en" else "؛ ").join(meals)))
    except Exception:  # noqa: BLE001
        logger.info("programme_content_lines_failed")
        return []
    return out
