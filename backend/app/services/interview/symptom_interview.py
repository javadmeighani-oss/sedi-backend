# backend.app.services.interview.symptom_interview
"""R-153 brick 2c (D-715/D-717, DEBT-168/169): the SYMPTOM interview on the shared R-150 interview engine.

The pilot chat (D-711 F8/F9) showed what a prompt-only checklist does: the first reply listed the emergency signs AND four questions, then one yes/no
question per turn, each already answered, and «حرف تازه بزن» got a health question back. This module replaces the static checklist with a deterministic
planner (pure table + strict extractors, no model decides anything):

* a slot table (``now/severity``, onset, pattern, associated signs, triggers, before, tried, doctor, cause) - the next question is always the first slot
  not yet answered; ONE answer fills every slot whose strict extractor recognises its words (``interview_engine.extract_extra``);
* the open interview state is a machine-state I6 draft (``preferences.symptom_draft``, 24 h, consent-gated, fail-open) holding the answers, the slots
  asked last turn (a short reply is bound to them) and whether the the interview never names the worst case or says «emergency» (R-155);
* the chat model stays the VOICE: it gets ONE system hint naming exactly the slot(s) to ask now (at most two, R-105), what is already known, and - when
  enough is known - the instruction to stop asking and give the picture, the interim non-drug steps and the specialist offer;
* «say something new / change the subject» closes the interview and gets a warm concrete new topic WITHOUT a health question.

Safety stays first: emergencies and self-harm are owned by their own paths (``guide.hint_for_turn`` calls this only after them). Kill switch
``SEDI_SYMPTOM_INTERVIEW_DISABLED`` (code default ON, no env change); never raises."""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.app.services.i8.interview_engine import Slot, extract_extra, next_slot

logger = logging.getLogger(__name__)

DISABLED_ENV = "SEDI_SYMPTOM_INTERVIEW_DISABLED"
DRAFT_DOMAIN, DRAFT_KEY = "preferences", "symptom_draft"
TTL = timedelta(hours=24)
MAX_ASK = 2  # questions per reply (R-105 allows 3; the pilot showed two grouped ones read as a conversation, not a form)
ESSENTIAL = ("severity", "onset", "pattern", "associated")  # once these are known Sedi stops interviewing and gives the picture

TABLE = (
    Slot("severity"),
    Slot("onset"),
    Slot("pattern"),
    Slot("associated"),
    Slot("trigger"),
    Slot("before"),
    Slot("tried"),
    Slot("doctor"),
    Slot("cause"),
)

# what each slot means for the model (English; it answers in the user's language)
INTENT = {
    "severity": "how strong it is right now, 0-10 (and whether it is present at this moment)",
    "onset": "since when it has been there",
    "pattern": "whether it is constant or comes in episodes (how long each, how often)",
    "associated": "what else comes with it (breathing, sweating, nausea, dizziness, fever, palpitations - whatever fits this area)",
    "trigger": "what brings it on or eases it (activity, rest, food, stress, position, time of day)",
    "before": "whether it has happened before and what was done then",
    "tried": "what they already did or took for it so far (listen without judging)",
    "doctor": "whether a doctor has seen it and what the doctor said",
    "cause": "what they think caused it or what changed in their life, work or sleep before it began",
}

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_MAX_ANSWER_WORDS = 14

# ---- strict extractors: ONE message may fill several slots ---------------------------------------------------------------------------------------
_SEVERITY = re.compile(
    r"(?:(?:شدت|درجه|نمره|score|severity|pain\s*level|مستوى)\D{0,12}(\d{1,2}))|(?:(\d{1,2})\s*(?:از|/|out\s+of|من|على)\s*10)|(?:(\d{1,2})\s*(?:از|/)\s*ده)", re.I
)
_MILD = re.compile(r"(?:خفیف|ملایم|کم\b|\bmild\b|\bslight|خفيف)", re.I)
_SEVERE = re.compile(r"(?:شدید|وحشتناک|طاقت\s*ندار|غیرقابل\s*تحمل|\bsevere\b|\bunbearable\b|\bterrible\b|شديد|لا\s*يطاق)", re.I)
_ONSET = re.compile(
    r"(?:(?:\d+|یک|یه|دو|سه|چهار|پنج|شش|هفت|ده)\s*(?:روز|ساعت|هفته|ماه|سال|دقیقه)(?:\s*(?:است|پیش|ه\b))?|از\s*(?:دیروز|امروز|صبح|شب|پریروز|هفتهٔ?\s*پیش|ماه\s*پیش|سال\s*پیش)|دیشب|امروز\s*صبح|"
    r"\b\d+\s*(?:days?|hours?|weeks?|months?|years?|minutes?)\b|\bsince\s+(?:yesterday|this\s+morning|last\s+\w+|\w+day)|\b(?:yesterday|last\s+night|this\s+morning)\b|"
    r"منذ\s+\S+|من\s+(?:أمس|الصباح|البارحة)|(?:يومين|ثلاثة\s*أيام|أسبوع))",
    re.I,
)
_CONSTANT = re.compile(r"(?:مداوم|دائم|همیشگی|پیوسته|بی\s*وقفه|\bconstant|\bcontinuous|non-?stop|all\s+the\s+time|مستمر|دائم)", re.I)
_EPISODIC = re.compile(r"(?:گاهی|گاه\s*گاهی|دوره\s*ای|می\s*[‌ ]?آید\s*و\s*می\s*[‌ ]?رود|می\s*[‌ ]?آد\s*و\s*می\s*[‌ ]?ره|حمله\s*ای|\bcomes?\s+and\s+goes\b|\bon\s+and\s+off\b|\bepisod|\bintermittent|أحيانا|نوبات|يأتي\s+ويذهب)", re.I)
_ASSOC_YES = re.compile(
    r"(?:تنگی\s*نفس|عرق|تهوع|استفراغ|سرگیجه|تب\b|لرز|تپش|ضعف|بی\s*حال|\bshort(?:ness)?\s+of\s+breath|\bsweat|\bnausea|\bvomit|\bdizz|\bfever|\bchills|\bpalpitation|"
    r"ضيق\s+في\s+التنفس|تعرق|غثيان|دوخة|حمى)",
    re.I,
)
_ASSOC_NONE = re.compile(r"(?:(?:هیچ|چیز\s*دیگری|مورد\s*دیگری)\S*\s*(?:ندارم|نیست|نه)|\bnothing\s+else\b|\bno\s+other\b|\bnone\b|لا\s*شيء\s*آخر)", re.I)
_TRIGGER = re.compile(
    r"(?:با\s*(?:راه\s*رفتن|حرکت|ورزش|غذا|خوردن|استرس|دراز\s*کشیدن|نشستن|ایستادن)|بعد\s*از\s*(?:غذا|ورزش|خواب)|وقتی\s+\S+|\bwhen\s+i\b|\bafter\s+(?:eating|exercise|walking|meals)\b|"
    r"\bwith\s+(?:movement|stress|walking)\b|\bworse\s+(?:when|at|after)\b|\bbetter\s+(?:when|after|with)\b|عند\s+\S+|بعد\s+الأكل)",
    re.I,
)
_BEFORE_YES = re.compile(r"(?:قبلا|قبلاً|پیش\s*از\s*این|دفعهٔ?\s*قبل|بارها|\bbefore\b|\bagain\b|\bhappened\s+before|من\s+قبل|سابقا)", re.I)
_BEFORE_NO = re.compile(r"(?:اولین\s*بار|برای\s*اولین|تا\s*حالا\s*نبوده|هرگز\s*نداشتم|\bfirst\s+time\b|\bnever\s+(?:had|happened)\b|لأول\s+مرة)", re.I)
_TRIED = re.compile(r"(?:خوردم|مصرف\s*کردم|زدم|استراحت\s*کردم|گذاشتم|\bi\s+(?:took|tried|used|applied|rested)\b|\btook\b|تناولت|استعملت)", re.I)
_DOCTOR_NO = re.compile(r"(?:دکتر\s*نرفتم|پزشک\s*نرفتم|نرفتم\s*دکتر|\bno\s+doctor\b|haven'?t\s+seen\s+a?\s*doctor|لم\s+أذهب\s+للطبيب)", re.I)
_DOCTOR_YES = re.compile(r"(?:دکتر\s*(?:رفتم|دیدم|گفت|گفته)|پزشک\s*(?:رفتم|دیدم|گفت)|رفتم\s*(?:پیش\s*)?دکتر|\bsaw\s+(?:a|my)\s+doctor\b|\bdoctor\s+(?:said|told|checked)\b|ذهبت\s+للطبيب)", re.I)
_CAUSE = re.compile(r"(?:فکر\s*(?:می\s*[‌ ]?کنم|میکنم)|به\s*نظرم|احتمالا|احتمالاً|بخاطر|به\s*خاطر|به\s*دلیل|\bi\s+think\b|\bprobably\b|\bbecause\b|\bmaybe\s+(?:from|due)\b|أظن|بسبب)", re.I)


def _t(text: str) -> str:
    return " ".join(str(text or "").translate(_DIGITS).split())


def _x_severity(text: str) -> Optional[dict]:
    t = _t(text)
    m = _SEVERITY.search(t)
    if m:
        value = next(g for g in m.groups() if g)
        if 0 <= int(value) <= 10:
            return {"severity": f"{int(value)}/10"}
    if _SEVERE.search(t):
        return {"severity": "severe"}
    if _MILD.search(t) and not re.search(r"(?:نه|not)\s+(?:خفیف|mild)", t, re.I):
        return {"severity": "mild"}
    return None


def _x_onset(text: str) -> Optional[dict]:
    m = _ONSET.search(_t(text))
    return {"onset": m.group(0).strip()[:40]} if m else None


def _x_pattern(text: str) -> Optional[dict]:
    t = _t(text)
    if _EPISODIC.search(t):
        return {"pattern": "episodic"}
    if _CONSTANT.search(t):
        return {"pattern": "constant"}
    return None


_NEG_BEFORE = re.compile(
    r"(?:بدون|\bno\b|\bnot\b|\bwithout\b|\bnever\b|\bdon'?t\b|\bdo\s+not\b|\bdoesn'?t\b|\bhaven'?t\b|\bisn'?t\b|هیچ|بلا|\bلا\b|ليس)\W+(?:\w+\W+){0,2}$", re.I
)
_NEG_AFTER = re.compile(
    r"^\W*(?:\w+\W+){0,2}?(?:ندارم|ندارد|نداشتم|نیست|نبود|نمی\s*[‌ ]?کنم|\bnone\b|\bno\b|\bnot\b|لا\s*يوجد|ليس|ما\s*عندي)", re.I
)


def _x_associated(text: str) -> Optional[dict]:
    """Accompanying signs WITH their polarity (Codex P1): «no fever or nausea» / «تنگی نفس ندارم» are DENIED, never stored as present."""
    t = _t(text)
    present: list = []
    denied: list = []
    for m in _ASSOC_YES.finditer(t):
        before = t[: m.start()][-40:] + " "
        after = t[m.end():][:40]
        (denied if _NEG_BEFORE.search(before) or _NEG_AFTER.search(after) else present).append(m.group(0))
    if present:
        out = "yes: " + ", ".join(dict.fromkeys(present))[:40]
        return {"associated": out + ("; denied: " + ", ".join(dict.fromkeys(denied))[:30] if denied else "")}
    if denied:
        return {"associated": "none (denied: " + ", ".join(dict.fromkeys(denied))[:40] + ")"}
    if _ASSOC_NONE.search(t):
        return {"associated": "none"}
    return None


def _x_trigger(text: str) -> Optional[dict]:
    m = _TRIGGER.search(_t(text))
    return {"trigger": m.group(0)[:40]} if m else None


def _x_before(text: str) -> Optional[dict]:
    t = _t(text)
    if _BEFORE_NO.search(t):
        return {"before": "first time"}
    if _BEFORE_YES.search(t):
        return {"before": "yes"}
    return None


def _x_tried(text: str) -> Optional[dict]:
    return {"tried": "yes"} if _TRIED.search(_t(text)) else None


def _x_doctor(text: str) -> Optional[dict]:
    t = _t(text)
    if _DOCTOR_NO.search(t):
        return {"doctor": "no"}
    if _DOCTOR_YES.search(t):
        return {"doctor": "yes"}
    return None


def _x_cause(text: str) -> Optional[dict]:
    return {"cause": "stated"} if _CAUSE.search(_t(text)) else None


EXTRACTORS = {
    "severity": _x_severity, "onset": _x_onset, "pattern": _x_pattern, "associated": _x_associated,
    "trigger": _x_trigger, "before": _x_before, "tried": _x_tried, "doctor": _x_doctor, "cause": _x_cause,
}

# ---- «say something new» --------------------------------------------------------------------------------------------------------------------------
_NEW_TOPIC = re.compile(
    r"(?:حرف\s*(?:تازه|جدید|دیگه?ای?)\s*(?:بزن|بگو)|یه?\s*(?:چیز|موضوع|حرف)\s*(?:تازه|جدید|دیگه?ای?)\s*(?:بگو|بزن|بگیم)|موضوع\s*(?:رو|را)?\s*(?:عوض|تغییر)\s*(?:کن|بده|کنیم)|"
    r"بیا\s*(?:درباره|راجع\s*به)\s*(?:یه?\s*)?(?:چیز|موضوع)\s*دیگه?ای?|از\s*(?:این|درد|بیماری)\s*(?:حرف\s*)?(?:نزنیم|بگذریم|بگذر)|"
    r"\bsay\s+something\s+(?:new|else|different)\b|\bchange\s+(?:of\s+)?(?:the\s+)?(?:subject|topic)\b|\blet'?s\s+talk\s+about\s+something\s+else\b|\btalk\s+about\s+something\s+else\b|"
    r"قل\s+شيئا\s+(?:جديدا|آخر)|غيّر\s+الموضوع|غير\s+الموضوع|تحدث\s+عن\s+شيء\s+آخر)",
    re.I,
)
NEW_TOPIC_HINT = (
    "NEW TOPIC (R-153 / R-008). The user asked to talk about something new or to change the subject. Close the health interview completely: do NOT ask a health "
    "question, do not mention symptoms, follow-ups or doctors, and do not use the plural «we asked / we dropped» framing. Bring ONE warm, concrete, light new topic from "
    "what you know about them (their interests, work, plans, the season, a small piece of knowledge) in two or three sentences, and end with one easy question ABOUT THAT "
    "topic. Never repeat a topic you have already used in this chat."
)


def asks_new_topic(message: str) -> bool:
    return bool(_NEW_TOPIC.search(" ".join((message or "").replace("‌", " ").split())))


# ---- the draft -----------------------------------------------------------------------------------------------------------------------------------
def enabled() -> bool:
    return os.getenv(DISABLED_ENV, "").strip().lower() not in {"1", "true", "yes", "on"}


def _read(db: Any, user_id: int, now: datetime) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=DRAFT_DOMAIN):
            if row.key == DRAFT_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict) and data.get("at") and now - datetime.fromisoformat(str(data["at"])) <= TTL:
                    return data
    except Exception:  # noqa: BLE001
        logger.info("symptom_draft_read_failed")
    return {}


def _write(db: Any, user_id: int, draft: dict, now: datetime) -> bool:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        data = dict(draft)
        data["at"] = now.replace(microsecond=0).isoformat()
        write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, data, commit=True)
        return True
    except Exception:  # noqa: BLE001 - no consent / any problem: the interview simply has no memory this turn
        logger.info("symptom_draft_write_skipped")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False


def clear(db: Any, user_id: int) -> None:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, {}, commit=True)
    except Exception:  # noqa: BLE001
        logger.info("symptom_draft_clear_failed")


# ---- one turn ------------------------------------------------------------------------------------------------------------------------------------
def update(draft: dict, message: str, *, complaint: bool) -> dict:
    """Fold this message into the draft: strict multi-slot extraction first, then bind a SHORT reply to the slot(s) Sedi asked last turn."""
    out = {"answers": dict(draft.get("answers") or {}), "asked": list(draft.get("asked") or []), "tries": dict(draft.get("tries") or {})}
    answers = out["answers"]
    awaited = [s for s in out["asked"] if s not in answers]
    filled = extract_extra(message, answers, {k: v for k, v in EXTRACTORS.items() if k in {s.key for s in TABLE}}, skip=())
    text = " ".join((message or "").split())
    words = len(text.split())
    # a short reply that the extractors did not recognise IS the answer to the first slot Sedi asked (answer-binding, R-063/R-124)
    if awaited and words and words <= _MAX_ANSWER_WORDS and not complaint and not filled:  # a reply an extractor recognised is NOT copied into another slot (Codex P2)
        first = awaited[0]
        if first not in answers:
            bare = re.fullmatch(r"\D{0,6}(\d{1,2})\D{0,6}", _t(text))
            if first == "severity" and bare and 0 <= int(bare.group(1)) <= 10:
                answers[first] = f"{int(bare.group(1))}/10"
            else:
                answers[first] = text[:80]
    return out


MAX_TRIES = 2  # a slot is asked at most twice; a user who skips it twice is not pressed again (conversation, not interrogation, R-066)


def plan(answers: dict, tries: Optional[dict] = None) -> tuple:
    """(slots to ask now - at most MAX_ASK, enough?) from the table."""
    tries = tries or {}
    work = dict(answers)
    for key, n in tries.items():
        if n >= MAX_TRIES and key not in work:
            work[key] = "_skipped"
    enough = all(k in work for k in ESSENTIAL)
    if enough:
        return [], True
    asked: list = []
    while len(asked) < MAX_ASK:
        key = next_slot(TABLE, work)
        if key is None or key not in ESSENTIAL and asked:  # grouped questions come from the essential slots only
            break
        asked.append(key)
        work[key] = "_"
    return asked, False


VOICE = (
    "VOICE (R-155): write like an educated, warm, natural speaker - flowing sentences with a calm rhythm, no stiff lists, no stock phrases, standard polite "
    "spoken language, wording that differs from your previous replies. NEVER name the worst-case scenario and never say «emergency» or send the user to the "
    "emergency room in this reply: reaching that case takes many conditions, so the user must not be frightened - if it does not improve, say plainly that "
    "a doctor's visit becomes important. (A real emergency is handled by the safety path, not by this interview.)"
)
FOLLOW_UP_PROMISE = {
    "fa": "«این موضوع را در حافظه‌ام ثبت می‌کنم و فردا از تو می‌پرسم که بهتر شده‌ای یا نه تا مطمئن شوم مشکلت برطرف می‌شود.»",
    "ar": "«سأسجّل هذا الأمر في ذاكرتي وسأسألك غدا إن كنت قد تحسّنت لأطمئن أن مشكلتك زالت.»",
    "en": "«I'm recording this in my memory and I'll ask you tomorrow whether you're better, to make sure your problem is resolved.»",
}


def tracked(db: Any, user_id: int) -> bool:
    """True when a follow-up can really be recorded (memory-write consent): only then Sedi may SAY she records it and will follow up."""
    try:
        from backend.app.services.i6.consent_service import PERM_WRITE, has_permission_readonly

        return bool(has_permission_readonly(db, int(user_id), PERM_WRITE))
    except Exception:  # noqa: BLE001
        return False


def build_hint(answers: dict, ask: list, enough: bool, can_track: bool = True, follow_up_open: bool = False, language: str = "fa") -> str:
    known = "; ".join(f"{k}={v}" for k, v in answers.items()) or "nothing yet"
    parts = [
        "SYMPTOM INTERVIEW (R-109 / R-153 2c). The user brings a symptom. Be a careful, warm clinician-companion. ALREADY KNOWN from this conversation (never ask these again): "
        + known + ".",
        VOICE,
    ]
    if enough:
        promise = FOLLOW_UP_PROMISE.get(language, FOLLOW_UP_PROMISE["en"])
        parts.append(
            "You now know enough. Do NOT ask any more interview questions. Write the reply in this order: (1) in two short sentences say what you understood (the picture); "
            "(2) 2-3 practical NON-DRUG steps, each with the how-to (how often, how long, concrete amounts), fitted to this user; (3) ONE plain statement - not a question - that "
            "if it does not get better a doctor's visit becomes important and that you can help find the right doctor in their area (you cannot phone doctors yourself; you "
            "can record the appointment and its time and follow the visit, read prescriptions and lab results, introduce a lab, and fit their food and daily plan to this); "
            + (
                f"(4) the LAST sentence tells them you record this and will follow up, in this meaning and this form (adapt only the wording): {promise} "
                if can_track
                else "(4) no follow-up could be recorded now: do NOT promise to record it or to ask tomorrow; invite them to tell you how it goes. "
            )
            + "Then STOP: no question, no menu of offers, no extra advice - wait for the user to continue this topic or bring a new one. "
            "Never diagnose, never start/stop/change a medicine."
        )
    else:
        wanted = "; ".join(f"«{INTENT[k]}»" for k in ask)
        parts.append(
            f"Ask now ONLY: {wanted}. Exactly this much: at most {len(ask)} short question(s), together at the end, after one empathy line. "
            "No other questions, no checklist, no advice list yet, no repeated advice. Do not diagnose and do not use disclaimer wording."
        )
    if follow_up_open:
        parts.append("The user has an open care follow-up: the questions above already cover «how are you now» - do not add another one.")
    return "\n".join(parts)


def hint_for_turn(db: Any, user_id: int, message: str, complaint: bool, follow_up_open: bool = False, now: Optional[datetime] = None,
                  language: str = "fa") -> Optional[str]:
    """The planner hint for this turn (updates the draft), the NEW_TOPIC hint, or None (disabled / nothing to plan / no memory). Never raises."""
    try:
        if not enabled() or db is None or not user_id:
            return None
        moment = now or datetime.utcnow()
        if asks_new_topic(message):
            clear(db, user_id)
            return NEW_TOPIC_HINT
        draft = _read(db, user_id, moment)
        if not complaint and not draft:
            return None
        folded = update(draft, message, complaint=complaint)
        ask, enough = plan(folded["answers"], folded["tries"])
        for k in ask:
            folded["tries"][k] = folded["tries"].get(k, 0) + 1
        hint = build_hint(folded["answers"], ask, enough, tracked(db, user_id), follow_up_open, language)
        folded["asked"] = ask
        if enough:
            clear(db, user_id)  # the interview is finished: later unrelated messages must not inherit it (Codex P1); a new complaint starts a fresh episode
        else:
            _write(db, user_id, folded, moment)
        return hint
    except Exception:  # noqa: BLE001
        logger.info("symptom_interview_failed")
        return None
