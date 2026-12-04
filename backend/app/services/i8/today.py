"""R-126 P2 (Javad 2026-11-29, D-579..D-583): the «امروز» ENGINE of «مسیر سلامت» - ONE read model that chat, the Lifestyle icon and notifications
all read (and the reports all three write), so the three stay one continuous system (R-126 am.4).

  * REPORT-FIRST (am.3): whatever the user did counts (walking IS exercise, am.1) - a free report («یک ساعت فوتبال بازی کردم») or a one-touch
    report is understood with the body model (activity, minutes) and recorded ONCE in the existing I10 interaction ledger (``interaction_events``,
    source = the channel it came from: chat / notification / schedule[=the Lifestyle page]) - no new table, the same ledger R-031 uses.
  * ENERGY before / after a session (1-5) is recorded the same way.
  * TODAY = a target, never a list of moves (am.3): the minutes of moderate movement left for this rolling week (WHO 2020 per life stage), the
    approximate ACTIVITY energy when the weight is known (never a guess; food is never turned into calories - the energy boundary), the muscle
    groups nothing has moved this week with activities that move them, the strength / balance sessions still due, and the care notes of the
    user's stage and sex.
  * THE PATH (am.1 «a whole, a path, monitored»): four stages - 1 base habit, 2 steady, 3 strength, 4 lasting lifestyle - and where the user is
    on it, derived from the last four rolling weeks of reports; the destination sentence is the user's own (I6 ``goals.health_path``).

Deterministic, fail-open (an error never breaks the caller), no model call. Ages/sex/weight from UserProfileCore; local day from the I8 timezone."""
from __future__ import annotations

import json
import logging
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app import models, sedi_copy
from backend.app.services.i8 import body_model as bm

logger = logging.getLogger(__name__)

LEDGER_ACTIVITY = "lifestyle_activity"
LEDGER_ENERGY = "lifestyle_energy"
CHANNELS = frozenset({"chat", "notification", "schedule"})  # «schedule» = the Lifestyle page (the R-031 ledger source of the app's own pages)
STRENGTH = frozenset({"weights", "home_workout", "pilates", "martial_arts", "boxing"})
BALANCE = frozenset({"yoga", "pilates", "dance", "martial_arts"})
WEEK_DAYS = 7
MAX_MINUTES = 600
MODERATE_MET = 4.0  # the reference intensity for «today's target energy» (moderate band)
DESTINATION_DOMAIN, DESTINATION_KEY = "goals", "health_path"
STAGES = (1, 2, 3, 4)

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_WORD_NUM = {"یک": 1, "یه": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "one": 1, "an": 1, "a": 1, "two": 2, "three": 3,
             "واحد": 1, "واحدة": 1, "ساعتين": 2}


def _lang(language: Optional[str]) -> str:
    raw = (language or "fa").lower()[:2]
    return raw if raw in ("fa", "ar", "en") else "fa"


# ---- understanding a report ----------------------------------------------------------------------------------------------------------------------
def parse_minutes(text: Optional[str]) -> Optional[int]:
    """Minutes stated in a report (fa / ar / en: «۴۵ دقیقه», «یک ساعت و نیم», «نیم ساعت», "an hour", "90 min", «ساعة ونصف»…), else None."""
    t = " ".join(str(text or "").translate(_DIGITS).replace("‌", " ").lower().split())
    if not t:
        return None
    half_hour = re.search(r"نیم\s*ساعت|half\s+an?\s+hour|نصف\s*ساعة", t)
    quarter = re.search(r"ربع\s*ساعت|quarter\s+of\s+an\s+hour|ربع\s*ساعة", t)
    t = re.sub(r"half\s+an?\s+hour|quarter\s+of\s+an\s+hour", " ", t)  # «half an hour» must not read as «an hour»
    mins = re.search(r"(?<![\d.,])(\d{1,3})(?![\d.,]\d)\s*(?:دقیقه|دقیقه‌|min(?:ute)?s?\b|دقيقة|دقائق)", t)
    hours = re.search(r"(?<![\d.,])(\d{1,2}(?:[.,]\d)?|یک|یه|دو|سه|چهار|one|an|a|two|three)\s*(?:ساعت|hours?\b|hrs?\b|ساعة)", t)
    total = 0.0
    if hours:
        raw = hours.group(1).replace(",", ".")
        total += 60 * (float(raw) if raw[0].isdigit() else _WORD_NUM.get(raw, 0))
        if re.search(r"(?:ساعت|hours?|ساعة)\s*(?:و\s*نیم|and\s+a\s+half|ونصف|و\s*نصف)", t):
            total += 30
    elif re.search(r"ساعتين", t):
        total += 120
    elif re.search(r"(?<!نیم\s)(?<!نصف\s)(?<!ربع\s)(?:^|\s)(?:ساعت|ساعة)(?:\s|$)", t) and not (half_hour or quarter):
        total += 60  # «ساعة» alone = one hour
        if re.search(r"(?:ساعت|ساعة)\s*(?:و\s*نیم|ونصف|و\s*نصف)", t):
            total += 30
    if mins:
        total += int(mins.group(1))
    if not hours and half_hour:
        total += 30
    if not hours and quarter:
        total += 15
    minutes = int(round(total))
    return minutes if 1 <= minutes <= MAX_MINUTES else None


def parse_report(text: Optional[str]) -> Optional[dict]:
    """{activity, minutes} of a free report, or None when it names no activity."""
    activity = bm.find_activity(text or "")
    if not activity:
        return None
    return {"activity": activity, "minutes": parse_minutes(text)}


# ---- the user's body facts --------------------------------------------------------------------------------------------------------------------
def _profile(db: Session, user_id: int, today: date) -> dict:
    row = None
    try:
        row = db.query(models.UserProfileCore).filter(models.UserProfileCore.user_id == int(user_id)).first()
    except Exception:  # noqa: BLE001
        row = None
    age = bm.age_from_birth_year(getattr(row, "birth_year", None), today.year)
    sex = str(getattr(row, "sex", "") or "").strip().lower() or None
    weight = getattr(row, "weight_kg", None)
    height = getattr(row, "height_cm", None)
    return {"age": age, "stage": bm.life_stage(age), "sex": sex if sex in ("male", "female") else None,
            "weight_kg": float(weight) if weight else None, "height_cm": float(height) if height else None}


# ---- recording (the one ledger) ---------------------------------------------------------------------------------------------------------------
def _local_today(db: Session, user_id: int, now: Optional[datetime]) -> date:
    from backend.app.services.i8.local_day import local_today_for_user

    return local_today_for_user(db, int(user_id), now_utc=now)[1]


FEEDBACKS = frozenset({"easy", "ok", "hard", "unsuitable", "pain"})  # R-146: how a move felt - kept with the report so Sedi can raise / lower the load


def log_activity(db: Session, user_id: int, activity: str, minutes: Optional[int] = None, *, channel: str = "schedule",
                 energy_before: Optional[int] = None, energy_after: Optional[int] = None, now: Optional[datetime] = None,
                 feedback: Optional[str] = None, extra: Optional[dict] = None) -> dict:
    """Record ONE activity report (and the energy around it, and how it felt) in the ledger; returns what was understood. Raises ValueError on bad input.
    ``extra`` carries the programme tag (``programme_id`` / ``item``) so the per-programme chart reads the same row (R-148)."""
    if activity not in bm.ACTIVITIES:
        raise ValueError("ACTIVITY_UNKNOWN")
    if feedback is not None and feedback not in FEEDBACKS:
        raise ValueError("FEEDBACK_INVALID")
    if channel not in CHANNELS:
        raise ValueError("CHANNEL_INVALID")
    if minutes is not None and not (isinstance(minutes, int) and 1 <= minutes <= MAX_MINUTES):
        raise ValueError("MINUTES_INVALID")
    for level in (energy_before, energy_after):
        if level is not None and not (isinstance(level, int) and 1 <= level <= 5):
            raise ValueError("ENERGY_INVALID")
    day = _local_today(db, user_id, now)
    prof = _profile(db, user_id, day)
    met = bm.met(activity)
    report = {
        "activity": activity, "minutes": minutes, "day": day.isoformat(), "met": met, "intensity": bm.intensity_level(met),
        "energy_kcal": bm.energy_kcal(activity, minutes, prof["weight_kg"]), "muscles": list(bm.muscles(activity)),
        "energy_before": energy_before, "energy_after": energy_after,
    }
    if feedback is not None:
        report["feedback"] = feedback
    if extra:
        report.update({k: v for k, v in extra.items() if k in ("programme_id", "item")})
    from backend.app.services.gate4.interaction_event_service import create_interaction_event

    create_interaction_event(db, user_id=int(user_id), event_type=LEDGER_ACTIVITY, source=channel, source_type="lifestyle",
                             source_id=f"activity:{day.isoformat()}", metadata=report)
    db.commit()
    return report


def log_energy(db: Session, user_id: int, level: int, *, moment: str = "now", channel: str = "schedule", now: Optional[datetime] = None) -> dict:
    """Record the user's energy (1-5) «before» / «after» a session or «now»."""
    if not (isinstance(level, int) and 1 <= level <= 5):
        raise ValueError("ENERGY_INVALID")
    if moment not in ("before", "after", "now") or channel not in CHANNELS:
        raise ValueError("MOMENT_OR_CHANNEL_INVALID")
    day = _local_today(db, user_id, now)
    meta = {"level": level, "moment": moment, "day": day.isoformat()}
    from backend.app.services.gate4.interaction_event_service import create_interaction_event

    create_interaction_event(db, user_id=int(user_id), event_type=LEDGER_ENERGY, source=channel, source_type="lifestyle",
                             source_id=f"energy:{day.isoformat()}:{moment}", metadata=meta)
    db.commit()
    return meta


LEDGER_WEIGHT = "lifestyle_weight"
LEDGER_MEAL = "lifestyle_meal"
SLOTS = frozenset({"breakfast", "lunch", "dinner", "snack"})
WEIGHT_LIMITS = (25.0, 300.0)


def log_weight(db: Session, user_id: int, kg: float, *, channel: str = "chat", now: Optional[datetime] = None) -> Optional[dict]:
    """R-133 am.6: every weight the user tells (or edits) is KEPT for life in the ledger (the chart of change reads it). A repeat of the day's last value is not
    written twice; an implausible value is ignored (None). Never raises into the caller's flow beyond ValueError for a bad channel."""
    if channel not in CHANNELS:
        raise ValueError("CHANNEL_INVALID")
    try:
        value = round(float(kg), 1)
    except (TypeError, ValueError):
        return None
    if not (WEIGHT_LIMITS[0] <= value <= WEIGHT_LIMITS[1]):
        return None
    day = _local_today(db, user_id, now)
    last = _rows(db, user_id, LEDGER_WEIGHT, day, day)
    if last and float(last[-1].get("kg") or 0) == value:
        return None
    meta = {"kg": value, "day": day.isoformat()}
    from backend.app.services.gate4.interaction_event_service import create_interaction_event

    create_interaction_event(db, user_id=int(user_id), event_type=LEDGER_WEIGHT, source=channel, source_type="lifestyle",
                             source_id=f"weight:{day.isoformat()}", metadata=meta)
    db.commit()
    return meta


def log_meal(db: Session, user_id: int, items: list, kcal: int, *, slot: Optional[str] = None, channel: str = "chat", now: Optional[datetime] = None,
             extra: Optional[dict] = None) -> Optional[dict]:
    """R-133 P2b: one reported meal [{food, qty}] with its approximate kcal, kept for life in the ledger (the intake side of the energy account and the chart)."""
    if channel not in CHANNELS:
        raise ValueError("CHANNEL_INVALID")
    if not items or not isinstance(kcal, int) or not (1 <= kcal <= 6000):
        return None
    day = _local_today(db, user_id, now)
    meta = {"items": [{"food": str(i["food"]), "qty": float(i.get("qty") or 1.0)} for i in items][:12], "kcal": int(kcal), "day": day.isoformat(),
            "slot": slot if slot in SLOTS else None}
    if extra:
        meta.update({k: v for k, v in extra.items() if k in ("programme_id", "item")})
    from backend.app.services.gate4.interaction_event_service import create_interaction_event

    create_interaction_event(db, user_id=int(user_id), event_type=LEDGER_MEAL, source=channel, source_type="lifestyle",
                             source_id=f"meal:{day.isoformat()}", metadata=meta)
    db.commit()
    return meta


def weight_history(db: Session, user_id: int, first_day: date, last_day: date) -> list[dict]:
    """[{day, kg}] oldest first (the LAST value of a day wins)."""
    by_day: dict[date, float] = {}
    for r in _rows(db, user_id, LEDGER_WEIGHT, first_day, last_day):
        try:
            by_day[r["_day"]] = float(r["kg"])
        except (KeyError, TypeError, ValueError):
            continue
    return [{"day": d.isoformat(), "kg": kg} for d, kg in sorted(by_day.items())]


def _rows(db: Session, user_id: int, event_type: str, first_day: date, last_day: date) -> list[dict]:
    """The ledger reports whose LOCAL day lies in [first_day, last_day] (the day is stored with the report)."""
    since = datetime.combine(first_day - timedelta(days=2), datetime.min.time())
    out = []
    try:
        q = (db.query(models.InteractionEvent)
             .filter(models.InteractionEvent.user_id == int(user_id), models.InteractionEvent.event_type == event_type,
                     models.InteractionEvent.created_at >= since)
             .order_by(models.InteractionEvent.id.asc()))
        for row in q.all():
            try:
                meta = json.loads(row.metadata_json or "{}")
                d = date.fromisoformat(str(meta.get("day")))
            except (ValueError, TypeError):
                continue
            if first_day <= d <= last_day:
                meta["_day"] = d
                meta["_seq"] = int(row.id)  # ledger order inside a day (one table, so comparable across event types)
                out.append(meta)
    except Exception:  # noqa: BLE001
        logger.info("lifestyle_rows_read_failed")
    return out


# ---- the week, the path, today -------------------------------------------------------------------------------------------------------------------
def _equivalent_minutes(report: dict) -> float:
    """Moderate-equivalent minutes (WHO: 1 vigorous minute = 2 moderate); light movement counts half - everything counts (am.1)."""
    minutes = report.get("minutes") or 0
    level = bm.intensity_level(bm.met(report.get("activity")))
    return minutes * (2.0 if level == "vigorous" else (1.0 if level == "moderate" else 0.5))


def _week_target_minutes(stage: Optional[str]) -> int:
    t = bm.TARGETS.get(stage or "adult", bm.TARGETS["adult"])
    return int(t["daily_min"] * WEEK_DAYS) if "daily_min" in t else int(t["moderate_week"][0])


def _week_summary(reports: list[dict], stage: Optional[str]) -> dict:
    eq = sum(_equivalent_minutes(r) for r in reports)
    target = _week_target_minutes(stage)
    strength_days = len({r["_day"] for r in reports if r.get("activity") in STRENGTH})
    balance_days = len({r["_day"] for r in reports if r.get("activity") in BALANCE})
    return {"equivalent_minutes": int(round(eq)), "target_minutes": target, "percent": min(100, int(round(100 * eq / target))) if target else 0,
            "strength_days": strength_days, "balance_days": balance_days, "activities": [r.get("activity") for r in reports]}


def path_stage(weeks: list[dict], stage: Optional[str]) -> int:
    """Where the user is on the path, from the last four rolling weeks (oldest first): 1 base habit -> 2 steady (a week >= 50 %) -> 3 strength
    (two weeks in a row at 100 %) -> 4 lasting lifestyle (the last two weeks at 100 % AND the strength days of the stage met)."""
    need_strength = bm.TARGETS.get(stage or "adult", bm.TARGETS["adult"])["strength_days"]
    full = [w["percent"] >= 100 for w in weeks]
    if len(weeks) >= 2 and full[-1] and full[-2] and all(w["strength_days"] >= need_strength for w in weeks[-2:]):
        return 4
    if any(full[i] and full[i + 1] for i in range(len(full) - 1)):
        return 3
    if any(w["percent"] >= 50 for w in weeks):
        return 2
    return 1


def destination(db: Session, user_id: int) -> Optional[str]:
    """The user's own destination sentence (I6 goals.health_path, consent-gated read), or None."""
    try:
        from backend.app.services.i6.memory_writes import get_readonly_fact_or_none

        fact = get_readonly_fact_or_none(db, int(user_id), DESTINATION_DOMAIN, DESTINATION_KEY)
        value = json.loads(fact.value_json) if fact is not None and fact.value_json else None
        return str(value).strip() or None if value else None
    except Exception:  # noqa: BLE001
        return None


def set_destination(db: Session, user_id: int, text: str) -> str:
    """Store the destination the user confirmed (consent-gated I6 write; raises the I6 errors)."""
    clean = " ".join(str(text or "").split())[:240]
    if len(clean) < 3:
        raise ValueError("DESTINATION_EMPTY")
    from backend.app.services.i6.memory_writes import write_fact

    write_fact(db, int(user_id), DESTINATION_DOMAIN, DESTINATION_KEY, clean, source="lifestyle", provenance_class="USER_STATED")
    return clean


def _focus(reports: list[dict], stage: Optional[str]) -> tuple[list[str], list[str]]:
    """Two muscle groups nothing moved this week (stage-aware order) and up to two activities that move them (the user's own first)."""
    order = (("core", "quads", "glutes", "upper_back") if stage == "senior" else ()) + bm.MUSCLES
    left = [m for m in dict.fromkeys(order) if m in bm.uncovered([r.get("activity") for r in reports])][:2]
    if not left:
        return [], []
    done_before = [r.get("activity") for r in reversed(reports)]
    candidates = list(dict.fromkeys([*done_before, *bm.ACTIVITIES.keys()]))
    picks = [a for a in candidates if a in bm.ACTIVITIES and set(left) & set(bm.muscles(a))][:2]
    return left, picks


def today_state(db: Session, user_id: int, language: Optional[str] = "fa", *, now: Optional[datetime] = None) -> dict:
    """THE «امروز» read model (one for chat, the Lifestyle icon and notifications). Never raises; on error a minimal state."""
    lang = _lang(language)
    try:
        today = _local_today(db, user_id, now)
        prof = _profile(db, user_id, today)
        stage = prof["stage"]
        all_reports = _rows(db, user_id, LEDGER_ACTIVITY, today - timedelta(days=4 * WEEK_DAYS - 1), today)
        weeks = []
        for k in range(3, -1, -1):  # oldest -> newest rolling week
            end = today - timedelta(days=k * WEEK_DAYS)
            weeks.append(_week_summary([r for r in all_reports if end - timedelta(days=WEEK_DAYS - 1) <= r["_day"] <= end], stage))
        week = weeks[-1]
        week_reports = [r for r in all_reports if r["_day"] > today - timedelta(days=WEEK_DAYS)]
        today_reports = [r for r in week_reports if r["_day"] == today]
        targets = bm.TARGETS.get(stage or "adult", bm.TARGETS["adult"])
        daily = math.ceil(week["target_minutes"] / WEEK_DAYS)
        today_eq = int(round(sum(_equivalent_minutes(r) for r in today_reports)))
        ahead = week["equivalent_minutes"] >= week["target_minutes"]
        left_today = 0 if ahead else max(0, daily - today_eq)
        weight = prof["weight_kg"]
        target_kcal = int(round(MODERATE_MET * weight * left_today / 60.0, -1)) if (weight and left_today) else None
        done_kcal = sum(int(r.get("energy_kcal") or 0) for r in today_reports) or None
        focus_muscles, focus_activities = _focus(week_reports, stage)
        energies = _rows(db, user_id, LEDGER_ENERGY, today, today)
        stage_index = path_stage(weeks, stage)
        state = {
            "day": today.isoformat(), "life_stage": stage, "sex": prof["sex"], "weight_known": bool(weight),
            "destination": destination(db, user_id), "path_stage": stage_index, "path_stage_name": sedi_copy.t(f"today.stage.{stage_index}", lang),
            "week": {k: week[k] for k in ("equivalent_minutes", "target_minutes", "percent", "strength_days", "balance_days")},
            "weeks_percent": [w["percent"] for w in weeks],
            "today": {"target_minutes": left_today, "done_minutes": today_eq, "target_activity_kcal": target_kcal, "done_activity_kcal": done_kcal,
                      "ahead": ahead, "reports": len(today_reports)},
            "strength_left": max(0, targets["strength_days"] - week["strength_days"]),
            "balance_left": max(0, targets.get("balance_days", 0) - week["balance_days"]),
            "focus_muscles": [{"key": m, "name": bm.name("muscle", m, lang)} for m in focus_muscles],
            "focus_activities": [{"key": a, "name": bm.name("activity", a, lang)} for a in focus_activities],
            "energy_today": [{"moment": e.get("moment"), "level": e.get("level")} for e in energies]
            + [{"moment": m, "level": r.get(f"energy_{m}")} for r in today_reports for m in ("before", "after") if r.get(f"energy_{m}")],
            "care_notes": [sedi_copy.t(f"body.note.{n}", lang) for n in bm.care_notes(stage, prof["sex"])],
            "stage_focus": sedi_copy.t(f"body.focus.{bm.STAGE_FOCUS[stage]}", lang) if stage else None,
        }
        state["coach"] = coach_line(state, lang)
        from backend.app.services.i8 import energy_budget as eb  # R-133 P1: the daily calorie range, behind its safety guard

        state["energy"] = eb.budget(db, user_id, prof, today)
        from backend.app.services.i8 import burn_options as bo  # R-133 P2a: the energy ACCOUNT (intake range + burn target + the real «how» options)
        from backend.app.services.i8 import energy_account as ea

        meals = _rows(db, user_id, LEDGER_MEAL, today, today)  # R-133 P2b: what the user reported eating today (the intake side of the account)
        state["today"]["eaten_kcal"] = sum(int(m.get("kcal") or 0) for m in meals) or None
        acc = ea.account(state, eb.get_profile(db, user_id))  # ONCE: ``account`` splits the P1 budget, a second pass would split it again
        state["energy"] = acc["energy"]
        state["account"] = {"share": acc["share"], "burn": acc["burn"], "intake": acc["intake"]}
        state["energy_line"] = ea.line(acc, lang)
        left = acc["burn"]["left_kcal"]
        state["account"]["burn_options"] = [
            {"activity": o["activity"], "name": bm.name("activity", o["activity"], lang), "minutes": o["minutes"]}
            for o in bo.options(weight, left, stage, preferred=bo.preferred_activities(db, user_id, today), scale=bo.feedback_scale(db, user_id, today))] if left else []
        return state
    except Exception:  # noqa: BLE001
        logger.exception("[R-126] today state not built")
        return {"day": None, "coach": "", "path_stage": 1}


def coach_line(state: dict, language: Optional[str] = "fa") -> str:
    """ONE deterministic coach sentence for today (catalog text): the target (with activity energy when known) or «ahead», then today's focus,
    then what is still due this week (strength / balance)."""
    lang = _lang(language)
    t = state.get("today") or {}
    parts: list[str] = []
    if t.get("ahead"):
        parts.append(sedi_copy.t("today.coach.ahead", lang))
    elif t.get("target_minutes"):
        if t.get("target_activity_kcal"):
            parts.append(sedi_copy.t("today.coach.target_energy", lang, minutes=t["target_minutes"], kcal=t["target_activity_kcal"]))
        else:
            parts.append(sedi_copy.t("today.coach.target", lang, minutes=t["target_minutes"]))
    else:
        parts.append(sedi_copy.t("today.coach.done_today", lang))
    muscles = [m["name"] for m in state.get("focus_muscles") or []]
    acts = [a["name"] for a in state.get("focus_activities") or []]
    sep = ", " if lang == "en" else "، "
    if muscles and acts:
        parts.append(sedi_copy.t("today.coach.focus", lang, muscles=sep.join(muscles), activities=sep.join(acts)))
    if state.get("strength_left"):
        parts.append(sedi_copy.t("today.coach.strength_due", lang, left=state["strength_left"]))
    if state.get("balance_left"):
        parts.append(sedi_copy.t("today.coach.balance_due", lang, left=state["balance_left"]))
    return " ".join(p for p in parts if p)
