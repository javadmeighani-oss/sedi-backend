"""R-171 W1: women's care for ages 40+ (fa / ar / en) - menopause, bone health, breast and cervical screening, pelvic floor, and a short list of
red-flag signs that are sent to a doctor quickly (never an «emergency» line for routine talk, R-155).

Owner of the chat route only; it reuses the existing owners instead of making new ones:
  profile sex / age   -> ``today._profile``                      (UserProfileCore; the route is silent unless the user is a woman of 40 or more)
  facts               -> I6 ``medical.imaging_reports`` (what a confirmed document printed) + ``medical.screening_history`` (what the user said)
  open question       -> I6 ``preferences.womens_care_draft``    (machine state, 24 h, consent-gated like the programme draft)
  reminder            -> gate2 ``create_event``                  (only after the user says yes)
Deterministic, no model call, no hormone / drug advice, fail-open (any error = ``None`` and the normal conversation continues).
The screening intervals below are Sedi's defaults for a first version and wait for a clinical review (DEBT-R171-W1-1); they are a table, not code."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8 import answer_meaning as am

logger = logging.getLogger(__name__)

DRAFT_DOMAIN, DRAFT_KEY = "preferences", "womens_care_draft"
HISTORY_DOMAIN, HISTORY_KEY = "medical", "screening_history"
IDLE = timedelta(hours=24)
MIN_AGE = 40

# test -> (first age, last age, usual interval in months). Pending clinical review (DEBT-R171-W1-1).
SCREENING: dict[str, tuple[int, int, int]] = {
    "mammography": (40, 74, 24),
    "pap": (21, 65, 36),
    "bone_density": (65, 120, 24),
}
TESTS = tuple(SCREENING)

_f = am._f


def _rx(*parts: str) -> re.Pattern:
    return re.compile(_f("|".join(parts)), re.I)


# ---- topics (matched on the folded text: ي->ی, ك->ک, ة->ه, أ/إ/آ->ا, digits -> latin) ------------------------------------------------------------
_TOPICS: tuple[tuple[str, re.Pattern], ...] = (
    ("overview", _rx(r"چکاپ زنان", r"غربالگری.{0,12}(?:زنان|خانم|بالای ?40)", r"(?:زنان|خانم)ها?.{0,20}(?:بالای ?40|چهل).{0,25}(?:آزمایش|چکاپ|غربالگری|پیگیری)",
                     r"(?:women'?s|female) (?:health )?(?:check ?-?up|screening)", r"screening.{0,20}women", r"checks? .{0,15}women over 40", r"فحوصات (?:للمراه|للنساء)", r"فحص (?:شامل )?للنساء")),
    ("menopause", _rx(r"یایسگی", r"یایسه", r"گرگرفتگی", r"menopaus\w*", r"hot (?:flush|flash)\w*", r"night sweats", r"سن الیاس", r"انقطاع الطمث", r"الهبات الساخنه", r"هبات ساخنه")),
    ("bone", _rx(r"پوکی استخوان", r"تراکم استخوان", r"ضعف استخوان", r"osteopor\w*", r"osteopen\w*", r"bone (?:density|loss|health)", r"dexa\b", r"هشاشه العظام", r"کثافه العظام")),
    ("breast", _rx(r"ماموگرافی", r"ماموغرافی", r"سرطان (?:سینه|پستان)", r"(?:معاینه|خودآزمایی|خودمعاینه) (?:سینه|پستان)", r"mammogra\w*", r"breast (?:cancer|screening|check|exam)\w*", r"سرطان الثدی", r"فحص الثدی", r"تصویر الثدی", r"تصویر الشعاعی للثدی", r"للثدی")),
    ("cervical", _rx(r"پاپ ?اسمیر", r"تست hpv", r"آزمایش hpv", r"سرطان دهانه رحم", r"pap (?:smear|test)", r"cervical (?:cancer|screening)", r"\bhpv (?:test|screening)", r"مسحه عنق الرحم", r"سرطان عنق الرحم")),
    ("pelvic", _rx(r"بی ?اختیاری ادرار", r"سلس ادرار", r"نشت ادرار", r"ادرار.{0,15}نشت", r"نشت.{0,12}ادرار", r"کف لگن", r"(?:تمرین|ورزش) کگل", r"pelvic floor", r"urinary incontinence", r"\bkegels?\b", r"leak(?:ing|s)? (?:urine|pee)", r"سلس البول", r"قاع الحوض", r"تسرب البول")),
)
_OTHER = re.compile(_f(r"(?<!\w)(?:مادرم|مادر من|مادربزرگ|خواهرم|همسرم|زنم|دوستم|دخترم|عمه ?ام|خاله ?ام|همکارم|my (?:mother|mom|mum|sister|wife|friend|daughter|aunt|colleague)|امی|اختی|زوجتی|صدیقتی|ابنتی)(?!\w)"), re.I)

# ---- red flags: a woman's own words, a sign + the body area close to it ---------------------------------------------------------------------------
_POST = r"(?:بعد از? یایسگی|یایسه(?: شده ?ام| هستم)?|after menopause|post ?-?menopaus\w*|بعد (?:من )?(?:انقطاع الطمث|سن الیاس)|بعد سن الیاس)"
_BLEED = r"(?:خونریزی|لکه ?بینی|bleeding|spotting|نزیف|نزف)"
_NIPPLE = r"(?:پستان|نوک سینه|breast|nipple|الثدی|ثدی|حلمه)"
_LUMP = r"(?:توده|گلوله|غده|سفتی|برجستگی|فرورفتگی|ترشح|خونریزی|lump|mass|discharge|dimpl\w*|bleeding|کتله|افراز|انخماص)"
_PAIN = r"(?:درد (?:شدید|ناگهانی)|شدید|ناگهانی|severe|sudden|شدید|مفاجئ)"
_AREA = r"(?:لگن|زیر شکم|پایین شکم|pelvi\w*|lower (?:abdom\w*|belly|tummy)|الحوض|اسفل البطن)"
_FLAGS: tuple[tuple[str, re.Pattern], ...] = (
    ("bleeding", _rx(_POST + r".{0,45}" + _BLEED, _BLEED + r".{0,45}" + _POST)),
    ("breast", _rx(_NIPPLE + r".{0,35}" + _LUMP, _LUMP + r".{0,35}" + _NIPPLE, r"(?:توده|گلوله|سفتی|lump).{0,20}سینه", r"سینه.{0,20}(?:توده|گلوله|lump)")),
    ("pelvic", _rx(_PAIN + r".{0,30}" + _AREA, _AREA + r".{0,30}" + _PAIN)),
)


def _norm(text: str) -> str:
    return am.norm(text)


# ---- the user (woman, 40+) -----------------------------------------------------------------------------------------------------------------------
def _profile(db: Any, user_id: int) -> dict:
    from backend.app.services.i8 import today as td

    return td._profile(db, int(user_id), td._local_today(db, int(user_id), None))


def _eligible(prof: dict, *, red_flag: bool = False) -> bool:
    if prof.get("sex") != "female":
        return False
    age = prof.get("age")
    if red_flag:
        return age is None or age >= 18
    return isinstance(age, int) and age >= MIN_AGE


# ---- facts ---------------------------------------------------------------------------------------------------------------------------------------
def _facts(db: Any, user_id: int, domain: str) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=domain):
            raw = row.value_json
            try:
                val = json.loads(raw) if isinstance(raw, str) else raw
            except (TypeError, ValueError):
                val = raw
            out[str(row.key)] = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        logger.info("womens_care_facts_read_failed")
    return out


_HIST_ITEM = re.compile(r"\b(mammography|pap|bone_density)\s+(never|unsure|\d{4})\b")
_IMG_ITEM = re.compile(r"\b(mammography|bone_density)\s*\[(\d{4})-\d{2}-\d{2}\]")


def history(db: Any, user_id: int) -> dict[str, str]:
    """test -> 'never' | 'unsure' | 'YYYY': what the user said, replaced by a newer year printed in her confirmed documents."""
    out: dict[str, str] = {}
    said = _facts(db, user_id, HISTORY_DOMAIN).get(HISTORY_KEY, "")
    for test, val in _HIST_ITEM.findall(said):
        out[test] = val
    for test, year in _IMG_ITEM.findall(_facts(db, user_id, "medical").get("imaging_reports", "")):
        cur = out.get(test)
        if cur is None or not cur.isdigit() or int(year) > int(cur):
            out[test] = year
    return out


def _write_history(db: Any, user_id: int, hist: dict[str, str]) -> bool:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        line = "; ".join(f"{t} {hist[t]}" for t in TESTS if t in hist)
        write_fact(db, int(user_id), HISTORY_DOMAIN, HISTORY_KEY, line, source="chat", sensitivity_class="high", commit=True)
        return True
    except Exception:  # noqa: BLE001
        logger.info("womens_care_history_write_failed")
        return False


# ---- the screening state --------------------------------------------------------------------------------------------------------------------------
def eligible_tests(age: int) -> list[str]:
    return [t for t in TESTS if SCREENING[t][0] <= age <= SCREENING[t][1]]


def state_of(test: str, hist: dict[str, str], today: datetime) -> str:
    """'ok' | 'due' | 'never' | 'unsure' | 'unknown' (nothing recorded)."""
    val = hist.get(test)
    if val is None:
        return "unknown"
    if val in ("never", "unsure"):
        return val
    months = max(0, (today.year - int(val)) * 12 + today.month - 6)  # a year without a month = the middle of that year
    return "due" if months >= SCREENING[test][2] else "ok"


# ---- reading the user's words ----------------------------------------------------------------------------------------------------------------------
_NUM_WORDS = {"یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
              "ten": 10, "سنتین": 2, "سنتان": 2, "عامین": 2}
_NEVER = re.compile(_f(r"هرگز|تا حالا نکرد|تاحالا نکرد|نکرده ?ام|انجام ندادم|نداده ?ام|\bnever\b|haven'?t|have not|لم (?:اجر|افعل)|ما سبق|ابدا|قط\b"), re.I)
_UNSURE = re.compile(_f(r"یادم نیست|نمی ?دانم|نمیدونم|یادم نمیاد|don'?t (?:remember|know)|not sure|لا اتذکر|لا اعرف|لا اذکر"), re.I)
_WORDS = "|".join(sorted(_NUM_WORDS, key=len, reverse=True))
_YEARS_A = re.compile(_f(r"(?<![\w/])(\d{1,2}|" + _WORDS + r") ?(?:سال|years?|yrs?|سنه|سنوات|سنین)(?!\w)"), re.I)
_YEARS_B = re.compile(_f(r"(?:منذ|قبل) (\d{1,2}|" + _WORDS + r") (?:سنه|سنوات|سنین)"), re.I)
_LAST_YEAR = re.compile(_f(r"پارسال|سال (?:قبل|گذشته)|last year|العام الماضی|السنه الماضیه|سنه ماضیه"), re.I)
_THIS_YEAR = re.compile(_f(r"امسال|امروز|این سال|this year|هذا العام|هذه السنه|الان|اخیرا|recently"), re.I)
_YEAR = re.compile(r"\b(1[34]\d{2}|19\d{2}|20\d{2})\b")
_TEST_WORDS: tuple[tuple[str, re.Pattern], ...] = (
    ("mammography", _rx(r"ماموگرافی", r"ماموغرافی", r"mammogra\w*", r"تصویر الثدی", r"سینه")),
    ("pap", _rx(r"پاپ ?اسمیر", r"\bpap\b", r"مسحه", r"hpv", r"دهانه رحم", r"عنق الرحم")),
    ("bone_density", _rx(r"تراکم", r"استخوان", r"دکسا", r"dexa", r"bone", r"کثافه", r"عظام")),
)
_SPLIT = re.compile(r"[,;\n.؛،]| و |\band\b|\bbut\b| ولی | اما ")


def _when(clause: str, now: datetime) -> Optional[str]:
    """'never' | 'unsure' | 'YYYY' for one clause, else None."""
    if _NEVER.search(clause):
        return "never"
    if _UNSURE.search(clause):
        return "unsure"
    m = _YEAR.search(clause)
    if m:
        y = int(m.group(1))
        y = y + 621 if y < 1700 else y  # Jalali year -> Gregorian, to the year (the middle-of-year rule absorbs the difference)
        return str(y) if 1990 <= y <= now.year else None
    if _LAST_YEAR.search(clause):
        return str(now.year - 1)
    m = _YEARS_B.search(clause) or _YEARS_A.search(clause) or re.search(_f(r"(?:قبل |منذ )?(سنتین|سنتان|عامین)"), clause)
    if m:
        raw = m.group(1)
        n = int(raw) if raw.isdigit() else _NUM_WORDS.get(raw.lower(), 0)
        if 0 < n <= 40:
            return str(now.year - n)
    if _THIS_YEAR.search(clause):
        return str(now.year)
    return None


def parse_history(text: str, asked: list[str], now: datetime) -> dict[str, str]:
    """Which of the asked tests got which answer. A clause naming a test is that test's answer; a clause with a time but no test name takes the next test
    that has no answer yet (positional), so «two years ago, never» works for [mammography, pap]."""
    t = _norm(text)
    found: dict[str, str] = {}
    loose: list[str] = []
    for clause in [c.strip() for c in _SPLIT.split(t) if c and c.strip()]:
        named = [name for name, rx in _TEST_WORDS if name in asked and rx.search(clause)]
        when = _when(clause, now)
        if when is None:
            continue
        if len(named) >= 1:
            for name in named[:1]:
                found.setdefault(name, when)
        else:
            loose.append(when)
    open_tests = [a for a in asked if a not in found]
    if len(asked) == 1 and not found and loose:
        found[asked[0]] = loose[0]
    elif loose and len(loose) == len(open_tests):
        found.update(dict(zip(open_tests, loose)))
    return found


# ---- the open question (I6 draft) -----------------------------------------------------------------------------------------------------------------
def _read(db: Any, user_id: int) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=DRAFT_DOMAIN):
            if row.key == DRAFT_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict) and data.get("await") and data.get("at"):
                    if datetime.utcnow() - datetime.fromisoformat(str(data["at"])) <= IDLE:
                        return data
    except Exception:  # noqa: BLE001
        logger.info("womens_care_draft_read_failed")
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
        logger.info("womens_care_draft_clear_failed")


def _interview_open(db: Any, user_id: int) -> bool:
    try:
        from backend.app.services.i8 import programme_interview as pi

        return bool(pi._read(db, int(user_id)))
    except Exception:  # noqa: BLE001
        return False


# ---- the reminder (only after «yes») ----------------------------------------------------------------------------------------------------------------
def _remind(db: Any, user_id: int, test: str, lang: str, today: datetime) -> str:
    from backend.app import models
    from backend.app.schemas.gate2 import EventCreateIn
    from backend.app.services.gate2_data_service import create_event
    from backend.app.services.gate4.policy_prefs_bridge import resolve_validated_user_timezone

    title = sedi_copy.t("womens.remind.title", lang, test=sedi_copy.t(f"womens.test.{test}", lang))
    day = (today + timedelta(days=7)).replace(hour=9, minute=0, second=0, microsecond=0)
    dup = (db.query(models.UserEvent).filter(models.UserEvent.user_id == int(user_id), models.UserEvent.title == title, models.UserEvent.status == "scheduled").first())
    if dup is not None:
        return sedi_copy.t("womens.remind.exists", lang)
    try:
        tz = resolve_validated_user_timezone(db, int(user_id))
    except Exception:  # noqa: BLE001
        tz = None
    create_event(db, int(user_id), EventCreateIn(title=title, event_domain="medical", event_type="care_followup", starts_at=day, timezone=tz, status="scheduled",
                                                 importance="normal", reminder_enabled=True, reminder_offsets=[0], source="conversation"))
    return sedi_copy.t("womens.remind.done", lang, day=day.date().isoformat())


# ---- the reply ------------------------------------------------------------------------------------------------------------------------------------
def _topic(text: str) -> Optional[str]:
    t = _norm(text)
    for name, rx in _TOPICS:
        if rx.search(t):
            return name
    return None


def red_flag(text: str) -> Optional[str]:
    t = _norm(text)
    if _OTHER.search(t):
        return None
    for name, rx in _FLAGS:
        if rx.search(t):
            return name
    return None


def _tests_for(topic: str, age: int) -> list[str]:
    wanted = {"breast": ["mammography"], "cervical": ["pap"], "bone": ["bone_density"], "overview": list(TESTS)}.get(topic, [])
    ok = eligible_tests(age)
    return [t for t in wanted if t in ok]


def _status_lines(tests: list[str], hist: dict[str, str], lang: str, now: datetime) -> tuple[list[str], list[str]]:
    lines: list[str] = []
    open_tests: list[str] = []
    for test in tests:
        st = state_of(test, hist, now)
        if st == "unknown":
            continue
        name = sedi_copy.t(f"womens.test.{test}", lang)
        lines.append(sedi_copy.t(f"womens.status.{st}", lang, test=name, year=hist.get(test, "")))
        if st in ("due", "never", "unsure"):
            open_tests.append(test)
    return lines, open_tests


def _join(names: list[str], lang: str) -> str:
    sep = {"fa": " و ", "ar": " و", "en": " and "}.get(lang, " and ")
    return sep.join(names)


def _brief_reply(db: Any, user_id: int, topic: str, prof: dict, lang: str, now: datetime) -> str:
    parts = [sedi_copy.t(f"womens.brief.{topic}", lang)]
    tests = _tests_for(topic, int(prof["age"]))
    if not tests:
        return parts[0]
    hist = history(db, user_id)
    lines, need = _status_lines(tests, hist, lang, now)
    unknown = [t for t in tests if state_of(t, hist, now) == "unknown"]
    if lines:
        parts.append("\n".join(lines))
    if unknown:  # one question for everything still unknown (R-170)
        _write(db, user_id, {"await": "screening", "asked": unknown, "topic": topic})
        names = _join([sedi_copy.t(f"womens.test.{t}", lang) for t in unknown], lang)
        parts.append(sedi_copy.t("womens.ask.screening", lang, tests=names))
    elif need:
        _write(db, user_id, {"await": "remind", "test": need[0]})
        parts.append(sedi_copy.t("womens.offer.remind", lang, test=sedi_copy.t(f"womens.test.{need[0]}", lang)))
    return "\n\n".join(parts)


def _continue(db: Any, user_id: int, draft: dict, text: str, prof: dict, lang: str, now: datetime) -> Optional[str]:
    kind = draft.get("await")
    if kind == "screening":
        asked = [t for t in draft.get("asked", []) if t in TESTS]
        found = parse_history(text, asked, now)
        _clear(db, user_id)
        if not found:
            return None  # not an answer: the normal conversation takes the message, and she does not ask again in this draft
        hist = history(db, user_id)
        hist.update(found)
        saved = _write_history(db, user_id, hist)
        tests = _tests_for(draft.get("topic", "overview"), int(prof["age"])) or list(found)
        lines, need = _status_lines([t for t in tests if t in hist], hist, lang, now)
        parts = ([sedi_copy.t("womens.recorded", lang)] if saved else []) + (["\n".join(lines)] if lines else [])
        if need:
            _write(db, user_id, {"await": "remind", "test": need[0]})
            parts.append(sedi_copy.t("womens.offer.remind", lang, test=sedi_copy.t(f"womens.test.{need[0]}", lang)))
        return "\n\n".join(parts) if parts else None
    if kind == "remind":
        test = draft.get("test")
        _clear(db, user_id)
        answer = am.yes_no(text)
        if answer is True and test in TESTS:
            return _remind(db, user_id, test, lang, now)
        if answer is False:
            return sedi_copy.t("womens.remind.no", lang)
        return None
    return None


def handle(db: Any, user_id: Optional[int], text: str, lang: str) -> Optional[str]:
    """Sedi's women's-care answer for a woman of 40+, or None (not this subject / not this user / any error)."""
    try:
        if db is None or not user_id or not text or not text.strip():
            return None
        prof = _profile(db, int(user_id))
        from backend.app.services.i8 import today as td

        now = datetime.combine(td._local_today(db, int(user_id), None), datetime.min.time())
        msg = " ".join(text.split())
        flag = red_flag(msg) if _eligible(prof, red_flag=True) else None
        if flag:
            _clear(db, int(user_id))
            return sedi_copy.t(f"womens.redflag.{flag}", lang)
        if not _eligible(prof):
            return None
        draft = _read(db, int(user_id))
        if draft:
            reply = _continue(db, int(user_id), draft, msg, prof, lang, now)
            if reply:
                return reply
        if _interview_open(db, int(user_id)) or _OTHER.search(_norm(msg)):
            return None
        topic = _topic(msg)
        if topic is None:
            return None
        return _brief_reply(db, int(user_id), topic, prof, lang, now)
    except Exception:  # noqa: BLE001
        logger.info("womens_care_failed")
        return None
