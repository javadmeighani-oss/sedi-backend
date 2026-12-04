"""R-149 (Javad 2026-12-05): Sedi builds an exercise or nutrition PROGRAMME WITH the user, by questions in the chat - never in one breath.

Deterministic (no model, catalog texts in three languages), before the orchestrator, fail-open (anything unclear = None and the normal conversation runs).
One owner chain, no parallel path:
  chat (this module, hooked in ``today_chat.handle``)  ->  I6 draft ``preferences.programme_draft`` (the open interview; consent-gated machine state)
  -> ``programmes.create_programme`` (the ONE programme store with every guard: allergy-first, eating-disorder / goal guard, real foods and activities)
  -> I6 readable profile sentences (``lifestyle.training_profile`` / ``nutrition_profile``: chat reads them as ordinary memory)
  -> I7 ledger event ``lifestyle_programme_created``
  -> real reminders for every timed step (``programme_reminders``: one recurring UserEvent each, delivered by I10, shown on the schedule page)
  -> the Lifestyle icon shows the card (``GET /lifestyle/programmes``), where «done» / feedback / the chart of THIS programme live.
The question Sedi waits for is part of the draft AND must have been Sedi's own previous turn, so an unrelated message is never swallowed."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

DRAFT_DOMAIN, DRAFT_KEY = "preferences", "programme_draft"
TTL = timedelta(hours=24)
LEDGER_CREATED = "lifestyle_programme_created"

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬،", "01234567890123456789.,,")
_WORD_NUM = {"یک": 1, "یه": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "شیش": 6, "هفت": 7, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "seven": 7, "واحد": 1, "اثنين": 2, "ثلاث": 3, "ثلاثة": 3, "أربع": 4, "اربع": 4, "خمس": 5, "خمسة": 5, "ست": 6, "ستة": 6, "سبع": 7, "سبعة": 7}

# question key of every awaited slot (the catalog text Sedi asks); ``energy`` / ``allergies`` are the existing intake questions
QUESTION = {"kind": "programme.ix.kind", "own": "programme.ix.own", "athlete": "programme.ix.athlete", "goal": "programme.ix.goal", "days": "programme.ix.days",
            "minutes": "programme.ix.minutes", "time": "programme.ix.time", "limit": "programme.ix.limit", "n_goal": "programme.ix.n.goal",
            "meals": "programme.ix.n.meals", "avoid": "programme.ix.n.avoid", "times": "programme.ix.n.times", "allergies": "today.energy.ask.allergies"}
_OUR_KEYS = ("programme.ix.kind", "programme.ix.own", "programme.ix.athlete", "programme.ix.goal", "programme.ix.days", "programme.ix.minutes",
             "programme.ix.time", "programme.ix.limit", "programme.ix.n.goal", "programme.ix.n.meals", "programme.ix.n.avoid", "programme.ix.n.times",
             "programme.ix.propose.exercise", "programme.ix.propose.nutrition", "programme.ix.name.ask", "programme.ix.reask", "programme.ix.n.condition",
             "today.energy.ask.allergies")

EX_SLOTS = ("athlete", "goal", "days", "minutes", "time", "limit")
_DAY_PATTERN = {1: [6], 2: [6, 3], 3: [6, 1, 3], 4: [6, 1, 3, 4], 5: [6, 7, 1, 3, 4], 6: [6, 7, 1, 2, 3, 4], 7: [1, 2, 3, 4, 5, 6, 7]}
_DEFAULT_TIMES = ("08:00", "13:00", "20:00")
_SNACK_TIME = "17:00"

# ------------------------------------------------------------------------------------------------------------------------------------- recognising a start
_PROGRAMME_WORD = re.compile(r"(?:برنامه|پلن|رژیم|\bplans?\b|\bprogramme?s?\b|\bdiet\b|برنامج|نظام)", re.I)
_EXERCISE_WORD = re.compile(r"(?:ورزش|تمرین|فیزیوتراپی|باشگاه|حرکات|\bexercise|\btraining\b|\bworkouts?\b|\bgym\b|\bphysio|رياض|تمرين|تمارين|نادي)", re.I)
_NUTRITION_WORD = re.compile(r"(?:غذایی|تغذیه|رژیم|غذا\b|\bdiet\b|\bnutrition|\bmeal|غذائي|غذائ|تغذية|وجبات)", re.I)
_INTENT = re.compile(r"(?:می\s*[‌ ]?خوا(?:ه|ا)م|میخوام|بساز|بچین|آماده\s*کن|می\s*[‌ ]?خواهی|لازم\s*دارم|نیاز\s*دارم|\bwant\b|\bbuild\b|\bmake\b|\bprepare\b|\bcreate\b|\bset\s+up\b|\bneed\b|"
                     r"أريد|اريد|ابني|جهّز|جهز|اعمل|أحتاج|احتاج)", re.I)
_REMINDER = re.compile(r"(?:یادم|یادآور|\bremind\b|ذكرني|تذكير)", re.I)


def start_domain(text: str) -> Optional[str]:
    """«exercise» / «nutrition» when the message asks Sedi to BUILD a programme (a wish, never a question about an existing one), else None."""
    t = " ".join((text or "").split())
    if not t or "?" in t or "؟" in t or _REMINDER.search(t):
        return None
    if not (_PROGRAMME_WORD.search(t) and _INTENT.search(t)):
        return None
    ex, nu = bool(_EXERCISE_WORD.search(t)), bool(_NUTRITION_WORD.search(t))
    if ex and not nu:
        return "exercise"
    if nu and not ex:
        return "nutrition"
    if ex and nu:
        # the nutrition seed says «برنامهٔ غذایی», the exercise seed «تمرین / ورزش»: the first of the two words in the message decides
        e, n = _EXERCISE_WORD.search(t), _NUTRITION_WORD.search(t)
        return "exercise" if e.start() <= n.start() else "nutrition"
    return None


# ------------------------------------------------------------------------------------------------------------------------------------------ the draft
def _read(db: Any, user_id: int) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=DRAFT_DOMAIN):
            if row.key == DRAFT_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict) and data.get("domain") and data.get("at"):
                    if datetime.utcnow() - datetime.fromisoformat(str(data["at"])) <= TTL:
                        return data
    except Exception:  # noqa: BLE001
        logger.info("programme_draft_read_failed")
    return {}


def _write(db: Any, user_id: int, draft: dict) -> None:
    from backend.app.services.i6.memory_writes import write_fact

    draft = dict(draft)
    draft["at"] = datetime.utcnow().replace(microsecond=0).isoformat()
    write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, draft, commit=True)


def _clear(db: Any, user_id: int) -> None:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, {}, commit=True)
    except Exception:  # noqa: BLE001
        logger.info("programme_draft_clear_failed")


def _previous_reply(db: Any, user_id: int) -> Optional[str]:
    """Sedi's MOST RECENT turn (within a day), else None; nothing when memory.read is not granted."""
    try:
        from backend.app.services.i5.place_prompt import _recent_rows

        rows = _recent_rows(db, user_id, datetime.utcnow() - TTL)
        return getattr(rows[0], "sedi_response", None) if rows else None
    except Exception:  # noqa: BLE001
        return None


def _asked(reply: Optional[str]) -> bool:
    """Was Sedi's previous turn one of the interview's own questions / proposals (catalog text, any language)?"""
    from backend.app.services.i8 import energy_intake as ei

    body = ei._squash(reply)
    if not body:
        return False
    for key in _OUR_KEYS:
        for lang in ("fa", "ar", "en"):
            for variant in sedi_copy.variants(key, lang):
                head = ei._squash(variant)[:16]
                if head and head in body:
                    return True
    return ei.asked_item(reply) is not None


# ------------------------------------------------------------------------------------------------------------------------------------------ parsers
def _int_in(text: str, low: int, high: int) -> Optional[int]:
    t = " ".join(str(text or "").translate(_DIGITS).replace("‌", " ").lower().split())
    m = re.search(r"(?<![\d.,:])(\d{1,3})(?![\d.,:]\d)", t)
    if m and low <= int(m.group(1)) <= high:
        return int(m.group(1))
    for word, n in _WORD_NUM.items():
        if re.search(r"(?<![\w])" + re.escape(word) + r"(?![\w])", t) and low <= n <= high:
            return n
    return None


def parse_days(text: str) -> Optional[int]:
    t = " ".join(str(text or "").lower().split())
    if re.search(r"(?:هر\s*روز|همه\s*روز|\bevery\s*day\b|\bdaily\b|كل\s*يوم|يوميًا|يوميا)", t):
        return 7
    return _int_in(text, 1, 7)


def parse_minutes(text: str) -> Optional[int]:
    from backend.app.services.i8 import today as td

    value = td.parse_minutes(text)
    if value is None:
        value = _int_in(text, 10, 180)
    return value if value is not None and 10 <= value <= 180 else None


_PM = re.compile(r"(?:عصر|شب|بعد\s*از\s*ظهر|بعدازظهر|ظهر|\bpm\b|evening|night|afternoon|مساء|ليلا|ليلًا|عصرا)", re.I)
_AM = re.compile(r"(?:صبح|\bam\b|morning|صباح)", re.I)
_PERIOD_DEFAULT = ((re.compile(r"(?:صبح|morning|صباح)", re.I), "07:00"), (re.compile(r"(?:ظهر|noon|ظهرا|ظهرًا)", re.I), "12:30"),
                   (re.compile(r"(?:عصر|evening|مساء|afternoon|بعد\s*از\s*ظهر)", re.I), "18:00"), (re.compile(r"(?:شب|night|ليل)", re.I), "20:00"))
_CLOCK = re.compile(r"(?<![\d.])(\d{1,2})\s*[:.]\s*(\d{2})(?!\d)|(?<![\d.:])(\d{1,2})(?!\d)(?![.:]\d)\s*(?:ساعت\s*)?(صبح|ظهر|عصر|شب|بعد\s*از\s*ظهر|am|pm|morning|evening|night|afternoon|صباح|مساء)?", re.I)


def parse_times(text: str, limit: int = 4, *, bare: bool = False) -> list:
    """Clock times («7:30», «۷ صبح», «6 pm», «ساعت ۶ عصر», «8 am») in order of appearance as ``HH:MM`` (at most ``limit``)."""
    t = " ".join(str(text or "").translate(_DIGITS).replace("‌", " ").lower().split())
    out = []
    for m in _CLOCK.finditer(t):
        if m.group(1) is not None:
            hour, minute = int(m.group(1)), int(m.group(2))
            tail = t[m.end(): m.end() + 14].lstrip()
            pm = bool(_PM.match(tail)) and not _AM.match(tail)
        else:
            if not bare and m.group(4) is None and not re.search(r"ساعت\s*$", t[: m.start()]) and not re.search(r"\bat\s*$", t[: m.start()]):
                continue  # a bare number is not a clock time unless a time word / «ساعت» / «at» goes with it
            hour, minute = int(m.group(3)), 0
            tail = m.group(4) or ""
            pm = bool(_PM.search(tail)) and not _AM.search(tail)
        if pm and hour < 12:
            hour += 12
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            out.append(f"{hour:02d}:{minute:02d}")
        if len(out) >= limit:
            break
    return out


def parse_time(text: str) -> Optional[str]:
    found = parse_times(text, 1, bare=True)
    if found:
        return found[0]
    t = " ".join(str(text or "").lower().split())
    for rx, hhmm in _PERIOD_DEFAULT:
        if rx.search(t):
            return hhmm
    return None


_NONE = re.compile(r"^\W*(?:ندارم|نه|خیر|نیست|هیچ(?:ی)?|no|none|nothing|nope|لا\s*يوجد|لا|ما\s*في)\b", re.I)
_PAIN = re.compile(r"(?:درد|آسیب|زانو|کمر|گردن|شانه|مچ|دیسک|جراحی|\bpain|injur|\bknee|\bback\b|\bneck\b|\bshoulder|surgery|ألم|اصابة|إصابة|ركبة|ظهر|رقبة)", re.I)


def parse_kind(text: str) -> Optional[tuple]:
    """(kind, activity|None): own / physio / gym / home / sport (+ the sport) / walking."""
    from backend.app.services.i8 import body_model as bm

    t = " ".join(str(text or "").lower().replace("\u0654", "").split())  # the hamza mark of «برنامهٔ» must not hide the word
    if not t:
        return None
    if re.search(r"(?:خودم.{0,12}دارم|برنامه.{0,10}دارم|\bown\s+(?:programme|program|plan)|have\s+(?:my\s+own|one)|لدي\s+برنامج|برنامجي\s+الخاص)", t):
        return ("own", None)
    if re.search(r"(?:فیزیو|\bphysio|علاج\s*طبيعي|تأهيل|تاهيل)", t):
        return ("physio", None)
    if re.search(r"(?:باشگاه|بدن\s*سازی|بدنسازی|\bgym\b|\bfitness\s+club|نادي|حديد)", t):
        return ("gym", None)
    activity = bm.find_activity(t)
    if activity and activity not in ("walking", "brisk_walking", "home_workout"):
        return ("sport", activity)
    if re.search(r"(?:خانه|خونه|منزل|\bhome\b|البيت|المنزل)", t) or activity == "home_workout":
        return ("home", None)
    if re.search(r"(?:پیاده|\bwalk|المشي|مشي)", t) or activity in ("walking", "brisk_walking"):
        return ("walking", None)
    return None


def parse_athlete(text: str) -> Optional[str]:
    from backend.app.services.i8 import energy_intake as ei

    t = " ".join(str(text or "").lower().split())
    if re.search(r"(?:تازه|شروع|مبتدی|مبتدئ|\bbeginner|just\s+start|\bnew\s+to|أبدأ|ابدأ|نیستم|لست)", t):
        return "beginner"
    if re.search(r"(?:گاهی|گاه\s*گاهی|\bsometimes|\boccasional|أحيانا|أحيانًا|احيانا)", t):
        return "regular"
    if re.search(r"(?:حرفه|\bprofessional|\bathlete|\bcompetit|محترف|رياضي|ورزشکار)", t):
        return "athlete"
    yn = ei.parse_yes_no(t)
    return None if yn is None else ("athlete" if yn else "beginner")


def parse_goal_exercise(text: str) -> Optional[str]:
    t = " ".join(str(text or "").lower().split())
    for goal, rx in (("rehab", r"(?:بازتوان|درمان|آسیب|\brehab|\brecover|\binjur|تأهيل|إصابة)"),
                     ("weight_loss", r"(?:لاغر|کاهش\s*وزن|چربی|\blose\b|\bweight\s*loss|\bslim|إنقاص|انقاص|تخسيس)"),
                     ("muscle", r"(?:عضله|عضلات|حجم|قدرت|بدن\s*سازی|\bmuscle|\bstrength|\bbulk|عضل)"),
                     ("endurance", r"(?:استقامت|دوندگی|\bendurance|\bstamina|تحمل|تحمّل)"),
                     ("fitness", r"(?:تناسب|سلامت|\bfit|\bhealth|لياقة|صحة)")):
        if re.search(rx, t):
            return goal
    return None


def parse_limit(text: str) -> Optional[dict]:
    t = " ".join(str(text or "").split())
    if not t:
        return None
    if _NONE.match(t.lower()) and not _PAIN.search(t):
        return {"limit": False}
    if len(t) >= 2:
        return {"limit": True, "text": t[:120]}
    return None


_DAY_NAMES = ((7, r"(?:یک\s*[‌ ]?شنبه|\bsunday\b|الأحد|الاحد)"), (1, r"(?:دو\s*[‌ ]?شنبه|\bmonday\b|الاثنين|الإثنين)"),
              (2, r"(?:سه\s*[‌ ]?شنبه|\btuesday\b|الثلاثاء)"), (3, r"(?:چهار\s*[‌ ]?شنبه|\bwednesday\b|الأربعاء|الاربعاء)"),
              (4, r"(?:پنج\s*[‌ ]?شنبه|\bthursday\b|الخميس)"), (5, r"(?:جمعه|\bfriday\b|الجمعة)"), (6, r"(?:شنبه|\bsaturday\b|السبت)"))


def parse_weekdays(text: str) -> list:
    """The ISO weekdays a sentence names («شنبه و دوشنبه», "Monday and Wednesday", «السبت والاثنين»); every day for «هر روز»."""
    t = " ".join(str(text or "").lower().split())
    if re.search(r"(?:هر\s*روز|\bevery\s*day\b|\bdaily\b|كل\s*يوم)", t):
        return [1, 2, 3, 4, 5, 6, 7]
    found = []
    for day, rx in _DAY_NAMES:  # longer names first, each removed once matched («یکشنبه» must not also read as «شنبه»)
        t, n = re.subn(rx, " ", t)
        if n:
            found.append(day)
    return sorted(set(found))


def parse_own(text: str) -> list:
    """The exercises a user wrote down: [{activity, days, minutes}] (one per line / «؛» / «،»); fragments without an activity or a length are skipped."""
    from backend.app.services.i8 import body_model as bm
    from backend.app.services.i8 import today as td

    items = []
    # the chat keeps one line («شنا شنبه ۴۵ دقیقه یوگا سه‌شنبه ۳۰ دقیقه»): a length unit also ends an exercise; a chunk without an exercise belongs to the previous one
    raw = re.sub(r"(دقیقه|دقيقة|دقائق|minutes|minute|mins|min|ساعة)(?=\s+\S)", r"\1\n", str(text or ""), flags=re.I)
    parts: list = []
    for chunk in re.split(r"[\n؛;]+|،(?=\s*\S+\s+\S)", raw):
        if parts and chunk.strip() and not bm.find_activity(chunk):
            parts[-1] += " " + chunk
        else:
            parts.append(chunk)
    for part in parts:
        activity = bm.find_activity(part)
        minutes = td.parse_minutes(part)
        if not activity or not minutes or not (10 <= minutes <= 180):
            continue
        days = parse_weekdays(part) or list(_DAY_PATTERN[3])
        items.append({"activity": activity, "days": days, "minutes": int(minutes)})
    return items[:8]


def parse_meals(text: str) -> Optional[int]:
    return _int_in(text, 2, 6)


def parse_n_goal(text: str) -> Optional[str]:
    from backend.app.services.i8 import energy_intake as ei

    t = " ".join(str(text or "").lower().split())
    if re.search(r"(?:بیمار|مریض|دیابت|فشار\s*خون|کلسترول|کلیه|کبد|\bcondition|\bdisease|\bdiabet|\billness|مرض|سكري|ضغط)", t):
        return "condition"
    return ei.parse_goal(t)


_NAME_BAD = re.compile(r"[\?؟]")
_YES = re.compile(r"^\W*(?:بله|آره|اره|باشه|موافقم|درسته|اوکی|\bok(?:ay)?\b|\byes\b|\byeah\b|\bsure\b|نعم|أجل|موافق)", re.I)
_NO = re.compile(r"^\W*(?:نه\b|خیر|\bno\b|\bnope\b|لا\b)", re.I)


# ------------------------------------------------------------------------------------------------------------------------------------------ builders
def _gentle(activity: str) -> str:
    from backend.app.services.i8 import burn_options as bo

    return activity if activity in bo.GENTLE or activity == "stretching" else "brisk_walking"


def build_exercise(a: dict) -> tuple:
    """(kind, items, gentle) from the interview answers. One main step on the chosen days at the chosen time; a limit / a rehab aim / a beginner
    keeps the load gentle and the session short."""
    kind = a.get("kind") or "other"
    if kind == "own" and a.get("items"):
        return "other", [{**i, "time": a.get("time")} for i in a["items"]], False
    days = list(_DAY_PATTERN.get(int(a.get("days") or 3), _DAY_PATTERN[3]))
    minutes = int(a.get("minutes") or 30)
    gentle = bool(a.get("limit")) or a.get("goal") == "rehab"
    if a.get("athlete") == "beginner":
        minutes = min(minutes, 45)
    activity = {"physio": "stretching", "gym": "weights", "home": "home_workout", "walking": "brisk_walking"}.get(kind) or a.get("activity") or "brisk_walking"
    if a.get("athlete") == "athlete" and kind == "walking" and not gentle:
        activity = "jogging"
    if gentle:
        activity = _gentle(activity if kind != "gym" else "cycling")
    return kind if kind in ("physio", "gym", "home", "sport", "walking") else "other", [{"activity": activity, "days": days, "minutes": minutes, "time": a.get("time")}], gentle


def build_nutrition(db: Any, user_id: int, a: dict, lang: str, energy: dict) -> tuple:
    """(kind, items) - one step per meal, sized to the user's own daily energy range (never a number below the range), real foods from the table, never an
    allergen or an avoided food; the time of each meal is the one the user said."""
    from backend.app.services.i8 import food_chat as fc
    from backend.app.services.i8 import food_energy as fe

    _known, allergens = fc._allergens(db, user_id)
    goal = a.get("goal") or energy.get("goal_effective") or "maintain"
    effective = energy.get("goal_effective") or goal
    kind = {"lose": "weight_loss", "gain": "weight_gain"}.get(effective, "maintenance")
    target = (float(energy["low"]) + float(energy["high"])) / 2.0
    n = int(a.get("meals") or 3)
    slots = {2: ["lunch", "dinner"], 3: ["breakfast", "lunch", "dinner"], 4: ["breakfast", "lunch", "snack", "dinner"],
             5: ["breakfast", "snack", "lunch", "snack", "dinner"], 6: ["breakfast", "snack", "lunch", "snack", "dinner", "snack"]}.get(n, ["breakfast", "lunch", "dinner"])
    share = {"breakfast": 0.25, "lunch": 0.35, "dinner": 0.30, "snack": 0.10}
    total = sum(share[s] for s in slots)
    times = list(a.get("times") or _DEFAULT_TIMES)
    clock = {"breakfast": times[0] if len(times) > 0 else _DEFAULT_TIMES[0], "lunch": times[1] if len(times) > 1 else _DEFAULT_TIMES[1],
             "dinner": times[2] if len(times) > 2 else _DEFAULT_TIMES[2], "snack": _SNACK_TIME}
    avoid = set(a.get("avoid") or [])
    items, used = [], set()
    for slot in slots:
        kcal = round(target * share[slot] / total, -1)
        pick = None
        for width in (8, 40):  # the avoided foods may empty the short list: look wider before giving up
            rows = fe.options(kcal, allergens=allergens, goal=effective, count=width, slot=slot) or []
            pick = next((r for r in rows if r.get("food") not in avoid and r.get("food") not in used), None) or next((r for r in rows if r.get("food") not in avoid), None)
            if pick is not None:
                break
        if pick is None:
            return kind, []  # a day with a missing meal is never offered (the caller falls back to the normal conversation)
        used.add(pick["food"])
        items.append({"slot": slot, "days": [1, 2, 3, 4, 5, 6, 7], "time": clock[slot], "foods": [{"food": pick["food"], "qty": pick.get("qty", 1.0)}]})
    return kind, items


# --------------------------------------------------------------------------------------------------------------------------------------- texts
def _q(key: str, lang: str) -> str:
    return sedi_copy.t(key, lang)


def _day_text(days: list, lang: str) -> str:
    ordered = sorted({int(d) for d in days})
    if len(ordered) == 7:
        return sedi_copy.t("programme.day.every", lang)
    # the week starts on Saturday in fa / ar (the way the user counts it), on Monday in en
    order = [6, 7, 1, 2, 3, 4, 5] if lang in ("fa", "ar") else [1, 2, 3, 4, 5, 6, 7]
    names = [sedi_copy.t(f"programme.day.{d}", lang) for d in order if d in ordered]
    return ("، " if lang in ("fa", "ar") else ", ").join(names)


def _digits(text: str, lang: str) -> str:
    if lang not in ("fa", "ar"):
        return text
    try:
        return text.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹" if lang == "fa" else "٠١٢٣٤٥٦٧٨٩"))
    except Exception:  # noqa: BLE001
        return text


def _proposal_lines(domain: str, items: list, lang: str) -> str:
    from backend.app.services.i8 import body_model as bm
    from backend.app.services.i8 import food_energy as fe

    lines = []
    for it in items:
        if domain == "exercise":
            lines.append(sedi_copy.t("programme.ix.line.exercise", lang, activity=bm.name("activity", it["activity"], lang), days=_day_text(it["days"], lang),
                                     minutes=_digits(str(it["minutes"]), lang), time=_digits(it.get("time") or "", lang)))
        else:
            foods = ("، " if lang in ("fa", "ar") else ", ").join(
                sedi_copy.t("today.food.item", lang, qty=_digits(f"{float(f.get('qty') or 1.0):g}", lang), unit=sedi_copy.t(f"today.food.unit.{fe.FOODS[f['food']]['unit']}", lang), name=fe.name(f["food"], lang))
                for f in it["foods"] if fe.name(f["food"], lang))  # the portion the user approves is shown (Codex P2)
            lines.append(sedi_copy.t("programme.ix.line.nutrition", lang, slot=sedi_copy.t(f"programme.slot.{it['slot']}", lang), time=_digits(it.get("time") or "", lang),
                                     foods=foods, kcal=_digits(str(fe.energy(it["foods"])), lang)))
    return "\n".join(lines)


def _profile_sentence(domain: str, draft: dict, lang: str) -> str:
    """The readable I6 memory sentence of what the interview learned (the user's language); the chat reads it as ordinary memory."""
    a = draft.get("a") or {}
    if domain == "exercise":
        return sedi_copy.t("programme.ix.profile.exercise", lang, athlete=sedi_copy.t(f"programme.ix.athlete.{a.get('athlete') or 'beginner'}", lang),
                           goal=sedi_copy.t(f"programme.ix.goal.{a.get('goal') or 'fitness'}", lang), days=_digits(str(a.get("days") or ""), lang),
                           minutes=_digits(str(a.get("minutes") or ""), lang), limit=(a.get("limit_text") or sedi_copy.t("programme.ix.limit.none", lang)))
    return sedi_copy.t("programme.ix.profile.nutrition", lang, goal=sedi_copy.t(f"programme.ix.n.goal.{a.get('goal') or 'maintain'}", lang),
                       meals=_digits(str(a.get("meals") or ""), lang), avoid=(a.get("avoid_text") or sedi_copy.t("programme.ix.limit.none", lang)))


# -------------------------------------------------------------------------------------------------------------------------------------------- flow
def _next_slot(draft: dict) -> Optional[str]:
    a = draft.get("a") or {}
    if draft["domain"] == "exercise":
        if "kind" not in a:
            return "kind"
        if a["kind"] == "own" and "items" not in a:
            return "own"
        for slot in (("time",) if a["kind"] == "own" else EX_SLOTS):
            if slot not in a:
                return slot
        return None
    for slot in ("goal", "allergies", "energy", "meals", "avoid", "times"):
        if slot not in a:
            return slot
    return None


def _qkey(draft: dict, slot: str) -> str:
    """The catalog key of the question for ``slot`` («goal» is asked differently for a nutrition and an exercise programme)."""
    return QUESTION["n_goal"] if slot == "goal" and draft.get("domain") == "nutrition" else QUESTION[slot]


def _ask(db: Any, user_id: int, draft: dict, lang: str, *, prefix: str = "") -> Optional[str]:
    """The next question (or the proposal when everything is known); stores what Sedi now waits for."""
    slot = _next_slot(draft)
    if slot is None:
        return _propose(db, user_id, draft, lang, prefix=prefix)
    if slot == "energy":
        from backend.app.services.i8 import energy_intake as ei
        from backend.app.services.i8 import today as td

        energy = (td.today_state(db, int(user_id), lang) or {}).get("energy")
        if isinstance(energy, dict) and energy.get("state") == "ok" and energy.get("low") and energy.get("high"):
            draft.setdefault("a", {})["energy"] = True
            return _ask(db, user_id, draft, lang, prefix=prefix)
        if isinstance(energy, dict) and energy.get("state") == "withheld":
            _clear(db, user_id)
            return (prefix + (td.today_state(db, int(user_id), lang).get("energy_line") or "")).strip() or None
        draft["await"] = "energy"
        _write(db, user_id, draft)
        return ei._answer(db, user_id, lang, prefix=prefix)
    if slot == "allergies":
        from backend.app.services.i8 import food_chat as fc

        if fc._allergens(db, user_id)[0]:  # R-115: a known answer is never asked again - the intake owner already holds it
            draft.setdefault("a", {})["allergies"] = True
            return _ask(db, user_id, draft, lang, prefix=prefix)
    draft["await"] = slot
    _write(db, user_id, draft)
    return prefix + _q(_qkey(draft, slot), lang)


def _suggested_name(domain: str, lang: str) -> str:
    return sedi_copy.t(f"programme.name.{domain}", lang)


def _propose(db: Any, user_id: int, draft: dict, lang: str, *, prefix: str = "") -> Optional[str]:
    from backend.app.services.i8 import today as td

    domain, a = draft["domain"], draft.get("a") or {}
    note = ""
    if domain == "exercise":
        kind, items, gentle = build_exercise(a)
        if not items:
            _clear(db, user_id)
            return None
        note = sedi_copy.t("programme.ix.note.limit", lang) if gentle else ""
    else:
        energy = (td.today_state(db, int(user_id), lang) or {}).get("energy") or {}
        if not (isinstance(energy, dict) and energy.get("low") and energy.get("high")):
            return None
        kind, items = build_nutrition(db, user_id, a, lang, energy)
        if not items:
            _clear(db, user_id)
            return None
    draft["proposal"] = {"kind": kind, "items": items, "name": _suggested_name(domain, lang), "note": note.strip()}
    draft["await"] = "name"
    _write(db, user_id, draft)
    return prefix + sedi_copy.t(f"programme.ix.propose.{domain}", lang, lines=_proposal_lines(domain, items, lang), note=note, name=draft["proposal"]["name"])


def _create(db: Any, user_id: int, draft: dict, name: str, lang: str) -> Optional[str]:
    from backend.app.services.i8 import programme_reminders as pr
    from backend.app.services.i8 import programmes as pg

    domain, proposal = draft["domain"], draft["proposal"]
    try:
        programme = pg.create_programme(db, user_id, domain=domain, kind=proposal["kind"], title=name, items=proposal["items"], source="chat",
                                        note=proposal.get("note") or None)
    except pg.ProgrammeError as exc:
        if exc.args and exc.args[0] in ("GOAL_NOT_ALLOWED", "EATING_DISORDER_SIGNAL") and proposal["kind"] in ("weight_loss", "weight_gain"):
            draft["a"]["goal"] = "maintain"  # the guard of the energy owner: the same budget that refuses the goal proposes keeping the weight
            draft["a"].pop("energy", None)
            draft.pop("proposal", None)
            return _ask(db, user_id, draft, lang, prefix=_q("programme.ix.guard", lang) + "\n\n")
        if exc.args and exc.args[0] == "ALLERGY_FIRST":
            draft["a"].pop("allergies", None)
            return _ask(db, user_id, draft, lang)
        logger.info("programme_interview_create_refused:%s", exc.args[:1])
        return _q("programme.ix.failed", lang)
    reminders = pr.sync(db, user_id, programme, lang)
    for key in ("training_profile" if domain == "exercise" else "nutrition_profile",):
        try:
            from backend.app.services.i6.memory_writes import write_fact

            write_fact(db, int(user_id), "lifestyle", key, _profile_sentence(domain, draft, lang), commit=True)
        except Exception:  # noqa: BLE001 - the programme exists; the readable sentence is a memory extra
            logger.info("programme_profile_fact_failed")
    try:
        pg._event(db, int(user_id), LEDGER_CREATED, f"programme:{programme['id']}",
                  {"programme_id": programme["id"], "domain": domain, "kind": proposal["kind"], "title": name, "items": len(proposal["items"]),
                   "reminders": reminders, "day": programme.get("created_day")}, "chat")
    except Exception:  # noqa: BLE001
        logger.info("programme_created_event_failed")
    _clear(db, user_id)
    return sedi_copy.t("programme.ix.saved", lang, name=name, reminders=sedi_copy.t("programme.ix.saved.reminders", lang) if reminders else "")


def _clean_name(text: str) -> Optional[str]:
    t = " ".join(str(text or "").split()).strip("«»\"' ")
    if not t or _NAME_BAD.search(t) or len(t) > 60:
        return None
    return t


def _answer(db: Any, user_id: int, draft: dict, text: str, lang: str) -> Optional[str]:
    """Bind the user's reply to the slot Sedi waits for; the next question, the proposal or the saved programme. None = not an answer (normal chat)."""
    from backend.app.services.i8 import energy_intake as ei

    slot, a = draft.get("await"), draft.setdefault("a", {})
    if slot == "name":
        if _NO.match(text):
            return _q("programme.ix.name.ask", lang)
        name = draft["proposal"]["name"] if _YES.match(text) else _clean_name(text)
        return _create(db, user_id, draft, name, lang) if name else None
    if slot == "energy":
        reply = ei.handle(db, int(user_id), text, lang)
        if not reply:
            return None
        from backend.app.services.i8 import today as td

        energy = (td.today_state(db, int(user_id), lang) or {}).get("energy")
        if isinstance(energy, dict) and energy.get("state") == "ok" and energy.get("low") and energy.get("high"):
            a["energy"] = True
            return _ask(db, user_id, draft, lang, prefix=reply.split("\n\n")[0] + "\n\n")
        draft["await"] = "energy"
        _write(db, user_id, draft)
        return reply
    if slot != "energy" and ("?" in text or "؟" in text):
        return None  # a question of the user's own is not the answer: the normal conversation answers it, the interview waits
    value: Any = None
    if slot == "kind":
        got = parse_kind(text)
        if got:
            a["kind"], value = got[0], got[0]
            if got[1]:
                a["activity"] = got[1]
    elif slot == "own":
        items = parse_own(text)
        if items:
            a["items"], value = items, True
        else:
            a["kind"], value = "other", True  # not readable: the structured questions take over
            return _ask(db, user_id, draft, lang, prefix=_q("programme.ix.own.fail", lang) + "\n\n")
    elif slot == "athlete":
        value = parse_athlete(text)
        if value:
            a["athlete"] = value
    elif slot == "goal" and draft["domain"] == "exercise":
        value = parse_goal_exercise(text)
        if value:
            a["goal"] = value
    elif slot == "days":
        value = parse_days(text)
        if value:
            a["days"] = value
    elif slot == "minutes":
        value = parse_minutes(text)
        if value:
            a["minutes"] = value
    elif slot == "time":
        value = parse_time(text)
        if value:
            a["time"] = value
    elif slot == "limit":
        got = parse_limit(text)
        if got is not None:
            a["limit"], value = got["limit"], True
            if got.get("text"):
                a["limit_text"] = got["text"]
    elif slot == "goal":  # nutrition
        value = parse_n_goal(text)
        if value == "condition":
            _clear(db, user_id)
            return _q("programme.ix.n.condition", lang)
        if value:
            a["goal"] = value
            ei._record(db, int(user_id), "goal", value, lang)  # the SAME energy profile the calorie questions use
    elif slot == "allergies":
        value = ei.parse_allergies(text)
        if value:
            ei._record(db, int(user_id), "allergies", value, lang)
            a["allergies"] = True
    elif slot == "meals":
        value = parse_meals(text)
        if value:
            a["meals"] = value
    elif slot == "avoid":
        got = parse_limit(text)
        if got is not None:
            from backend.app.services.i8 import food_energy as fe

            a["avoid"] = [r["food"] for r in fe.find(text)] if got["limit"] else []
            a["avoid_text"] = got.get("text") or ""
            value = True
    elif slot == "times":
        found = parse_times(text, 3, bare=True)
        a["times"] = found if found else list(_DEFAULT_TIMES)
        value = True
    if value:
        draft["tries"] = {}
        return _ask(db, user_id, draft, lang)
    tries = dict(draft.get("tries") or {})
    tries[slot] = int(tries.get(slot, 0)) + 1
    draft["tries"] = tries
    if tries[slot] == 1:
        _write(db, user_id, draft)
        return sedi_copy.t("programme.ix.reask", lang, question=_q(_qkey(draft, slot), lang))
    _clear(db, user_id)  # asked twice and still no answer: Sedi does not interrogate - the normal conversation goes on
    return None


def handle(db: Any, user_id: Optional[int], text: str, lang: str) -> Optional[str]:
    """Sedi's next interview turn, or None (not an interview turn / unclear / error / no memory consent): the normal answer then runs."""
    try:
        if db is None or not user_id or not text or not text.strip():
            return None
        text = " ".join(text.split())
        lang = lang if lang in ("fa", "ar", "en") else "fa"
        draft = _read(db, user_id)
        domain = start_domain(text)
        if domain:  # a fresh request always starts a fresh interview (a half-done one is replaced, never mixed)
            draft = {"domain": domain, "a": {}, "tries": {}}
            first = "kind" if domain == "exercise" else "goal"
            draft["await"] = first
            _write(db, user_id, draft)  # raises without memory consent: then there is no store for the programme either -> normal chat
            return _q(QUESTION["kind"] if domain == "exercise" else QUESTION["n_goal"], lang)
        if not draft or not draft.get("await"):
            return None
        if not _asked(_previous_reply(db, user_id)):
            return None  # Sedi's previous turn was not our question: the message belongs to another conversation
        return _answer(db, user_id, draft, text, lang)
    except Exception:  # noqa: BLE001 - never break the chat
        logger.info("programme_interview_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
