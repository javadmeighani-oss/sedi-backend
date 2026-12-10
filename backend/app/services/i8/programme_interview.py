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
import copy
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8.interview_engine import Slot
from backend.app.services.i8 import interview_engine as eng
from backend.app.services.i8 import answer_meaning as am

logger = logging.getLogger(__name__)

DRAFT_DOMAIN, DRAFT_KEY = "preferences", "programme_draft"
TTL = timedelta(hours=24)
IDLE = timedelta(hours=3)  # R-168: a half-done interview that was left for hours is stale - the next message is a new conversation, never an answer to an old question
BUBBLE_BREAK = "\n\n⁣\n\n"  # the app shows the text after this line (an invisible separator alone on its line) as the NEXT bubble of the same reply
LEDGER_CREATED = "lifestyle_programme_created"

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬،", "01234567890123456789.,,")
_WORD_NUM = {"یک": 1, "یه": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "شیش": 6, "هفت": 7, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "seven": 7, "واحد": 1, "اثنين": 2, "ثلاث": 3, "ثلاثة": 3, "أربع": 4, "اربع": 4, "خمس": 5, "خمسة": 5, "ست": 6, "ستة": 6, "سبع": 7, "سبعة": 7}

# question key of every awaited slot (the catalog text Sedi asks); ``energy`` / ``allergies`` are the existing intake questions
QUESTION = {"kind": "programme.ix.kind", "own": "programme.ix.own", "athlete": "programme.ix.athlete", "goal": "programme.ix.goal", "days": "programme.ix.days",
            "minutes": "programme.ix.minutes", "time": "programme.ix.time", "limit": "programme.ix.limit", "n_goal": "programme.ix.n.goal",
            "meals": "programme.ix.n.meals", "avoid": "programme.ix.n.avoid", "times": "programme.ix.n.times", "allergies": "today.energy.ask.allergies",
            "clearance": "programme.ix.clearance", "job": "programme.ix.job", "protein": "programme.ix.protein",
            "ability": "programme.ix.ability", "motivation": "programme.ix.motivation"}
_OUR_KEYS = ("programme.ix.scope", "programme.ix.kind", "programme.ix.own", "programme.ix.athlete", "programme.ix.goal", "programme.ix.days", "programme.ix.minutes", "programme.ix.clearance",
             "programme.ix.time", "programme.ix.limit", "programme.ix.job", "programme.ix.offer.breakfast", "programme.ix.offer.train", "programme.ix.protein",
             "programme.ix.ability", "programme.ix.motivation", "programme.ix.n.goal", "programme.ix.n.meals", "programme.ix.n.avoid", "programme.ix.n.times",
             "programme.ix.propose.exercise", "programme.ix.propose.nutrition", "programme.ix.name.ask", "programme.ix.reask", "programme.ix.n.condition",
             "today.energy.ask.allergies", "programme.ix.core", "programme.ix.foodlimits")

EX_SLOTS = ("athlete", "goal", "days", "minutes", "time", "limit")
# R-150: the slot tables of the internal interview engine - the next question is the first slot, in this order, that is unknown and still worth asking.
_NOT_OWN = lambda a: a.get("kind") != "own"  # noqa: E731
EXERCISE_TABLE = (Slot("kind"), Slot("own", lambda a: a.get("kind") == "own" and "items" not in a), Slot("athlete", _NOT_OWN), Slot("goal", _NOT_OWN),
                  Slot("days", _NOT_OWN), Slot("minutes", _NOT_OWN), Slot("time", lambda a: a.get("kind") not in ("home", "other")), Slot("job", lambda a: a.get("kind") in (None, "home", "other") and not _wished_focus(a) and "job" not in a),
                  Slot("limit", _NOT_OWN),
                  Slot("clearance", lambda a: a.get("kind") != "own" and a.get("limit") is True))  # an injury / pain opens «did your doctor say anything about exercising»
_NOT_BREAKFAST = lambda a: a.get("mode") != "breakfast"  # noqa: E731
# R-163: «offer_ok» opens a nutrition draft that was OFFERED beside an exercise programme (breakfast only / a plan matched to professional training); the
# protein supplement is asked for training plans and weight-gain plans; ability + motivation for every full plan (a plan the user cannot or will not run is no plan).
NUTRITION_TABLE = (Slot("offer_ok", lambda a: a.get("mode") in ("breakfast", "training")), Slot("goal"), Slot("allergies"), Slot("energy"), Slot("meals", _NOT_BREAKFAST), Slot("avoid"),
                   Slot("times", _NOT_BREAKFAST), Slot("protein", lambda a: a.get("mode") == "training" or a.get("goal") == "gain"), Slot("ability", _NOT_BREAKFAST),
                   Slot("motivation", _NOT_BREAKFAST))
_DAY_PATTERN = {1: [6], 2: [6, 3], 3: [6, 1, 3], 4: [6, 1, 3, 4], 5: [6, 7, 1, 3, 4], 6: [6, 7, 1, 2, 3, 4], 7: [1, 2, 3, 4, 5, 6, 7]}
_DEFAULT_TIMES = ("08:00", "13:00", "20:00")
_SNACK_TIME = "17:00"

# ------------------------------------------------------------------------------------------------------------------------------------- recognising a start
_TELL_ME = re.compile(r"(?:چه چیز(?:ی|هایی)? (?:را |رو )?(?:باید )?(?:به تو )?بگو|چه اطلاعات|what (?:should|do) i (?:tell|say)|what (?:info|information))")
_TOPIC = re.compile(r"(?:ورزش|تمرین|حرکت|کشش|عضل|کمر|زانو|\bپا(?:ها|یم|ی)?\b|شانه|سرشانه|گردن|دیسک|درد|آسیب|صبح|عصر|شب|ساعت|دقیقه|\bروز|هفته|خونه|خانه|باشگاه|استخر|شنا|وزنه|لاغر|وزن|"
                    r"\bexercis|workout|training|minute|morning|evening|knee|\bback\b|shoulder|\blegs?\b|\bhome\b|\bgym\b|\bpain|\bdays?\b|\bweek|\bhours?\b|"
                    r"تمرين|رياضة|دقيقة|صباح|ركبة|ظهر|كتف)")


def _why(code: str) -> None:
    """One reason code per interview decision, so a phone test can be diagnosed from the log (D-731)."""
    logger.info("programme_interview:%s", code)


def _on_topic(text: str) -> bool:
    """A SUBSTANTIAL message (3+ words) about exercise / the body / time continues the open interview even after another turn; a lone word does not
    (it could belong to any conversation)."""
    f = fold(text)
    return len(f.split()) >= 3 and bool(_TOPIC.search(f))


_PROGRAMME_WORD = re.compile(r"(?:برنامه|پلن|رژیم|\bplans?\b|\bprogramme?s?\b|\bdiet\b|برنامج|نظام)", re.I)
_EXERCISE_WORD = re.compile(r"(?:ورزش|تمرین|فیزیوتراپی|باشگاه|حرکات|\bexercise|\btraining\b|\bworkouts?\b|\bgym\b|\bphysio|رياض|تمرين|تمارين|نادي)", re.I)
_NUTRITION_WORD = re.compile(r"(?:غذایی|تغذیه|رژیم|غذا\b|\bdiet\b|\bnutrition|\bmeal|غذائي|غذائ|تغذية|وجبات)", re.I)
_INTENT = re.compile(r"(?:می\s*[‌ ]?خوا(?:ه|ا)م|میخوام|بساز|بچین|آماده\s*کن|می\s*[‌ ]?خواهی|لازم\s*دارم|نیاز\s*دارم|\bwant\b|\bbuild\b|\bmake\b|\bprepare\b|\bcreate\b|\bset\s+up\b|\bneed\b|"
                     r"أريد|اريد|ابني|جهّز|جهز|اعمل|أحتاج|احتاج)", re.I)
_REMINDER = re.compile(r"(?:یادم|یادآور|\bremind\b|ذكرني|تذكير)", re.I)


_FOLD = str.maketrans({"آ": "ا", "ي": "ی", "ك": "ک", "‌": " ", "ٔ": None})
_FA_INTENT = re.compile(r"(?:می ?خوا(?:ه|ا)م|میخوام|بساز|بچین|اماده ?کن|لازم ?دارم|نیاز ?دارم|دوست ?دارم)")
_FA_PROGRAMME = re.compile(r"(?:برنامه|پلن|رژیم)")
_FA_EXERCISE = re.compile(r"(?:ورزش|تمرین|حرکات|باشگاه|فیزیوتراپی)")
_ASKING = re.compile(r"(?:بدانم|بدونم|بپرسم|بفهمم|توضیح بده)")
_FITNESS_WORD = re.compile(r"(?:تناسب اندام|فیتنس|\bfitness\b|لیاقة|لياقة|لياقه)")
_MERGE_WORD = re.compile(r"(?:ادغام|هر دو|هردو|با هم|همزمان|توام|\bboth\b|\btogether\b|\bcombined\b|\bmerged\b|معا\b|كلاهما|الاثنين|دمج)")
_SCOPE_BOTH = re.compile(r"(?:هر دو|هردو|ادغام|با هم|همزمان|توام|\bboth\b|\btogether\b|\bcombined\b|\bmerged?\b|كلاهما|الاثنين|معا\b|دمج)")
_SCOPE_NUTRITION = re.compile(r"(?:غذا|تغذیه|رژیم|\bnutrition|\bdiet\b|\bmeal|غذائ|تغذية|وجبات|اكل)")
_SCOPE_EXERCISE = re.compile(r"(?:ورزش|تمرین|باشگاه|فیزیوتراپی|\bexercise|\bworkout|\btraining|\bgym\b|رياض|تمرين|تمارين)")


def fold(text: Any) -> str:
    """One spelling for matching Persian wishes: «آماده/اماده», Arabic yeh/kaf, half-space = space, hamza mark dropped, lower case."""
    return " ".join(str(text or "").translate(_FOLD).lower().split())


def start_domain(text: str) -> Optional[str]:
    """«exercise» / «nutrition» when the message asks Sedi to BUILD a programme (a wish, never a question about an existing one), else None.
    D-731: «اماده کن» (no آ) and «تمرین روزانه ... می‌خوام» (no word «برنامه») are wishes too."""
    t = " ".join((text or "").split())
    f = fold(text)
    if not t or "?" in t or "؟" in t or _REMINDER.search(t) or _ASKING.search(f):
        return None
    programme = _PROGRAMME_WORD.search(t) or _FA_PROGRAMME.search(f)
    intent = _INTENT.search(t) or _FA_INTENT.search(f)
    exercise_wish = bool(_FA_EXERCISE.search(f) and _FA_INTENT.search(f))
    if not ((programme and intent) or exercise_wish):
        return None
    ex = _EXERCISE_WORD.search(t) or _FA_EXERCISE.search(f)
    nu = _NUTRITION_WORD.search(t)
    if ex and nu and _MERGE_WORD.search(f):
        return "both"  # R-162: «a nutrition and exercise programme together» builds the exercise part, then the nutrition part, as ONE merged plan
    if _FITNESS_WORD.search(f) and not (ex or nu):
        return "fitness"  # R-162: the Fitness box's plain wish - Sedi first asks which programme the user wants
    if ex and not nu:
        return "exercise"
    if nu and not ex:
        return "nutrition"
    if ex and nu:
        # the nutrition seed says «برنامهٔ غذایی», the exercise seed «تمرین / ورزش»: the first of the two words in the message decides
        e = _EXERCISE_WORD.search(t)
        n = _NUTRITION_WORD.search(t)
        return "exercise" if (e is None or e.start() <= n.start()) else "nutrition"
    return None


# ------------------------------------------------------------------------------------------------------------------------------------------ the draft
def _read(db: Any, user_id: int) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=DRAFT_DOMAIN):
            if row.key == DRAFT_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict) and data.get("domain") and data.get("at"):
                    if datetime.utcnow() - datetime.fromisoformat(str(data["at"])) <= IDLE:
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


_CLOCK_PHRASE = re.compile(r"ساعت\s*\d{1,2}(?:[:.]\d{2})?(?:\s*(?:تا|-|الی)\s*\d{1,2}(?:[:.]\d{2})?)?")
_UNTIL_PHRASE = re.compile(r"تا\s*ساعت\s*\d{1,2}(?:[:.]\d{2})?")
_DURATION_PHRASE = re.compile(r"\d{1,3}\s*(?:دقیقه|دقيقة|دقائق|\bmin(?:ute)?s?\b)")
_A_PROGRAMME = re.compile(r"(?:یک|یه)\s*برنامه")


def _no_clock(text: Any) -> str:
    """The text without clock phrases («ساعت ۷ تا ۸», «تا ساعت ۱۰») and the «a programme» of «یک برنامه»: what is left may hold a COUNT or a DURATION."""
    t = " ".join(str(text or "").translate(_DIGITS).replace("‌", " ").lower().split())
    t = _UNTIL_PHRASE.sub(" ", t)
    t = _CLOCK_PHRASE.sub(" ", t)
    return _A_PROGRAMME.sub(" ", t)


def _no_duration(text: Any) -> str:
    """The text without durations («۲۰ دقیقه») and «until» phrases: what is left may hold a CLOCK time."""
    t = " ".join(str(text or "").translate(_DIGITS).replace("‌", " ").lower().split())
    return _UNTIL_PHRASE.sub(" ", _DURATION_PHRASE.sub(" ", t))


def parse_days(text: str) -> Optional[int]:
    t = " ".join(str(text or "").lower().split())
    if re.search(r"(?:هر\s*روز|همه\s*روز|روزانه|\bevery\s*day\b|\bdaily\b|كل\s*يوم|يوميًا|يوميا)", t):
        return 7
    return _int_in(_no_clock(text), 1, 7)


def parse_minutes(text: str) -> Optional[int]:
    from backend.app.services.i8 import today as td

    clean = _no_clock(text)
    value = td.parse_minutes(clean)
    if value is None:
        value = _int_in(clean, 10, 180)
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
    text = _no_duration(text)
    found = parse_times(text, 1) or parse_times(text, 1, bare=True)
    if found:
        return found[0]
    t = " ".join(str(text or "").lower().split())
    for rx, hhmm in _PERIOD_DEFAULT:
        if rx.search(t):
            return hhmm
    return None


_NONE = re.compile(r"^\W*(?:ندارم|نه|خیر|نیست|هیچ(?:ی)?|no|none|nothing|nope|لا\s*يوجد|لا|ما\s*في)\b", re.I)
_PAIN = re.compile(r"(?:درد|آسیب|زانو|کمر|گردن|شانه|مچ|دیسک|جراحی|\bpain|injur|\bknee|\bback\b|\bneck\b|\bshoulder|surgery|ألم|اصابة|إصابة|ركبة|ظهر|رقبة)", re.I)


_LIGHT_WORDS = re.compile(r"(?:سبک|ساده|آسان|اسان|ملایم|روزانه|\blight\b|\beasy\b|\bsimple\b|\bgentle\b|\bdaily\b|\bcasual\b|خفيف|بسيط|سهل|لطيف|يومي)", re.I)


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
    if _LIGHT_WORDS.search(t):
        return ("home", None)  # R-162 pilot: «a light / simple / daily programme» names no place - the plain home session is the default, never a re-asked question
    return None


def _athlete_words(t: str) -> Optional[str]:
    if re.search(r"(?:تازه|شروع|مبتدی|مبتدئ|\bbeginner|just\s+start|\bnew\s+to|أبدأ|ابدأ|نیستم|لست)", t):
        return "beginner"
    if re.search(r"(?:گاهی|گاه\s*گاهی|\bsometimes|\boccasional|أحيانا|أحيانًا|احيانا)", t):
        return "regular"
    if re.search(r"(?:حرفه|\bprofessional|\bathlete|\bcompetit|محترف|رياضي|ورزشکار)", t):
        return "athlete"
    return None


def parse_athlete(text: str) -> Optional[str]:
    from backend.app.services.i8 import energy_intake as ei

    t = " ".join(str(text or "").lower().split())
    words = _athlete_words(t)
    if words:
        return words
    if len(t.split()) > 4:
        return None  # D-731: a long message holds many facts; its yes/no words are not the answer to «athlete or beginner?»
    yn = ei.parse_yes_no(t)
    return None if yn is None else ("athlete" if yn else "beginner")


def parse_goal_exercise(text: str) -> Optional[str]:
    t = " ".join(str(text or "").lower().split())
    for goal, rx in (("rehab", r"(?:بازتوان|درمان|آسیب|\brehab|\brecover|\binjur|تأهيل|إصابة)"),
                     ("weight_loss", r"(?:لاغر|کاهش\s*وزن|چربی|\blose\b|\bweight\s*loss|\bslim|إنقاص|انقاص|تخسيس)"),
                     ("muscle", r"(?:عضله|عضلات|حجم|قدرت|تقویت|بدن\s*سازی|\bmuscle|\bstrength|\bbulk|عضل)"),
                     ("endurance", r"(?:استقامت|دوندگی|\bendurance|\bstamina|تحمل|تحمّل)"),
                     ("fitness", r"(?:تناسب|سلامت|\bfit|\bhealth|لياقة|صحة)")):
        if re.search(rx, t):
            return goal
    if am.wellbeing_aim(text):
        return "fitness"  # R-164: «سرحال بشم», «انرژی بگیرم», «feel better» - well-being is the fitness aim
    return None


_RECOVERED = re.compile(r"(?:خوب شد|بهتر شد|بهبود(?: یافت| پیدا)?|دیگه درد ندارم|درد ندارم|دردی ندارم|درد نمی ?کند|درد نمی ?کنه|محدودیتی (?:ندارم|ندارد|نیست|تعریف نکرده|نداده)|"
                        r"مشکلی (?:ندارم|ندارد|نیست)|\bhealed\b|\brecovered\b|\bno longer\b|\bno restrictions?\b|\bno limits?\b)")


_CLAUSES = re.compile(r"[,،.;؛]|\bولی\b|\bاما\b|\bو\b|\bbut\b|\bhowever\b|\band\b|لكن|لکن")
_AFFIRM = re.compile(am._f(r"(?:دارم|داره|دارد|هستم|مبتلا|\bi have\b|\bi've\b|\bsuffer|\bdiagnosed|عندي|أعاني|اعاني)"), re.I)
_DENY = re.compile(am._f(r"(?:ندارم|نداره|ندارد|نیست|نبود|\bno\b|\bnot\b|\bdon'?t\b|\bnone\b|\bwithout\b|\bلا\b|\bليس)"), re.I)


def _discloses(clause: str) -> bool:
    """Codex P2: a clause that says the user HAS something («دیابت دارم») is a disclosed condition even when another clause says «no particular problem»."""
    c = am.norm(clause)
    return bool(_AFFIRM.search(c)) and not _DENY.search(c)


def parse_limit(text: str) -> Optional[dict]:
    t = " ".join(str(text or "").split())
    if not t:
        return None
    if _RECOVERED.search(fold(t)) and not _has_pain(_RECOVERED.sub(" ", fold(t))):
        return {"limit": False}  # D-731: «محدودیتی تعریف نکرده / زانویم خوب شده» is NO limit, not a limit with that text
    if _NONE.match(t.lower()) and not _PAIN.search(t):
        return {"limit": False}
    if am.nothing(t) and not _has_pain(t) and not any(_discloses(c) for c in _CLAUSES.split(t)):
        return {"limit": False}  # R-164: «مشکل خاصی ندارم», «نیازی نیست», «I'm fine» - by meaning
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
# R-164: what the offered meal is called (saying the thing itself = yes), «no approval is needed», and a change of the clock time at the proposal
_OFFER_TOPIC = re.compile(am._f(r"(?:صبحانه|غذا|وعده|breakfast|meal|food|فطور|وجبه|طعام|برنامه غذایی)"))
_NEEDLESS = re.compile(am._f(r"(?:نیازی|لازم)[^.?]{0,30}(?:نیست|ندارم|نداره)|\bno need\b|\bnot needed\b|\bdon'?t need\b|\bلا داعي\b"))
_TIME_CHANGE_VERB = re.compile(am._f(r"(?:بگذار|بذار|عوض|تغییر|ببر|بیار|بشه|باشه|کن|\bchange|\bmove|\bset\b|\bmake it\b|\bat\b)"))


def _revise_time(text: str, a: dict) -> bool:
    """«ساعتش را ۱۸ بگذار» / «بذارش عصر» at the proposal: a short sentence with a clock time (or a time-of-day word and a change verb) changes the programme's time."""
    t = " ".join(str(text or "").split())
    if len(t.split()) > 8:
        return False
    found = parse_times(_no_duration(t), 1)
    if not found:
        period = _period_time(t)
        found = [period] if period and _TIME_CHANGE_VERB.search(am.norm(t)) else []
    if found and found[0] != a.get("time"):
        a["time"] = found[0]
        return True
    return False


def _period_time(text: str) -> Optional[str]:
    t = " ".join(str(text or "").lower().replace("‌", " ").split())
    for rx, hhmm in _PERIOD_DEFAULT:
        if rx.search(t):
            return hhmm
    return None


# ---- R-150: STRICT extractors - one answer may fill several slots, so each of these accepts only an unmistakable phrase (a bare number is never enough)
_PAIN_STRICT = re.compile(r"(?:درد|آسیب|دیسک|جراحی|عمل\s*(?:کرد|داشت)|\bpain\b|\bhurts?\b|\binjur|\bsurgery|ألم|اصابة|إصابة|عملية)", re.I)
_DAYS_STRICT = re.compile(r"(\d{1,2}|یک|یه|دو|سه|چهار|پنج|شش|شیش|هفت|\bone\b|\btwo\b|\bthree\b|\bfour\b|\bfive\b|\bsix\b|\bseven\b|ثلاث|ثلاثة|أربع|اربع|خمس|خمسة|ست|ستة|سبع|سبعة)"
                          r"\s*(?:روز|بار|جلسه|\bdays?\b|\btimes\b|\bsessions?\b|أيام|ايام|مرات|مرة)", re.I)
_MINUTES_STRICT = re.compile(r"(?:\d{1,3}\s*(?:دقیقه|دقيقة|دقائق|\bmin(?:ute)?s?\b)|(?:یک|یه|دو|نیم|\d|\ban?\b|\bone\b|\btwo\b)\s*(?:ساعت|ساعة|\bhours?\b)(?![\s\d]*(?:صبح|عصر|شب|ظهر|\bam\b|\bpm\b))"
                             r"(?:\s*(?:و\s*نیم|و\s*نصف|and\s+a\s+half|and\s+half))?)", re.I)
_MEALS_STRICT = re.compile(r"(\d|دو|سه|چهار|پنج|شش|\btwo\b|\bthree\b|\bfour\b|\bfive\b|\bsix\b|ثلاث|ثلاثة|أربع|اربع|خمس|خمسة|ست|ستة)\s*(?:وعده|\bmeals?\b|وجبات|وجبة)", re.I)


_NEG_BEFORE = re.compile(r"(?:بدون|\bno\b|\bnot\b|\bwithout\b|\bnever\b|\bnone\b|بلا|لا\s+(?:ألم|إصابة|اصابة)|هیچ|نه\s*درد|نه\s*آسیب)\W*(?:\w+\W+){0,3}$", re.I)
_NEG_AFTER = re.compile(r"^\W*(?:\w+\W+){0,2}?(?:ندارم|ندارد|نیست|نبود|نمی\s*[\u200c ]?کند|نمی\s*[\u200c ]?کنه|\bfree\b|\bno\s+more\b|لا\s*يوجد)", re.I)


def _has_pain(text: str) -> bool:
    """A pain / injury word that is stated, not negated («بدون درد», «درد ندارم», «no pain or injuries»)."""
    t = " ".join(str(text or "").split())
    for m in _PAIN_STRICT.finditer(t):
        before, after = t[max(0, m.start() - 40): m.start()], t[m.end(): m.end() + 30]
        if not (_NEG_BEFORE.search(before) or _NEG_AFTER.search(after)):
            return True
    return False


def _x_days(text: str) -> Optional[dict]:
    t = " ".join(str(text or "").replace("\u200c", " ").split())
    if re.search(r"(?:هر\s*روز|همه\s*روز|روزانه|\bevery\s*day\b|\bdaily\b|كل\s*يوم)", t, re.I):
        return {"days": 7}
    m = _DAYS_STRICT.search(t.translate(_DIGITS))
    n = _int_in(m.group(1), 1, 7) if m else None
    return {"days": n} if n else None


def _x_minutes(text: str) -> Optional[dict]:
    m = _MINUTES_STRICT.search(" ".join(str(text or "").replace("\u200c", " ").split()).translate(_DIGITS))
    value = parse_minutes(m.group(0)) if m else None
    return {"minutes": value} if value else None


def _x_time(text: str) -> Optional[dict]:
    found = parse_times(_no_duration(text), 1)
    if found:
        return {"time": found[0]}
    period = _period_time(_no_duration(text))  # R-164: «تمرینات صبحگاهی», «عصرها», «in the morning» say the time of day - never asked again
    return {"time": period} if period else None


def _x_athlete(text: str) -> Optional[dict]:
    """Only unmistakable self-descriptions: «برنامهٔ حرفه‌ای» is a kind of programme, not «I am a professional athlete»."""
    t = " ".join(str(text or "").lower().replace("‌", " ").split())
    if re.search(r"(?:تازه\s*شروع|مبتدی|مبتدئ|\bbeginner|just\s+start|\bnew\s+to|بدأت\s+للتو)", t):
        return {"athlete": "beginner"}
    if re.search(r"(?:گاهی\s*ورزش|گاه\s*گاهی\s*ورزش|\bexercise\s+sometimes|\bsometimes\s+exercise|أتمرن\s+أحيانا)", t):
        return {"athlete": "regular"}
    if re.search(r"(?:ورزشکار\s*(?:حرفه|هستم)|حرفه\s*ای\s*(?:هستم|ام)\b|\bprofessional\s+athlete|\bi\s*am\s+an?\s+athlete|رياضي\s+محترف)", t):
        return {"athlete": "athlete"}
    return None


def _x_goal(text: str) -> Optional[dict]:
    value = parse_goal_exercise(text)
    return {"goal": value} if value else None


def _x_limit(text: str) -> Optional[dict]:
    t = " ".join(str(text or "").split())
    return {"limit": True, "limit_text": t[:120]} if _has_pain(t) else None


def _x_meals(text: str) -> Optional[dict]:
    m = _MEALS_STRICT.search(" ".join(str(text or "").split()).translate(_DIGITS))
    n = _int_in(m.group(1), 2, 6) if m else None
    return {"meals": n} if n else None


_FOCUS = (("back", r"(?:\bکمر|\bپشت\b|دیسک|\bback\b)"), ("shoulders", r"(?:\bشانه|سرشانه|\bshoulders?\b|كتف)"),
          ("legs", r"(?:\bپا\b|\bپاها|\bپاهای|\bپایم|\bران\b|\bساق|\blegs?\b|\bquads?\b|ساق|رجل)"), ("core", r"(?:\bشکم|مرکز بدن|\bcore\b|\babs\b|بطن)"),
          ("arms", r"(?:\bبازو|\barms?\b|ذراع)"), ("chest", r"(?:\bسینه|\bchest\b|صدر)"))


def _x_focus(text: str) -> Optional[dict]:
    """The body areas the user wants to work on («تقویت کمر و سرشانه و پاها»), in the order of the table."""
    f = fold(text)
    found = [key for key, rx in _FOCUS if re.search(rx, f)]
    return {"focus": found} if found else None


def _absorb(text: str, a: dict, skip: tuple = ()) -> bool:
    """D-731: EVERY message of an open exercise interview is read for everything it holds (areas, aim, time, minutes, days, limit, recovery) - not only
    for the awaited slot - so one long message fills many slots and Sedi asks only what is still missing. True when something new was learned."""
    before = repr(sorted((k, repr(v)) for k, v in a.items()))
    recovered = bool(_RECOVERED.search(fold(text)))
    if recovered:
        a["limit"], a["recovered"] = False, True  # the user's own words beat an old memory («زانویم خوب شده», «محدودیتی تعریف نکرده»)
        a.pop("limit_text", None)
    pain = _x_limit(text)
    if pain and not (recovered and not _has_pain(_RECOVERED.sub(" ", fold(text)))):
        a.update(pain)  # a pain / injury the user states NOW always counts (even after «محدودیتی تعریف نکرده»)
    held = {k: a.pop(k) for k in list(a.get("prev") or []) if k in a}  # R-170: a value taken from the PREVIOUS programme is only a default - what the user says now beats it
    eng.extract_extra(text, a, EXERCISE_EXTRACTORS, skip=tuple(skip) + ("limit",))
    for key, value in held.items():
        a.setdefault(key, value)
        if a[key] != value:
            a["prev"] = [k for k in a.get("prev") or [] if k != key]  # the user changed it: no longer a default
    focus = _x_focus(text)
    if focus:
        a["focus"] = [k for k, _rx in _FOCUS if k in set(a.get("focus") or []) | set(focus["focus"])]
    return repr(sorted((k, repr(v)) for k, v in a.items())) != before


EXERCISE_EXTRACTORS = {"athlete": _x_athlete, "goal": _x_goal, "days": _x_days, "minutes": _x_minutes, "time": _x_time, "limit": _x_limit}
NUTRITION_EXTRACTORS = {"meals": _x_meals}
_NO_EXTRAS_FROM = ("own", "name", "energy", "allergies", "avoid", "times", "clearance", "offer_ok", "protein", "ability", "motivation")  # free-text / structured answers: nothing else is read from them


# ------------------------------------------------------------------------------------------------------------------------------------------ builders
def _gentle(activity: str) -> str:
    from backend.app.services.i8 import burn_options as bo

    return activity if activity in bo.GENTLE or activity == "stretching" else "brisk_walking"


# D-731: the moves of a home session, per body area. (id, activity, sets, reps) - the texts are catalog texts «programme.move.<id>» (three languages).
_MOVES = {  # area -> candidate moves in rank order; the library (R-158) adds the push-up / plank / sit-up families, filtered by the user's limit
    "back": ("bird_dog", "glute_bridge", "cat_cow", "superman"),
    "shoulders": ("scapula_squeeze", "wall_push_up", "chest_stretch"),
    "legs": ("chair_squat", "calf_raise", "squat", "lunge"),
    "core": ("dead_bug", "plank", "glute_bridge", "crunch", "side_plank"),
    "arms": ("wall_push_up", "scapula_squeeze", "knee_push_up", "push_up"),
    "chest": ("wall_push_up", "scapula_squeeze", "knee_push_up", "push_up"),
}
_GENERAL_FOCUS = ("legs", "back", "shoulders")
_FOCUS_IMPLIED_BY = {"back": {"back"}, "shoulders": {"shoulder"}, "legs": {"knee", "hip", "ankle", "foot"}}


def _wished_focus(a: dict) -> list:
    """The body areas the user WISHES to train. An area only named because it hurts («کمر درد دارم» also reads as «back») is a sore area, not a wish."""
    sore = _areas_in(str(a.get("limit_text") or "")) if a.get("limit") else set()
    return [f for f in (a.get("focus") or []) if not (_FOCUS_IMPLIED_BY.get(f, set()) & sore)]
_WARM_MIN, _COOL_MIN, _MOVE_MIN = 5, 3, 3
_DEFAULT_STRETCH = ("cat_cow", "chest_stretch", "hip_flexor_stretch", "neck_side_stretch", "shoulder_circles", "hamstring_stretch", "calf_stretch")


def _session_shape(minutes: int) -> tuple:
    """R-164: the fixed shape of a daily home session: (warm-up minutes, stretching moves, strength moves). 30 minutes = 5 warm-up + 2 stretches + 3 strength moves,
    5 minutes each; a shorter session keeps the order (warm-up, stretch, strength) with fewer moves."""
    if minutes >= 25:
        return 5, 2, 3
    if minutes >= 20:
        return 5, 1, 2
    return 3, 1, 2


def _session_items(a: dict, lang: str) -> list:
    """R-164: warm-up (carries the reminder time) + the stretching moves + the strength moves, every chosen day, the minutes shared equally; the user's work
    and sore areas (R-163) choose WHICH moves come first. Fewer words: the text of a move lives on its card, not in the programme."""
    minutes = int(a.get("minutes") or 30)
    days = list(_DAY_PATTERN.get(int(a.get("days") or 3), _DAY_PATTERN[3]))
    gentle = bool(a.get("limit")) or a.get("goal") == "rehab" or bool(a.get("gentle_age")) or bool(a.get("gentle_prev")) or a.get("clearance") == "no"
    warm, n_stretch, n_strength = _session_shape(minutes)
    wanted = [k for k in (a.get("focus") or []) if k in _MOVES] or list(_GENERAL_FOCUS)
    from itertools import zip_longest

    from backend.app.services.i8 import move_library as ml
    from backend.app.services.i8 import programme_job as pj

    limit_areas = _areas_in(str(a.get("limit_text") or "")) if a.get("limit") else set()
    options = {area: [m for m in _MOVES[area] if ml.suitable(m, bool(gentle), limit_areas)] or list(_MOVES[area][:2]) for area in wanted}
    # R-163: the user's sore areas (gentle regional moves) and WORK (the job's moves) come first, interleaved so neither starves the other.
    job = a.get("job") if a.get("job") in pj.JOB_MOVES and not _wished_focus(a) else None
    regional = pj.regional_moves(limit_areas, per_region=2, limit_areas=limit_areas) if limit_areas else []
    first: list = []
    for pair in zip_longest(regional, pj.job_moves(job, gentle=gentle, limit_areas=limit_areas)):
        for move_id in pair:
            if move_id and move_id not in first:
                first.append(move_id)
    is_stretch = lambda m: ml.MOVES[m][0] == "stretching"  # noqa: E731
    pool_stretch = [m for m in first if is_stretch(m)]
    pool_strength = [m for m in first if not is_stretch(m)]
    for rank in range(5):  # then the usual area-by-area candidates
        for area in wanted:
            if rank < len(options[area]):
                m = options[area][rank]
                (pool_stretch if is_stretch(m) else pool_strength).append(m)
    pool_stretch += [m for m in _DEFAULT_STRETCH if m in ml.MOVES and ml.suitable(m, bool(gentle), limit_areas)]
    pool_stretch += [m for m, row in ml.MOVES.items() if row[0] == "stretching" and ml.suitable(m, bool(gentle), limit_areas)]
    pool_strength += [m for m in ("chair_squat", "wall_push_up", "glute_bridge", "bird_dog", "calf_raise", "plank", "dead_bug") if m in ml.MOVES and ml.suitable(m, bool(gentle), limit_areas)]
    picked_stretch = list(dict.fromkeys(pool_stretch))[:n_stretch]
    picked_strength = [m for m in dict.fromkeys(pool_strength) if m not in picked_stretch][:n_strength]
    for rep_move in (pj.regional_moves(limit_areas, per_region=1, limit_areas=limit_areas) if limit_areas else []):  # R-163: EVERY sore region keeps a move of its own
        if rep_move in picked_stretch or rep_move in picked_strength:
            continue
        group = picked_stretch if is_stretch(rep_move) else picked_strength
        spare = [i for i, m in enumerate(group) if m not in regional[:len(limit_areas)] and m != rep_move]
        if spare:
            group[spare[-1]] = rep_move
        else:
            group.append(rep_move)
    count = max(1, len(picked_stretch) + len(picked_strength))  # the minutes are shared by the moves actually chosen
    per = max(2, (minutes - warm) // count)
    extra = max(0, (minutes - warm) - per * count)  # the remainder goes to the last move: the session is exactly the minutes the user asked for
    time = a.get("time") or "07:00"  # R-164: a home session never asks «morning or evening?»: the stated time, else 07:00 (the proposal shows it; a word changes it)
    items = [{"activity": "stretching", "days": days, "minutes": warm, "time": time, "role": "warm_up",
              "note": sedi_copy.t("programme.move.warm_up.gentle" if gentle else "programme.move.warm_up", lang)}]  # R-158 am.3: the explained warm-up opens every session
    for move_id in picked_stretch + picked_strength:
        activity, sets, reps = ml.MOVES[move_id][0], ml.MOVES[move_id][2], ml.MOVES[move_id][3]
        real_reps = max(5, int(reps * 0.75)) if gentle else reps
        items.append({"activity": activity, "days": days, "sets": sets, "reps": real_reps, "minutes": per, "time": None,
                      "note": ml.note(move_id, lang, sets, real_reps), "move": move_id})
    if extra and len(items) > 1:
        items[-1]["minutes"] += extra
    return items


_PHYSIO_REGION = {"joints": "knee", "knee": "knee", "back": "back", "neck": "neck", "shoulder": "shoulders", "hip": "hips", "ankle": "ankle", "foot": "ankle", "wrist": "wrist", "elbow": "wrist"}
_PHYSIO_MOVE_MIN = 3
_PHYSIO_WARM_MIN = 3


def _physio_items(a: dict, lang: str) -> list:
    """R-158: a physiotherapy programme for the user's own sore area(s) - the library's rehabilitation moves of that region (physio first, then the gentle home
    moves of the same region), each its own item, every day, the first one carrying the reminder time. [] when no sore area is known (the single-step programme)."""
    from backend.app.services.i8 import move_library as ml

    areas = _areas_in(str(a.get("limit_text") or "") + " " + " ".join(str(x) for x in (a.get("focus") or [])))
    regions = [r for r in dict.fromkeys(_PHYSIO_REGION[x] for x in sorted(areas) if x in _PHYSIO_REGION)][:2]
    if not regions:
        return []
    minutes = int(a.get("minutes") or 20)
    per_region = max(1, min(4, ((minutes - _PHYSIO_WARM_MIN) // _PHYSIO_MOVE_MIN) // len(regions)))  # the total stays inside the user's minutes
    picked: list = []
    for region in regions:
        pool = [m for m in ml.MOVES if ml.REGION.get(m) == region and ml.MOVES[m][5]]  # gentle only
        pool.sort(key=lambda m: ml.CATEGORY.get(m) != "physio")  # rehabilitation moves first (stable)
        picked += [m for m in pool if m not in picked][:per_region]
    days = list(_DAY_PATTERN.get(max(1, min(7, int(a.get("days") or 7))), _DAY_PATTERN[7]))
    items = [{"activity": "stretching", "days": days, "minutes": _PHYSIO_WARM_MIN, "time": a.get("time"), "note": sedi_copy.t("programme.move.warm_up.physio", lang)}]  # R-158 am.3
    for n, mid in enumerate(picked):
        activity, _kind, sets, reps = ml.MOVES[mid][0], ml.MOVES[mid][1], ml.MOVES[mid][2], ml.MOVES[mid][3]
        items.append({"activity": activity, "days": days, "sets": sets, "reps": reps, "minutes": _PHYSIO_MOVE_MIN, "time": None,
                      "note": ml.note(mid, lang, sets, reps), "move": mid})
    return items


def build_exercise(a: dict, lang: str = "fa") -> tuple:
    """(kind, items, gentle) from the interview answers. A home / unspecified programme is a SESSION of named moves for the wanted body areas
    (D-731); gym / physio / sport / walking keep one main step on the chosen days at the chosen time; a limit / a rehab aim / a beginner keeps the load
    gentle and the session short."""
    kind = a.get("kind") or "other"
    if kind == "physio":
        physio = _physio_items(a, lang)
        if physio:
            return "physio", physio, True
    if kind in ("home", "other") and (a.get("focus") or kind == "home") and a.get("kind") != "own":
        gentle_home = bool(a.get("limit")) or a.get("goal") == "rehab" or bool(a.get("gentle_age")) or a.get("clearance") == "no"
        return "home", _session_items(a, lang), gentle_home
    if kind == "own" and a.get("items"):
        return "other", [{**i, "time": a.get("time")} for i in a["items"]], False
    days = list(_DAY_PATTERN.get(int(a.get("days") or 3), _DAY_PATTERN[3]))
    minutes = int(a.get("minutes") or 30)
    gentle = bool(a.get("limit")) or a.get("goal") == "rehab" or bool(a.get("gentle_age")) or a.get("clearance") == "no"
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
    allergen or an avoided food; the time of each meal is the one the user said. R-163: every meal carries up to two substitutes of about the same energy;
    mode «breakfast» = ONE suggested breakfast beside a light exercise programme; mode «training» adds a snack before and a food after the session sized to
    its burn; a user with low ability / motivation gets at most three meals."""
    from backend.app.services.i8 import food_chat as fc
    from backend.app.services.i8 import food_energy as fe
    from backend.app.services.i8 import programme_meals as pm

    _known, allergens = fc._allergens(db, user_id)
    mode = a.get("mode")
    goal = a.get("goal") or energy.get("goal_effective") or "maintain"
    if mode == "breakfast":
        goal = "maintain"  # a suggestion beside daily movement never restricts
    effective = energy.get("goal_effective") or goal
    if mode == "breakfast":
        effective = "maintain"
    kind = {"lose": "weight_loss", "gain": "weight_gain"}.get(effective, "maintenance")
    target = (float(energy["low"]) + float(energy["high"])) / 2.0
    n = int(a.get("meals") or 3)
    simple = pm.is_simple(a)
    training = mode == "training" and int(a.get("train_kcal") or 0) >= 100
    if simple:
        n = min(n, 2 if training else 3)  # Codex P2: on a training day the after-session food is the third eating occasion - «at most three» stays true
    slots = {2: ["lunch", "dinner"], 3: ["breakfast", "lunch", "dinner"], 4: ["breakfast", "lunch", "snack", "dinner"],
             5: ["breakfast", "snack", "lunch", "snack", "dinner"], 6: ["breakfast", "snack", "lunch", "snack", "dinner", "snack"]}.get(n, ["breakfast", "lunch", "dinner"])
    if mode == "breakfast":
        slots = ["breakfast"]
    share = {"breakfast": 0.25, "lunch": 0.35, "dinner": 0.30, "snack": 0.10}
    total = 1.0 if mode == "breakfast" else sum(share[s] for s in slots)
    times = list(a.get("times") or _DEFAULT_TIMES)
    clock = {"breakfast": times[0] if len(times) > 0 else _DEFAULT_TIMES[0], "lunch": times[1] if len(times) > 1 else _DEFAULT_TIMES[1],
             "dinner": times[2] if len(times) > 2 else _DEFAULT_TIMES[2], "snack": _SNACK_TIME}
    if mode == "breakfast":
        clock["breakfast"] = pm.shift_time(a.get("train_time"), 40) or clock["breakfast"]  # right after the daily movement
    avoid = set(a.get("avoid") or [])
    items, used = [], set()
    for slot in slots:
        kcal = round(target * share[slot] / total * (0.8 if mode == "breakfast" else 1.0), -1)  # R-164: a pleasant breakfast = the main dish (80%) + a fruit
        pick = pm.pick_with_alternatives(fe, kcal, allergens=allergens, goal=effective, slot=slot, avoid=avoid, used=used)
        if pick is None:
            return kind, []  # a day with a missing meal is never offered (the caller falls back to the normal conversation)
        used.add(pick["food"])
        foods = [{"food": pick["food"], "qty": pick["qty"]}]
        if mode == "breakfast":
            fruit = next((f for f in pm.BREAKFAST_FRUIT if f in fe.FOODS and f not in avoid and not (fe.FOODS[f]["allergens"] & allergens)), None)
            if fruit:
                foods.append({"food": fruit, "qty": 1.0})
        items.append({"slot": slot, "days": [1, 2, 3, 4, 5, 6, 7], "time": clock[slot], "foods": foods, "alternatives": pick["alternatives"]})
    if training:
        pre, post, supplement = pm.pre_post_kcal(int(a["train_kcal"]), a.get("protein"))
        days = [int(d) for d in (a.get("train_days") or []) if str(d).isdigit() and 1 <= int(d) <= 7] or [1, 2, 3, 4, 5, 6, 7]
        start = a.get("train_time")
        for tag, want, when in (("pre", pre, pm.shift_time(start, -45)), ("post", post, pm.shift_time(start, int(a.get("train_minutes") or 45) + 30))):
            if want < 40 or (simple and tag == "pre"):  # a simple plan keeps only the recovery food after the session
                continue
            pick = pm.pick_with_alternatives(fe, want, allergens=allergens, goal="maintain", slot="snack", avoid=avoid, used=set())
            if pick is not None:
                note = sedi_copy.t(f"programme.ix.slot.{tag}", lang) + (" + " + sedi_copy.t("programme.ix.note.supplement.short", lang) if tag == "post" and supplement else "")
                item = {"slot": "snack", "days": days, "time": when, "foods": [{"food": pick["food"], "qty": pick["qty"]}], "alternatives": pick["alternatives"], "note": note}
                if tag == "post" and supplement:
                    item["extra_kcal"] = supplement  # Codex P2: the supplement's approximate energy stays in the meal's energy (card + done log)
                items.append(item)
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


NL = chr(10)


def _lean_lines(items: list, lang: str) -> str:
    """R-164: a session programme in four short lines - when / how long, warm-up, the stretching moves, the strength moves (names only; the steps are on the cards)."""
    sep = "، " if lang in ("fa", "ar") else ", "
    lead = next((i for i in items if i.get("time")), items[0])
    total = sum(int(i.get("minutes") or 0) for i in items)
    warm = next((i for i in items if i.get("role") == "warm_up"), None)
    moves = [i for i in items if i.get("move")]
    stretch = [i for i in moves if i.get("activity") == "stretching"]
    strength = [i for i in moves if i.get("activity") != "stretching"]
    head = sedi_copy.t("programme.ix.lean.head" if lead.get("time") else "programme.ix.lean.head.notime", lang, days=_day_text(lead["days"], lang),
                       time=_digits(lead.get("time") or "", lang), minutes=_digits(str(total), lang))
    out = [head]
    if warm:
        out.append(sedi_copy.t("programme.ix.lean.warm", lang, n=_digits(str(warm["minutes"]), lang)))
    for key, group in (("programme.ix.lean.stretch", stretch), ("programme.ix.lean.strength", strength)):
        if group:
            out.append(sedi_copy.t(key, lang, n=_digits(str(group[0]["minutes"]), lang), names=sep.join(sedi_copy.t(f"move.{i['move']}.name", lang) for i in group)))
    return "\n".join(out)


def _proposal_lines(domain: str, items: list, lang: str) -> str:
    from backend.app.services.i8 import body_model as bm
    from backend.app.services.i8 import food_energy as fe

    if domain == "exercise" and any(i.get("move") or i.get("role") for i in items):
        return _lean_lines(items, lang)
    lines = []
    for it in items:
        if domain == "exercise":
            line = sedi_copy.t("programme.ix.line.exercise" if it.get("time") else "programme.ix.line.exercise.notime", lang, activity=bm.name("activity", it["activity"], lang), days=_day_text(it["days"], lang),
                               minutes=_digits(str(it["minutes"]), lang), time=_digits(it.get("time") or "", lang))
            lines.append(line + (chr(10) + "   " + _digits(str(it["note"]), lang) if it.get("note") else ""))
        else:
            foods = ("، " if lang in ("fa", "ar") else ", ").join(
                sedi_copy.t("today.food.item", lang, qty=_digits(f"{float(f.get('qty') or 1.0):g}", lang), unit=sedi_copy.t(f"today.food.unit.{fe.FOODS[f['food']]['unit']}", lang), name=fe.name(f["food"], lang))
                for f in it["foods"] if fe.name(f["food"], lang))  # the portion the user approves is shown (Codex P2)
            slot_name = sedi_copy.t(f"programme.slot.{it['slot']}", lang) + (" (" + str(it["note"]) + ")" if it.get("note") else "")
            line = sedi_copy.t("programme.ix.line.nutrition", lang, slot=slot_name, time=_digits(it.get("time") or "", lang), foods=foods, kcal=_digits(str(fe.energy(it["foods"]) + int(it.get("extra_kcal") or 0)), lang))
            alts = ("، " if lang in ("fa", "ar") else ", ").join(
                sedi_copy.t("today.food.item", lang, qty=_digits(f"{float(f.get('qty') or 1.0):g}", lang), unit=sedi_copy.t(f"today.food.unit.{fe.FOODS[f['food']]['unit']}", lang), name=fe.name(f["food"], lang))
                for f in it.get("alternatives") or [] if f.get("food") in fe.FOODS and fe.name(f["food"], lang))
            lines.append(line + (NL + sedi_copy.t("programme.ix.line.alt", lang, alts=alts) if alts else ""))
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
    """R-150: the engine picks the next question from the interview's slot table and the answers so far."""
    return eng.next_slot(EXERCISE_TABLE if draft["domain"] == "exercise" else NUTRITION_TABLE, draft.get("a") or {})


_PAIN_KEYS = (("function", "pain_fatigue"), ("function", "mobility"), ("medical", "pain_fatigue"), ("medical", "mobility"), ("medical", "health_concerns"),
              ("medical", "conditions"))  # «function.*» is where the discovery questions store the body-function answers
_MEAL_TIME_KEYS = (("intake", "meal_times"), ("routines", "meal_times"))
_JOB_KEYS = (("work", "occupation"), ("work", "work_schedule"))  # R-163: what Sedi already knows about the user's work (I6)
_MEMORY_KEYS = _PAIN_KEYS + _MEAL_TIME_KEYS + _JOB_KEYS + (("lifestyle", "training_profile"), ("lifestyle", "protein_supplement"))


def _prefill(db: Any, user_id: int, draft: dict, lang: str) -> str:
    """R-150 / R-115: what the user already told Sedi fills the slots (never asked again); returns the one sentence in which Sedi says what she remembers
    ('' when nothing was used). Runs once per interview; fail-open."""
    if draft.get("pre"):
        return ""
    draft["pre"] = True
    a = draft.setdefault("a", {})
    used = []
    try:
        memory = eng.memory_texts(db, user_id, _MEMORY_KEYS)
        if draft["domain"] == "exercise":
            if "limit" not in a:
                for key in _PAIN_KEYS:
                    text = memory.get(key, "")
                    if text and _has_pain(text):
                        a["limit"], a["limit_text"] = True, text[:120]
                        used.append(text[:80])
                        break
            if "job" not in a:  # R-163 / R-115: the work Sedi already knows is never asked again
                from backend.app.services.i8 import programme_job as pj

                for key in _JOB_KEYS:
                    said = " ".join(str(memory.get(key, "") or "").split())
                    known = pj.job_of(said) or ("general" if said else None)  # Codex P2: a stored but unclassified occupation is an answered slot too
                    if known:
                        a["job"] = known
                        used.append(memory[key][:60])
                        break
            profile = memory.get(("lifestyle", "training_profile"), "")
            if "athlete" not in a and profile:
                for level in ("athlete", "regular", "beginner"):
                    if any(variant and variant in profile for lg in ("fa", "ar", "en") for variant in sedi_copy.variants(f"programme.ix.athlete.{level}", lg)):
                        a["athlete"] = level
                        used.append(sedi_copy.t(f"programme.ix.athlete.{level}", lang))
                        break
            try:
                from backend.app.services.i8 import today as td

                if td._profile(db, int(user_id), datetime.utcnow().date()).get("stage") == "senior":
                    a["gentle_age"] = True  # age alone keeps the load gentle; nothing to ask
            except Exception:  # noqa: BLE001
                pass
        else:
            times = parse_times(next((memory[k] for k in _MEAL_TIME_KEYS if memory.get(k)), ""), 3, bare=True)
            if "times" not in a and len(times) == 3:
                a["times"] = times
            if "protein" not in a and memory.get(("lifestyle", "protein_supplement")):  # R-115: a known answer is never asked again
                from backend.app.services.i8 import programme_meals as pm

                a["protein"] = pm.parse_protein(memory[("lifestyle", "protein_supplement")]) or "no"
    except Exception:  # noqa: BLE001
        logger.info("programme_prefill_failed")
    if used:
        return sedi_copy.t("programme.ix.known", lang, facts="؛ ".join(used) if lang in ("fa", "ar") else "; ".join(used)) + "\n\n"
    return ""


_RECOVERY_FACT = {"fa": "بدون درد یا محدودیت؛ بهبود یافته (گفتهٔ خودش)", "ar": "بلا ألم أو قيود؛ تعافى (بقوله)", "en": "no pain or limit; recovered (his own words)"}


_AREA_WORDS = {
    "knee": r"(?:زانو|ركبة|ركبه|\bknees?\b)", "back": r"(?:کمر|كمر|ظهر|\bback\b|دیسک|ديسك|\bdisc\b|\bdisk\b)", "neck": r"(?:گردن|رقبة|\bneck\b)",
    "shoulder": r"(?:شانه|کتف|كتف|\bshoulders?\b)", "wrist": r"(?:مچ دست|معصم|\bwrists?\b)", "ankle": r"(?:مچ پا|کاحل|كاحل|\bankles?\b)",
    "hip": r"(?:لگن|\bران\b|مفصل ران|\bhips?\b|ورك)", "joints": r"(?:مفاصل|مفصل|آرتروز|ارتروز|روماتیسم|\bjoints?\b|arthritis)", "elbow": r"(?:آرنج|ارنج|مرفق|\belbows?\b)", "foot": r"(?:کف پا|پاشنه|\bfoot\b|\bheel\b)",
}


def _areas_in(text: str) -> set:
    t = fold(text)
    return {area for area, rx in _AREA_WORDS.items() if re.search(rx, t)}


def _remember_protein(db: Any, user_id: int, text: str, value: str) -> None:
    """R-163 / R-115: «takes a protein supplement» / «does not» is an I6 fact (consent-gated, fail-open) - asked once, used by every module."""
    try:
        from backend.app.services.i6.memory_writes import write_fact

        said = " ".join(str(text or "").split())[:100]
        write_fact(db, int(user_id), "lifestyle", "protein_supplement", (said or value), commit=True)
    except Exception:  # noqa: BLE001
        logger.info("programme_protein_fact_failed")


def _remember_job(db: Any, user_id: int, text: str) -> None:
    """R-163 / R-115: the user's own words about their work become the I6 fact ``work.occupation`` (consent-gated, fail-open) - asked once, used by every module."""
    try:
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), "work", "occupation", text, commit=True)
    except Exception:  # noqa: BLE001
        logger.info("programme_job_fact_failed")


def _record_recovery(db: Any, user_id: int, lang: str, said: str = "") -> None:
    """D-731: «زانویم خوب شده» updates ONLY what Sedi holds about THAT body area (Codex P1): the segments of a stored fact that mention it are dropped,
    every other segment (another injury, an unrelated condition) stays; a fact left empty becomes the recovery statement. A message that names no
    area changes no memory (consent-gated, fail-open)."""
    try:
        areas = _areas_in(said)
        if not areas:
            return
        from backend.app.services.i6.memory_writes import write_fact

        memory = eng.memory_texts(db, user_id, _PAIN_KEYS)
        for (domain, key), text in memory.items():
            segments = [x.strip() for x in re.split(r"[،,;؛./]+|\n+", str(text or "")) if x.strip()]
            kept = [x for x in segments if not (_areas_in(x) and _areas_in(x) <= areas)]  # a segment that also names another area stays as it is
            if len(kept) == len(segments):
                continue
            value = ("، " if lang in ("fa", "ar") else ", ").join(kept) if kept else _RECOVERY_FACT.get(lang, _RECOVERY_FACT["fa"])
            write_fact(db, int(user_id), domain, key, value, commit=True)
    except Exception:  # noqa: BLE001
        logger.info("programme_recovery_fact_failed")


def _qkey(draft: dict, slot: str) -> str:
    """The catalog key of the question for ``slot`` («goal» is asked differently for a nutrition and an exercise programme)."""
    if slot == "offer_ok":
        return "programme.ix.offer.train" if (draft.get("a") or {}).get("mode") == "training" else "programme.ix.offer.breakfast"
    return QUESTION["n_goal"] if slot == "goal" and draft.get("domain") == "nutrition" else QUESTION[slot]


# ---- R-170 (Javad 2026-12-10): conversation economy - ONE question per topic, the open parts only; the next programme starts from the previous one ----------
CORE_SLOTS = ("days", "minutes", "time", "limit")  # the session topic: how often, how long, when, any pain / limit
_COMPLAINT = re.compile(r"(?:باید\s*(?:می\s*[‌ ]?)?دون|قبلا(?:ً)?\s*(?:که\s*)?گفتم|گفتم\s*که|یادت\s*(?:نیست|رفته)|دوباره\s*(?:می\s*[‌ ]?)?پرس|\byou\s+should\s+know\b|\bi\s+(?:already\s+)?(?:told|said)\b|\balready\s+told\b|\bagain\s*\?|مجددا\s*تسأل|قلت\s*لك)", re.I)


def _open_core(draft: dict) -> list:
    """The session-topic slots that are still open AND worth asking (the slot table's own conditions), in table order."""
    a = draft.get("a") or {}
    out = []
    for slot in EXERCISE_TABLE:
        if slot.key in CORE_SLOTS and slot.key not in a:
            try:
                worth = bool(slot.when(a))
            except Exception:  # noqa: BLE001
                worth = True
            if worth:
                out.append(slot.key)
    return out


def _core_question(core: list, lang: str) -> str:
    from backend.app.services.i8 import energy_intake as ei

    items = [sedi_copy.t(f"programme.ix.core.item.{k}", lang) for k in core]
    example = [sedi_copy.t(f"programme.ix.core.example.{k}", lang) for k in core if k != "limit"]
    hint = sedi_copy.t("programme.ix.core.limit_hint", lang) if "limit" in core else ""
    return sedi_copy.t("programme.ix.core", lang, items=ei._join(items, lang), example=("، " if lang in ("fa", "ar") else ", ").join(example), hint=hint)


def _limit_none(text: str) -> bool:
    """«مشکلی ندارم» inside a longer answer: a clause WITHOUT a number that says there is nothing (by meaning) and names no pain."""
    for clause in _CLAUSES.split(str(text or "")):
        c = " ".join(clause.split())
        if len(c) >= 2 and not re.search(r"\d", c.translate(_DIGITS)) and not _has_pain(c) and (am.nothing(c) or _NONE.match(c.lower())):
            return True
    return False


def _answer_core(db: Any, user_id: int, draft: dict, text: str, lang: str) -> Optional[str]:
    """R-170: ONE reply may carry days, minutes, time and the pain / limit answer: every part is read (the strict extractors), the still-open parts are asked next."""
    a = draft.setdefault("a", {})
    core = [k for k in (draft.get("core") or []) if k not in a] or _open_core(draft)
    before = repr(sorted((k, repr(v)) for k, v in a.items()))
    _absorb(text, a)
    if "limit" in core and "limit" not in a and _limit_none(text):
        a["limit"] = False
    bare = re.fullmatch(r"\W*(\d{1,3})\W*", " ".join(text.split()).translate(_DIGITS))
    if bare:  # a bare number answers the one numeric part that is open («۳۰» = minutes, «۵» = days)
        n = int(bare.group(1))
        if "minutes" in core and "minutes" not in a and (n >= 8 or "days" not in core) and 5 <= n <= 600:
            a["minutes"] = n
        elif "days" in core and "days" not in a and 1 <= n <= 7:
            a["days"] = n
    if repr(sorted((k, repr(v)) for k, v in a.items())) != before:
        draft["tries"] = {}
        _why("CORE_CONTINUE")
        return _ask(db, user_id, draft, lang)
    tries = dict(draft.get("tries") or {})
    tries["core"] = int(tries.get("core", 0)) + 1
    draft["tries"] = tries
    if tries["core"] == 1:
        _write(db, user_id, draft)
        return sedi_copy.t("programme.ix.reask", lang, question=_core_question(core, lang))
    _clear(db, user_id)  # asked twice and still no answer: Sedi does not interrogate - the normal conversation goes on
    return None


_DISLIKE = re.compile(r"(?:\bdislike|\bdon['’]?t\s+like|\bdo\s+not\s+like|\bhate\b|\bcan['’]?t\s+(?:eat|stand)|\bavoid\b|دوست\s*ندارم|نمی\s*[‌ ]?خورم|نمیخورم|متنفرم|بدم\s+می\s*[‌ ]?آید|بدم\s+میاد|لا\s+أحب|لا\s+احب|لا\s+آكل|لا\s+اكل|أكره|اكره)", re.I)


_FOOD_CLAUSES = re.compile(r"[,،;.؛]|\bbut\b|\band\b|ولی|اما|ولكن|لكن|\sو\s", re.I)


def _answer_foodlimits(db: Any, user_id: int, draft: dict, text: str, lang: str) -> Optional[str]:
    """R-170: «any food allergy, or a food you dislike?» is ONE question: an allergen is recorded as the allergy (and avoided), «none» answers both, a named
    disliked food is avoided and the allergy question follows alone."""
    from backend.app.services.i8 import energy_intake as ei
    from backend.app.services.i8 import food_energy as fe

    a = draft.setdefault("a", {})
    parts = [c for c in _FOOD_CLAUSES.split(text) if c and c.strip()]
    dislike_text = " ".join(c for c in parts if _DISLIKE.search(c))
    allergy_text = " ".join(c for c in parts if not _DISLIKE.search(c)) if dislike_text else text  # «no allergies, but I dislike fish»: each part answers its own question
    allergy = ei.parse_allergies(allergy_text) if allergy_text.strip() else None
    named = [r["food"] for r in fe.find(dislike_text or text)]
    disliked = bool(named) and bool(dislike_text)
    if allergy == "none":
        ei._record(db, int(user_id), "allergies", "none", lang)
        a["allergies"], a["avoid"], a["avoid_text"] = True, (named if disliked else []), (" ".join(text.split())[:120] if disliked else "")
    elif allergy:
        ei._record(db, int(user_id), "allergies", allergy, lang)
        a["allergies"], a["avoid"], a["avoid_text"] = True, named, allergy[:120]
    elif named and not _limit_none(text):
        a["avoid"], a["avoid_text"] = named, " ".join(text.split())[:120]  # disliked, not (yet) an allergy: the allergy question follows alone
    elif _limit_none(text):
        ei._record(db, int(user_id), "allergies", "none", lang)
        a["allergies"], a["avoid"], a["avoid_text"] = True, [], ""
    else:
        tries = dict(draft.get("tries") or {})
        tries["foodlimits"] = int(tries.get("foodlimits", 0)) + 1
        draft["tries"] = tries
        if tries["foodlimits"] == 1:
            _write(db, user_id, draft)
            return sedi_copy.t("programme.ix.reask", lang, question=_q("programme.ix.foodlimits", lang))
        _clear(db, user_id)
        return None
    draft["tries"] = {}
    return _ask(db, user_id, draft, lang)


def _previous_params(db: Any, user_id: int) -> Optional[dict]:
    """What the user's newest daily home programme looked like (deleted ones count: «replace the old one» means «like it, but ...») and how it felt."""
    try:
        from backend.app.services.i8 import programmes as pg

        rows = [p for p in pg._items(db, int(user_id)) if p.get("domain") == "exercise" and p.get("kind") in ("home", "other") and p.get("items")]
        if not rows:
            return None
        rows.sort(key=lambda p: str(p.get("deleted_at") or p.get("created_at") or ""), reverse=True)
        p = rows[0]
        items = [i for i in p["items"] if isinstance(i, dict)]
        days = {int(d) for d in (items[0].get("days") or []) if str(d).isdigit()} if items else set()
        minutes = sum(int(i.get("minutes") or 0) for i in items)
        time = next((i["time"] for i in items if i.get("time")), None)
        hard = [f for f in (p.get("feedback") or [])[-8:] if f.get("rating") in ("hard", "pain", "unsuitable")]
        return {"minutes": minutes if 10 <= minutes <= 180 else None, "time": time if re.fullmatch(r"\d{2}:\d{2}", str(time or "")) else None,
                "days": len(days) if 1 <= len(days) <= 7 else None, "gentle": bool(hard)}
    except Exception:  # noqa: BLE001
        logger.info("programme_previous_failed")
        return None


def _apply_previous(db: Any, user_id: int, draft: dict, lang: str) -> str:
    """R-170: once the kind is a daily home session, the previous one's minutes / time / days are the defaults (never asked again; what the user says beats them)
    and a programme that felt hard or painful starts gentler. Returns the ONE sentence that says so ('' when nothing was used)."""
    a = draft.setdefault("a", {})
    if draft.get("domain") != "exercise" or draft.get("prev_done") or a.get("kind") not in ("home", "other"):
        return ""
    draft["prev_done"] = True
    prev = _previous_params(db, user_id)
    if not prev:
        return ""
    facts, used = [], []
    for key in ("minutes", "time", "days"):
        if key not in a and prev.get(key):
            a[key] = prev[key]
            used.append(key)
            facts.append(sedi_copy.t(f"programme.ix.previous.fact.{key}", lang, value=_digits(str(prev[key]), lang)))
    if prev.get("gentle"):
        a["gentle_prev"] = True
        facts.append(sedi_copy.t("programme.ix.previous.fact.gentle", lang))
    if used:
        a["prev"] = used
    if not facts:
        return ""
    from backend.app.services.i8 import energy_intake as ei

    return sedi_copy.t("programme.ix.known.previous", lang, facts=ei._join(facts, lang)) + "\n\n"


def _ask(db: Any, user_id: int, draft: dict, lang: str, *, prefix: str = "") -> Optional[str]:
    """The next question (or the proposal when everything is known); stores what Sedi now waits for."""
    slot = _next_slot(draft)
    previous = _apply_previous(db, user_id, draft, lang)  # R-170: the next programme starts FROM the previous one (minutes, time, days, how it felt)
    if previous:
        prefix, slot = prefix + previous, _next_slot(draft)
    if slot is None:
        return _propose(db, user_id, draft, lang, prefix=prefix)
    if draft.get("domain") == "exercise" and slot in CORE_SLOTS:  # R-170: days / minutes / time / pain are ONE topic = ONE question (the open ones only)
        core = _open_core(draft)
        if len(core) >= 2:
            draft["await"], draft["core"] = "core", core
            _write(db, user_id, draft)
            return prefix + _core_question(core, lang)
    if slot == "energy":
        from backend.app.services.i8 import energy_intake as ei
        from backend.app.services.i8 import today as td

        energy = (td.today_state(db, int(user_id), lang) or {}).get("energy")
        if isinstance(energy, dict) and energy.get("state") == "ok" and energy.get("low") and energy.get("high"):
            stale = None if (draft.get("a") or {}).get("weight_checked") else ei.stale_weight(db, user_id)
            if stale:  # R-170 am.1: weight is a care fact - the last one Sedi knows is old: confirm it ONCE (the answer feeds the plan and the history)
                draft.setdefault("a", {})["weight_checked"] = True
                draft["await"], draft["refresh"] = "energy", True
                _write(db, user_id, draft)
                return prefix + ei.weight_again_question(stale[0], stale[1], lang)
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
        if draft.get("domain") == "nutrition" and "avoid" not in (draft.get("a") or {}):  # R-170: allergies + disliked foods are ONE topic = ONE question
            draft["await"] = "foodlimits"
            _write(db, user_id, draft)
            return prefix + _q("programme.ix.foodlimits", lang)
    draft["await"] = slot
    _write(db, user_id, draft)
    return prefix + _q(_qkey(draft, slot), lang)


def _suggested_name(domain: str, lang: str) -> str:
    return sedi_copy.t(f"programme.name.{domain}", lang)


def _why_block(a: dict, kind: str, lang: str) -> str:
    """R-163: the «why» paragraph of a home session - the job's sentence, each sore area's sentence and the daily-movement benefit; '' when nothing applies."""
    if kind != "home":
        return ""
    from backend.app.services.i8 import programme_job as pj

    areas = _areas_in(str(a.get("limit_text") or "")) if a.get("limit") else set()
    job = a.get("job") if a.get("job") in pj.JOB_MOVES and not _wished_focus(a) else None
    keys = pj.why_keys(job, areas)
    if not keys:
        return ""
    return sedi_copy.t(keys[0], lang) + chr(10) * 2  # R-164: ONE line of «why» (the job's, else the first sore area's); the long explanation is one question away


def _meal_note(a: dict, lang: str) -> str:
    """R-163: what the user needs to know about a meal suggestion - what it is (breakfast only / matched to training), the supplement, a simple plan."""
    parts = []
    if a.get("mode") == "breakfast":
        parts.append(sedi_copy.t("programme.ix.note.breakfast", lang))
    elif a.get("mode") == "training" and int(a.get("train_kcal") or 0) >= 100:
        parts.append(sedi_copy.t("programme.ix.note.train", lang, kcal=_digits(str(int(round(int(a["train_kcal"]), -1))), lang)))
        if a.get("protein") == "yes":
            parts.append(sedi_copy.t("programme.ix.note.supplement", lang))
    from backend.app.services.i8 import programme_meals as pm

    if a.get("mode") != "breakfast" and pm.is_simple(a):
        parts.append(sedi_copy.t("programme.ix.note.motivation" if a.get("motivation") == "low" else "programme.ix.note.simple", lang))
    return (chr(10) * 2).join(parts) + (chr(10) * 2 if parts else "")


def _propose(db: Any, user_id: int, draft: dict, lang: str, *, prefix: str = "") -> Optional[str]:
    from backend.app.services.i8 import today as td

    domain, a = draft["domain"], draft.get("a") or {}
    note, why = "", ""
    if domain == "exercise":
        kind, items, gentle = build_exercise(a, lang)
        if not items:
            _clear(db, user_id)
            return None
        why = _why_block(a, kind, lang)  # R-163: why these moves suit the user's work and sore areas, and why daily movement helps
        if a.get("clearance") == "no":
            note = sedi_copy.t("programme.ix.note.clearance", lang)
        elif a.get("limit") or a.get("goal") == "rehab":
            note = sedi_copy.t("programme.ix.note.limit", lang)
        elif gentle:
            note = sedi_copy.t("programme.ix.note.age", lang)
        else:
            note = ""
    else:
        energy = (td.today_state(db, int(user_id), lang) or {}).get("energy") or {}
        if not (isinstance(energy, dict) and energy.get("low") and energy.get("high")):
            return None
        kind, items = build_nutrition(db, user_id, a, lang, energy)
        if not items:
            _clear(db, user_id)
            return None
        note = _meal_note(a, lang)
    if domain == "exercise" and why:
        note = why + note
    name = _suggested_name(domain, lang)
    bundle = draft.get("bundle") or {}
    if domain == "nutrition" and bundle.get("title"):
        name = sedi_copy.t("programme.bundle.nutrition.name", lang, title=bundle["title"])  # the nutrition part carries the merged plan's name
    draft["proposal"] = {"kind": kind, "items": items, "name": name, "note": note.strip()}
    if domain == "nutrition" and a.get("mode") == "breakfast":
        draft["proposal"]["name"] = name = sedi_copy.t("programme.name.breakfast", lang)
    draft["await"] = "name"
    _write(db, user_id, draft)
    return prefix + sedi_copy.t(f"programme.ix.propose.{domain}", lang, lines=_proposal_lines(domain, items, lang), note=note, name=draft["proposal"]["name"])


def _create(db: Any, user_id: int, draft: dict, name: str, lang: str) -> Optional[str]:
    from backend.app.services.i8 import programme_reminders as pr
    from backend.app.services.i8 import programmes as pg

    domain, proposal = draft["domain"], draft["proposal"]
    try:
        bundle = draft.get("bundle") or {}
        programme = pg.create_programme(db, user_id, domain=domain, kind=proposal["kind"], title=name, items=proposal["items"], source="chat",
                                        note=proposal.get("note") or None, group=bundle.get("group"))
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
    except Exception as exc:  # noqa: BLE001
        from backend.app.services.i6.consent_service import ConsentDenied

        if isinstance(exc, ConsentDenied):  # R-166: memory is off - say so kindly and offer to switch it on; the draft stays so «بگو دوباره» continues
            return _q("programme.ix.consent_off", lang)
        raise
    reminders = pr.sync(db, user_id, programme, lang)
    old_id = draft.get("replaces")
    if old_id and old_id != programme["id"]:  # R-168: the programme the user asked to CHANGE gives way to its new version (soft delete - history stays, «برگردانش» restores)
        try:
            pg.delete(db, int(user_id), str(old_id), lang=lang)
        except Exception:  # noqa: BLE001
            logger.info("programme_replaces_failed")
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
    saved = sedi_copy.t("programme.ix.saved", lang, name=name,
                        reminders=sedi_copy.t("programme.ix.saved.reminders.exercise" if domain == "exercise" else "programme.ix.saved.reminders", lang) if reminders else "")
    bundle = draft.get("bundle") or {}
    if domain == "exercise" and bundle.get("group") and not bundle.get("title"):
        # R-162: the merged plan - the exercise part is saved, now its nutrition part is built the same way (same group, name derived from this one)
        try:
            nxt = {"domain": "nutrition", "a": {}, "tries": {}, "bundle": {"group": bundle["group"], "title": name}}
            known = _prefill(db, user_id, nxt, lang)
            nxt["await"] = _next_slot(nxt) or "goal"
            _write(db, user_id, nxt)
            ask = _ask(db, user_id, nxt, lang, prefix=known)
            if ask:
                return saved + "\n\n" + sedi_copy.t("programme.ix.bundle.next", lang) + "\n\n" + ask
        except Exception:  # noqa: BLE001 - the exercise part exists; the nutrition part can be asked for again in chat
            logger.info("programme_bundle_next_failed")
    if domain == "exercise" and not bundle.get("group") and not bundle.get("title"):
        offer = _meal_offer(db, user_id, draft, programme, lang)  # R-163: a breakfast beside the light daily exercise / a plan matched to professional training
        if offer:
            return saved + BUBBLE_BREAK + offer  # D-763 item 9: the offer is its OWN bubble in the app (older apps show an invisible line)
    _clear(db, user_id)
    return saved


def _meal_offer(db: Any, user_id: int, draft: dict, programme: dict, lang: str) -> Optional[str]:
    """R-163: after an exercise programme is saved, ONE offer (breakfast only for a light daily programme; a plan matched to the training for a professional one).
    The nutrition draft carries the training's burn / days / time; a refusal or any failure leaves the saved exercise programme untouched (fail-open)."""
    try:
        from backend.app.services.i8 import programme_meals as pm
        from backend.app.services.i8 import programmes as pg

        a = draft.get("a") or {}
        load = pm.training_load(pg.view(db, int(user_id), programme, lang=lang).get("items") or [])
        mode = "training" if pm.is_professional(a) else "breakfast"
        nxt = {"domain": "nutrition", "a": {"mode": mode, "train_kcal": load["kcal"], "train_days": load["days"], "train_minutes": load["minutes"], "train_time": load["time"]},
               "tries": {}}
        if mode == "breakfast":
            nxt["a"]["goal"] = "maintain"
        _prefill(db, user_id, nxt, lang)
        nxt["await"] = "offer_ok"
        _write(db, user_id, nxt)
        return _q("programme.ix.offer.train" if mode == "training" else "programme.ix.offer.breakfast", lang)
    except Exception:  # noqa: BLE001
        logger.info("programme_meal_offer_failed")
        return None


def _clean_name(text: str) -> Optional[str]:
    t = " ".join(str(text or "").split()).strip("«»\"' ")
    if not t or _NAME_BAD.search(t) or len(t) > 60 or am.looks_like_command(t):
        return None  # R-164: «ذخیره کن» / «همین خوبه» is an answer, never a programme name
    return t


def _answer(db: Any, user_id: int, draft: dict, text: str, lang: str) -> Optional[str]:
    """Bind the user's reply to the slot Sedi waits for; the next question, the proposal or the saved programme. None = not an answer (normal chat)."""
    from backend.app.services.i8 import energy_intake as ei

    slot, a = draft.get("await"), draft.setdefault("a", {})
    if slot == "scope" or draft.get("domain") == "fitness":
        return _answer_scope(db, user_id, draft, text, lang)
    if slot not in ("name", "kind", "own", "offer_ok") and _COMPLAINT.search(fold(text)):  # R-170: «you should know that» is answered at once and kindly, then only the missing part is asked
        return _q("programme.ix.complaint", lang) + "\n\n" + (_ask(db, user_id, draft, lang) or "")
    if slot == "name":
        revised = draft.get("domain") == "exercise" and _revise_time(text, a)  # R-164: a clock time at the proposal changes the time even if the sentence also has an agreeing verb («بگذار»)
        yn = None if revised else am.yes_no(text)
        absorbed = False
        if yn and draft.get("domain") == "exercise" and not revised:
            probe = copy.deepcopy(a)  # Codex P2: «I have knee pain, please adjust» agrees AND discloses - absorb the new fact before saving
            absorbed = bool(_absorb(text, probe)) and probe != a
            yn = None if absorbed else yn  # R-164: «ذخیره کن», «همین خوبه», «اوکی» agree; «نه», «نمی‌خواهم» refuse - by meaning, never saved as a name
        if yn is False:
            return _q("programme.ix.name.ask", lang)
        if yn is None and draft.get("domain") == "exercise" and (revised or ((len(text.split()) > 3 or absorbed) and _absorb(text, a))):
            draft.pop("proposal", None)  # D-731: «و من احتمالاً دیسک کمر دارم» after the proposal changes the programme, it is not a name
            _why("PROPOSAL_REVISED")
            return _ask(db, user_id, draft, lang, prefix=sedi_copy.t("programme.ix.revised", lang) + chr(10) * 2)  # Codex P2: a newly applicable slot (clearance) is asked before the next proposal
        name = draft["proposal"]["name"] if yn else _clean_name(text)
        return _create(db, user_id, draft, name, lang) if name else None
    if slot == "energy":
        refresh = bool(draft.pop("refresh", False))  # R-170 am.1: the answer to «the last weight you told me was ... how much now?»
        reply = ei.handle(db, int(user_id), text, lang)
        if not reply:
            if refresh:  # «the same», «I don't know»: the known weight stands
                a["energy"] = True
                return _ask(db, user_id, draft, lang)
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
        if _TELL_ME.search(fold(text)):
            return _ask(db, user_id, draft, lang)  # D-731: «what should I tell you?» is answered by Sedi's own next question
        return None  # a question of the user's own is not the answer: the normal conversation answers it, the interview waits
    if slot == "core":
        return _answer_core(db, user_id, draft, text, lang)
    if slot == "foodlimits":
        return _answer_foodlimits(db, user_id, draft, text, lang)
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
    elif slot == "job":  # R-163: any plain answer is accepted; a known group fits the session, anything else keeps the generic one
        from backend.app.services.i8 import programme_job as pj

        got = pj.parse_job(text)
        if got:
            a["job"], value = got[0], True
            if got[1]:
                _remember_job(db, user_id, got[1])
    elif slot == "offer_ok":  # R-163: «do you want the suggested breakfast / the plan matched to your training?»
        yn = am.yes_no(text, topic=_OFFER_TOPIC)  # R-164: «صبحانه خوب و مقوی» names the offered thing = yes; an unclear answer is asked once more, never read as «no»
        if yn is None and len(text.split()) > 4:  # R-168: a long reply that is neither yes nor no (and names nothing offered) is a NEW message - drop the offer, let the conversation flow
            _clear(db, user_id)
            return None
        if yn is False:
            _clear(db, user_id)
            return _q("programme.ix.offer.declined", lang)
        if yn:
            a["offer_ok"], value = True, True
    elif slot == "protein":
        from backend.app.services.i8 import programme_meals as pm

        value = pm.parse_protein(text)
        if value:
            a["protein"] = value
            _remember_protein(db, user_id, text, value)
    elif slot == "ability":
        from backend.app.services.i8 import programme_meals as pm

        value = pm.parse_ability(text)
        if value:
            a["ability"] = value
    elif slot == "motivation":
        from backend.app.services.i8 import programme_meals as pm

        value = pm.parse_motivation(text)
        if value:
            a["motivation"] = value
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
    elif slot == "clearance":
        yn = am.yes_no(text)
        if _NEEDLESS.search(am.norm(text)):
            yn = True  # R-164: «نیازی به تأیید پزشک نیست» - the user says no approval is needed: the load is not clamped, the limit's own gentle note stays
        if yn is None and re.search(r"(?:نمی\s*[‌ ]?دانم|نرفتم|نپرسیدم|\bdon'?t\s+know|\bnot\s+sure|لا\s*أعرف|لم\s*أسأل)", text, re.I):
            yn = False
        if yn is not None:
            a["clearance"], value = ("yes" if yn else "no"), True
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
    progressed = False
    if slot not in _NO_EXTRAS_FROM and a.get("kind") != "own":
        if draft["domain"] == "exercise":
            progressed = _absorb(text, a, skip=(slot,))
        else:
            progressed = bool(eng.extract_extra(text, a, NUTRITION_EXTRACTORS, skip=(slot,)))
    if slot == "kind" and not value and not a.get("kind") and draft["domain"] == "exercise" and (a.get("focus") or a.get("goal")):
        a["kind"], value = "home", True  # «تقویت کمر و پا» names no place: a home session is the default
    if slot == "kind" and not a.get("kind") and progressed and draft["domain"] == "exercise":
        a["kind"], value = "home", True  # R-162 pilot: the reply gave other facts («daily» = every day) but no place: a home session, never the same question again
    if (value or progressed) and _next_slot(draft) == slot and not value:
        progressed = False  # the engine would ask the SAME question word for word: that is a re-ask (below), not progress
        _write(db, user_id, draft)  # what the reply did give stays in the draft
    if value or progressed:
        draft["tries"] = {}
        _why("CONTINUE:" + str(slot))
        return _ask(db, user_id, draft, lang)
    tries = dict(draft.get("tries") or {})
    tries[slot] = int(tries.get(slot, 0)) + 1
    draft["tries"] = tries
    if tries[slot] == 1:
        _write(db, user_id, draft)
        return sedi_copy.t("programme.ix.reask", lang, question=_q(_qkey(draft, slot), lang))
    _clear(db, user_id)  # asked twice and still no answer: Sedi does not interrogate - the normal conversation goes on
    return None


def _begin(db: Any, user_id: int, domain: str, text: str, lang: str, bundle: Optional[dict] = None) -> Optional[str]:
    """A fresh interview of one domain (a half-done one is replaced, never mixed); ``bundle`` ties the programme to a merged fitness plan (R-162)."""
    draft = {"domain": domain, "a": {}, "tries": {}}
    if bundle:
        draft["bundle"] = bundle
    known = _prefill(db, user_id, draft, lang)
    if domain == "exercise":
        _absorb(text, draft["a"])
    else:
        eng.extract_extra(text, draft["a"], NUTRITION_EXTRACTORS)
    if domain == "exercise":
        kind = parse_kind(text)
        if kind:  # a wish that already names the kind («برنامهٔ باشگاه») needs no «which kind» question
            draft["a"]["kind"] = kind[0]
            if kind[1]:
                draft["a"]["activity"] = kind[1]
    draft["await"] = _next_slot(draft) or ("kind" if domain == "exercise" else "goal")
    _write(db, user_id, draft)  # raises without memory consent: then there is no store for the programme either -> normal chat
    return _ask(db, user_id, draft, lang, prefix=known)


def _answer_scope(db: Any, user_id: int, draft: dict, text: str, lang: str) -> Optional[str]:
    """R-162: the answer to «which programme?» - nutrition, exercise (simple or professional is asked next) or BOTH merged into one plan."""
    f = fold(text)
    both = bool(_SCOPE_BOTH.search(f))
    nu, ex = bool(_SCOPE_NUTRITION.search(f)), bool(_SCOPE_EXERCISE.search(f))
    if both or (nu and ex):
        return _begin(db, user_id, "exercise", text, lang, bundle={"group": uuid.uuid4().hex[:12], "title": None})
    if nu:
        return _begin(db, user_id, "nutrition", text, lang)
    if ex:
        return _begin(db, user_id, "exercise", text, lang)
    tries = draft.setdefault("tries", {})
    tries["scope"] = int(tries.get("scope", 0)) + 1
    if tries["scope"] > 2:
        _clear(db, user_id)
        return None
    _write(db, user_id, draft)
    return _q("programme.ix.scope", lang)


def handle(db: Any, user_id: Optional[int], text: str, lang: str) -> Optional[str]:
    """Sedi's next interview turn, or None (not an interview turn / unclear / error / no memory consent): the normal answer then runs."""
    try:
        if db is None or not user_id or not text or not text.strip():
            return None
        text = " ".join(text.split())
        lang = lang if lang in ("fa", "ar", "en") else "fa"
        draft = _read(db, user_id)
        domain = start_domain(text)
        if domain and draft and draft.get("await") and draft.get("domain") == domain:
            domain = None  # D-731: the same wish while the interview is open CONTINUES it (never restarts, never asks again what it already has)
            _why("SAME_WISH_CONTINUES")
        if domain == "fitness":  # R-162: the Fitness box's wish - first ask which programme (nutrition / exercise / both merged)
            draft = {"domain": "fitness", "a": {}, "tries": {}, "await": "scope"}
            _write(db, user_id, draft)
            return _q("programme.ix.scope", lang)
        if domain:  # a fresh request of ANOTHER kind starts a fresh interview (a half-done one is replaced, never mixed)
            if domain == "both":
                return _begin(db, user_id, "exercise", text, lang, bundle={"group": uuid.uuid4().hex[:12], "title": None})
            return _begin(db, user_id, domain, text, lang)
        if not draft or not draft.get("await"):
            return None
        if not (_asked(_previous_reply(db, user_id)) or _on_topic(text)):
            _why("DROP_OFF_TOPIC")
            return None  # not our question and not about the programme: the message belongs to another conversation (the draft waits)
        if draft.get("domain") == "exercise" and _RECOVERED.search(fold(text)):
            _record_recovery(db, user_id, lang, text)
        return _answer(db, user_id, draft, text, lang)
    except Exception:  # noqa: BLE001 - never break the chat
        logger.info("programme_interview_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
