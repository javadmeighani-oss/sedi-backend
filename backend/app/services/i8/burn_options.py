"""R-133 P2a (Javad 2026-12-04, am.4/am.6): REAL «how» options behind every «burn N kcal» number.

minutes = kcal / (MET x weight_kg / 60) - the same MET table the ledger uses (``body_model.ACTIVITIES``), fitted to the user: the activities the user
already does come first, a life-stage filter removes what does not suit (older adult: no jumping / contact / sprinting), every option needs a sensible
duration (5 - 90 minutes) and the list always carries a gentle choice. Deterministic, no model call, no table."""
from __future__ import annotations

import logging
import re
from typing import Optional

from backend.app import sedi_copy
from backend.app.services.i8 import body_model as bm

logger = logging.getLogger(__name__)

MIN_MINUTES, MAX_MINUTES, COUNT = 5, 90, 4
MIN_KCAL, MAX_KCAL = 20, 1500
# what does not suit an older adult (65+): impact, contact, sprinting
SENIOR_AVOID = frozenset({"running", "jogging", "jump_rope", "martial_arts", "tennis", "football", "basketball", "boxing"})
# the default pool, gentle first (walking-type, then a spread of kinds)
POOL = ("brisk_walking", "swimming", "cycling", "home_workout", "stairs", "dance", "jump_rope", "yoga", "weights", "jogging", "walking")
GENTLE = frozenset({"walking", "brisk_walking", "yoga", "stretching", "swimming", "cycling", "dance"})

_NUM_RX = re.compile(r"(\d{1,4})")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_BURN = r"(?:بسوزان\w*|بسوزون\w*|می\s*[‌ ]?سوزان\w*|\bburn\w*|أحرق\w*|احرق\w*|نحرق\w*)"
_HOW = re.compile(
    r"(?:(?:چطور|چگونه|با\s+چه|چه\s+چیزی|چی|با\s+چی|\bhow\b|\bwhat\b|\bwhich\b|كيف|بماذا|ماذا).{0,40}" + _BURN + r"|"
    r"(?:چه|چی|کدام)\s+ورزش\w*\s*(?:کنم|بکنم|انجام\s+بدهم|انجام\s+بدم|بهتر\s+است|پیشنهاد)|"
    r"\bwhat\s+(?:exercise|workout|activity|sport)s?\b.{0,25}\b(?:should|can|could|do|would)\s+(?:i|we)\b|"
    r"(?:أي|اي)\s+رياضة.{0,15}(?:أمارس|امارس))",
    re.I)
_Q_ONLY = re.compile(r"(?:\bwhat\s+is\b|چیست\b|چیه\b|ما\s+هو)", re.I)


def is_burn_question(text: Optional[str]) -> bool:
    """«how do I burn N kcal / which exercise should I do» in the user's own words (fa / ar / en)."""
    t = " ".join(str(text or "").translate(_DIGITS).split())
    return bool(t and _HOW.search(t) and not _Q_ONLY.search(t))


def kcal_in(text: Optional[str]) -> Optional[int]:
    """The kcal figure the user named («۲۰۰ کالری»), or None."""
    t = str(text or "").translate(_DIGITS)
    m = re.search(r"(\d{2,4})\s*(?:کیلوکالری|کالری|kcal|cal(?:ories?)?|سعر(?:ة|ات)?(?:\s+حرارية)?)", t, re.I)
    if not m:
        return None
    value = int(m.group(1))
    return value if MIN_KCAL <= value <= MAX_KCAL else None


def minutes_for(activity: str, kcal: float, weight_kg: float) -> Optional[int]:
    """Minutes (rounded to 5) that burn ``kcal`` in ``activity`` at ``weight_kg``; None when outside 5 - 90 minutes or unknown."""
    m = bm.met(activity)
    if not m or not weight_kg or kcal <= 0:
        return None
    raw = kcal * 60.0 / (m * float(weight_kg))
    minutes = int(round(raw / 5.0)) * 5
    minutes = max(MIN_MINUTES, minutes) if raw >= 2.5 else 0
    if minutes < MIN_MINUTES or minutes > MAX_MINUTES:
        return None
    return minutes


HARD_FEEDBACK = frozenset({"hard", "pain", "unsuitable"})
SCALE_DOWN, SCALE_UP = 0.75, 1.15


def feedback_scale(db, user_id: int, today) -> float:
    """R-146: what the user said about the last moves decides the load - the latest feedback «hard / pain / unsuitable» within a week = 0.75
    (shorter and gentler first), two «easy» in a row = 1.15 (a little more), otherwise 1.0. Reads the one ledger (daily moves and exercise
    programmes alike); 1.0 on any problem."""
    try:
        from datetime import timedelta

        from backend.app.services.i8 import programmes as pg
        from backend.app.services.i8 import today as td

        first = today - timedelta(days=13)
        marks = [((r["_day"], r.get("_seq", 0)), r["feedback"]) for r in td._rows(db, int(user_id), td.LEDGER_ACTIVITY, first, today) if r.get("feedback")]
        marks += [((r["_day"], r.get("_seq", 0)), r["rating"]) for r in td._rows(db, int(user_id), pg.LEDGER_FEEDBACK, first, today) if r.get("rating") and r.get("domain") == "exercise"]
        marks.sort(key=lambda m: m[0])  # (local day, ledger id): the real chronological order across both sources
        if not marks:
            return 1.0
        (last_day, _), last = marks[-1]
        if last in HARD_FEEDBACK and (today - last_day).days <= 7:
            return SCALE_DOWN
        if len(marks) >= 2 and last == "easy" and marks[-2][1] == "easy":
            return SCALE_UP
        return 1.0
    except Exception:  # noqa: BLE001
        return 1.0


def options(weight_kg: Optional[float], kcal: Optional[float], stage: Optional[str], *, preferred: Optional[list] = None, count: int = COUNT,
            scale: float = 1.0) -> list[dict]:
    """[{activity, minutes, kcal}] - the user's own activities first (at most two), then the gentle-first pool; [] when the inputs do not allow a real figure.
    ``scale`` (R-146, from :func:`feedback_scale`) shortens / lengthens the minutes; the kcal of an option is then the REAL energy of those minutes."""
    try:
        if not weight_kg or not kcal or not (MIN_KCAL <= float(kcal) <= MAX_KCAL) or stage == "child" or not (25 <= float(weight_kg) <= 300):
            return []
        avoid = SENIOR_AVOID if stage == "senior" else frozenset()
        order = [a for a in dict.fromkeys(list(preferred or [])[:2] + list(POOL)) if a in bm.ACTIVITIES and a not in avoid]
        if scale < 1.0:
            order.sort(key=lambda a: a not in GENTLE)  # «this was hard for me»: the gentle choices come first
        out: list[dict] = []
        for activity in order:
            minutes = minutes_for(activity, float(kcal), float(weight_kg))
            shown = int(round(float(kcal), -1)) if kcal >= 100 else int(kcal)
            if minutes is not None and scale != 1.0:
                minutes = min(MAX_MINUTES, max(MIN_MINUTES, int(round(minutes * scale / 5.0)) * 5))
                shown = bm.energy_kcal(activity, minutes, float(weight_kg)) or shown
            if minutes is not None:
                out.append({"activity": activity, "minutes": minutes, "kcal": shown})
            if len(out) >= count:
                break
        if out and not any(o["activity"] in GENTLE for o in out):  # always one gentle choice
            for activity in POOL:
                minutes = minutes_for(activity, float(kcal), float(weight_kg)) if activity in GENTLE and activity not in avoid else None
                if minutes is not None:
                    out[-1] = {"activity": activity, "minutes": minutes, "kcal": out[-1]["kcal"]}
                    break
        return out
    except Exception:  # noqa: BLE001
        logger.info("burn_options_failed")
        return []


def preferred_activities(db, user_id: int, today, days: int = 28) -> list[str]:
    """The activities the user reported most in the last ``days`` days (most frequent first); [] on any problem."""
    try:
        from collections import Counter
        from datetime import timedelta

        from backend.app.services.i8 import today as td

        rows = td._rows(db, int(user_id), td.LEDGER_ACTIVITY, today - timedelta(days=days - 1), today)
        return [a for a, _ in Counter(r.get("activity") for r in rows if r.get("activity")).most_common(3)]
    except Exception:  # noqa: BLE001
        return []


def items_text(opts: list[dict], lang: str) -> str:
    """«۲۰ دقیقه پیاده‌روی تند، ۸ دقیقه طناب‌زنی یا …» (catalog unit words; the activity names come from the body-model names)."""
    parts = [sedi_copy.t("today.burn.item", lang, minutes=o["minutes"], name=bm.name("activity", o["activity"], lang)) for o in opts]
    if len(parts) == 1:
        return parts[0]
    joiner = {"fa": " یا ", "ar": " أو ", "en": " or "}.get(lang, " or ")
    sep = ", " if lang == "en" else "، "
    return sep.join(parts[:-1]) + joiner + parts[-1]


def line(opts: list[dict], kcal: Optional[float], lang: str) -> str:
    """The catalog answer to «how do I burn N kcal»."""
    lang = lang if lang in ("fa", "ar", "en") else "fa"
    if not opts or not kcal:
        return sedi_copy.t("today.burn.none", lang)
    shown = opts[0].get("kcal") or (int(round(float(kcal), -1)) if kcal >= 100 else int(kcal))  # the real energy of the (possibly feedback-scaled) first option
    return sedi_copy.t("today.burn.options", lang, kcal=shown, items=items_text(opts, lang))
