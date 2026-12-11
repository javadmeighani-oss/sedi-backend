# backend.app.services.medication_care.symptom_dialogue
"""R-178 M1+M2+M3: «I am ill and want to take this medicine» is a SPECIALIST INTERVIEW, not a fixed block of advice.

Sedi links the symptom with the pack (e.g. ibuprofen is also a cold / flu medicine), asks the few questions that separate «a possible illness» from
«an ordinary complaint» (accompanying signs, whether it happened before, what changed), UNDERSTANDS the why, records a dated episode in memory
(``health_episodes``) and reads early signals from the user's own history (recurrence, persistence). One engine for every medicine and every complaint:
the category decides only the words of the questions (catalog) and which accompanying signs matter - there is no per-medicine code (R-065, R-178 am.1).

Deterministic on purpose (rules decide, the catalog speaks; R-174): the pack answer must be exact, testable and fail-open. It never diagnoses, never
starts / stops / changes a medicine (those stay with the doctor) and never names the worst case (R-155). The slot extractors of the shared symptom
interview (onset, severity) are reused; the accompanying-signs reader is category-aware and keeps the polarity («no fever» is DENIED, never stored)."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i7 import health_episodes as he
from backend.app.services.i8 import answer_meaning as am
from backend.app.services.interview import symptom_interview as si
from backend.app.services.medication_care import otc_knowledge, otc_usage

logger = logging.getLogger(__name__)

_f = am._f
MAX_TRIES = 2  # a slot is asked at most twice (conversation, not interrogation, R-066)
MAX_ASK = 2  # at most two questions of ONE topic in a reply (R-170)
MAX_WORDS = 14  # a reply up to this length is read as the answer to what was asked
CATEGORIES = ("headache", "cold", "tooth", "period", "stomach", "allergy", "bowel", "muscle", "sleep", "general")

_SIGNS = {
    "fever": r"\bتب\b|تب ?دار|\bfever|\btemperature\b|حمی|حراره",
    "chills": r"لرز|\bchills?\b|shiver|قشعریره|رعشه",
    "bodyache": r"درد ?بدن|بدن ?درد|بدنم (?:درد|کوفته)|کوفتگی|\bbody ?ach|\baches\b|\bachy\b|وجع (?:في )?(?:ال)?جسم|الم (?:في )?(?:ال)?جسم",
    "throat": r"گلو ?درد|گلوم|sore throat|\bthroat|الحلق|حلقي",
    "runny": r"آبریزش|سرما ?خورد|سرماخوردگی|زکام|\brunny|\bstuffy|congest|\bcold\b|\bflu\b|آنفلوانزا|رشح|سيلان|انسداد الانف",
    "cough": r"سرفه|\bcough|سعال",
    "vomiting": r"استفراغ|بالا ?آوردم|تهوع|حالت تهوع|\bvomit|\bnausea|\bnauseous|\bnauseated|\bthrowing up|و?قيء|و?غثيان",
    "diarrhea": r"اسهال|\bdiarrh|إسهال",
    "swelling": r"ورم|تورم|\bswell|\bswollen|انتفاخ",
    "bleeding": r"خونریزی|\bbleed|نزيف|خون (?:زیاد|بیشتر)",
    "dizziness": r"سرگیجه|گیجی|\bdizz|\blightheaded|دوخه|دوار",
    "cramp": r"دل ?پیچه|دل ?پیچ|پیچ ?دل|\bcramp|\bcramps|و?مغص",  # R-179: typical companions of a headache that is part of a viral illness
    "appetite": r"بی ?اشتهایی|بی ?اشتها|کم ?اشتها|اشتها ندارم|اشتهایی ندارم|اشتهام (?:کم|نیست|پایین)|\b(?:loss|lack) of appetite|\blost my appetite|\bpoor appetite|\breduced appetite|\bno appetite|\bnot hungry|و?فقدان الشهية|و?قلة الشهية|و?لا شهية|ليس لدي شهية",  # Codex P2, PR 298: only a LOSS of appetite, never a bare mention («my appetite is fine»)
}
def _bounded(pattern: str) -> str:
    """Whole words only (the Persian «ورم» must not match inside «بخورم»); the same rule the medicine answer uses for its symptom words."""
    from backend.app.services.medication_care.medicine_answer import _bounded as bounded

    return bounded(pattern)


_SIGN_RX = {k: re.compile(_bounded(_f(v)), re.I) for k, v in _SIGNS.items()}
# the signs that move a complaint from «ordinary» towards «an illness / something to have looked at»
_ALARM = {
    "headache": ("vomiting", "cramp", "dizziness", "appetite", "fever", "chills", "bodyache", "throat", "runny", "cough"),  # R-179 (Javad): what usually follows a headache comes first
    "cold": ("fever", "chills", "bodyache"),
    "tooth": ("swelling", "fever"),
    "period": ("bleeding", "dizziness", "fever"),
    "stomach": ("vomiting", "diarrhea", "fever"),
    "allergy": ("fever",),
    "bowel": ("fever", "vomiting"),
    "muscle": ("swelling", "fever"),
    "sleep": (),
    "general": ("fever", "chills", "bodyache", "vomiting", "diarrhea", "swelling"),
}
_LEAD_NO = re.compile(_f(r"^\W*(?:نه|نخیر|خیر|no|nope|nah|لا|كلا)\b"), re.I)
_NEG_BEFORE, _NEG_AFTER = si._NEG_BEFORE, si._NEG_AFTER
_FIRST = re.compile(_f(r"اولین ?بار|برای اولین|قبلا?(?:\W+\w+){0,2}\W+(?:نبود|نداشت|نیفتاده)|تا ?حالا(?:\W+\w+){0,2}\W+(?:نداشت|نبوده|نبود)|هرگز|هیچ ?وقت|\bfirst time\b|\bnever\b|\bnot before\b|(?:ل)?اول مره|لم يحدث من قبل|لم يكن من قبل"), re.I)
_AGAIN = re.compile(_f(r"قبلا|پیش ?از ?این|بارها|اغلب|همیشه|زیاد|مکرر|معمولا|هر ?چند|\bbefore\b|\boften\b|\bagain\b|\bfrequent|\bregularly\b|من قبل|دائما|كثيرا"), re.I)
_UNKNOWN = re.compile(_f(r"نمی ?دانم|نمی ?دونم|نمیدونم|نمیدانم|\bno idea\b|\bnot sure\b|\bdon.?t know\b|لا ادري|لا أدري"), re.I)


# ---- reading the user's words ---------------------------------------------------------------------------------------------------------------------
_CLAUSE_SPLIT = re.compile(_f(r"[,،.;؛!؟?\n]|\b(?:ولی|اما|لکن|لیکن|but|however)\b"))
_NEG_TOKENS = frozenset(_f(w) for w in ("ندارم", "ندارد", "نداشتم", "نیست", "نبود", "نبوده", "no", "not", "without", "none", "nothing", "never", "لا", "لم", "ليس", "بدون", "هیچ", "ما"))
_AFF_TOKENS = frozenset(_f(w) for w in ("دارم", "دارد", "هست", "هستم", "داشتم", "have", "has", "had", "am", "is", "عندي", "عندى"))
_NEG_LOCAL_AFTER = re.compile(_f(r"^\W*(?:\w+\W+){0,2}?(?:ندارم|ندارد|نداشتم|نیست|نبود|نمی ?کند|نمی ?کنه|نمی ?کنم|\bnone\b|\bno\b|\bnot\b|لا يوجد|ليس|ما عندي)"), re.I)


_LACK = re.compile(_f(r"(?<!بی )(?<!بی)اشتها ندارم|(?<!بی )(?<!بی)اشتهایی ندارم|اشتهام (?:کم|نیست)|\bno appetite|\bnot hungry|ليس لدي شهية|لا شهية|لا أشتهي"), re.I)  # only a negation that IS the sign («no appetite»); «no LOSS of appetite» stays a denial (Codex P2, PR 298)


# DEBT-PT6-5: «I had nausea but not now» is a sign that is GONE, not an alarm sign that is present. A sign said in a past-tense clause is not present when the same
# message also says «not now / no longer / it went away».
_NOW_NO = re.compile(_f(r"(?:الان|اکنون|فعلا|حالا|دیگه|دیگر|الآن|حاليا|\bnow\b|\banymore\b|\bany more\b|\bcurrently\b|at the moment)\W+(?:\w+\W+){0,3}?"
                        r"(?:ندارم|نیست|نه\b|نمی ?کند|نمی ?کنم|نمیکند|\bnot\b|\bno\b|\bnone\b|لا\b|ليس)|\bnot\W+(?:\w+\W+)?(?:now|any ?more|currently)\b|n.?t\W+(?:any ?more|now)\b|no longer (?:have|has|feel\w*|there|present|bother\w*|hurt\w*|a problem|an issue)|went away|is gone|has gone|برطرف شد|رفع شد|خوب شد|از بین رفت|زائل"), re.I)
_PAST_TOKENS = frozenset(_f(w) for w in ("داشتم", "داشت", "بود", "بوده", "had", "was", "were", "كان", "كنت", "كانت"))
_STILL = re.compile(_f(r"\bstill\b|\bcontinu\w*|هنوز|همچنان|ما ?زال|لا ?يزال|ادامه دارد"), re.I)
_EFFECT = re.compile(_f(r"respond\w*|\bwork(?:s|ing|ed)?\b|\bhelp(?:s|ing|ed)?\b|effective|بی ?اثر|اثر|جواب|کمک|ينفع|لا يفيد"), re.I)  # a «not any more» about a TREATMENT is not the sign being gone


_NEG_EFFECT = re.compile(_f(r"(?:no longer|\bnot\b|n.?t)\W+(?:\w+\W+){0,2}(?:respond\w*|work\w*|help\w*|effective)|(?:اثر|جواب|کمک)\W+(?:\w+\W+){0,1}(?:نمی ?کند|نمی ?دهد|نمیکند)"), re.I)


def _resolves(text: str) -> bool:
    return bool(_NOW_NO.search(text)) and not _EFFECT.search(text)


_COORD = re.compile(_f(r"\s(?:and|و|plus|also)\s"), re.I)
_PRESENT_TOKENS = frozenset(_f(w) for w in ("دارم", "دارد", "هست", "هستم", "have", "has", "am", "is", "are"))  # Arabic «عندي» is verbless: «كان عندي» is past, «عندي» alone is present


def _segment(clause: str, start: int) -> tuple:
    """(begin, end) of the coordinated segment («… and …» / «… و …») that holds the position."""
    seg_start, seg_end = 0, len(clause)
    for b in _COORD.finditer(clause):
        if b.end() <= start:
            seg_start = b.end()
        elif b.start() >= start:
            seg_end = b.start()
            break
    return seg_start, seg_end


def _said_in_past(clause: str, start: int) -> bool:
    """The verb NEAREST to the sign decides (SOV Persian after it, SVO English before it): «تب دارم و دیروز تهوع داشتم» -> fever present, nausea past."""
    if _STILL.search(clause):
        return False
    seg_start, seg_end = _segment(clause, start)  # Codex P1, PR 305: «I have a fever AND had nausea» - each sign is bound to the verb of its OWN coordinated segment first
    own = [t for t in am.tokens(clause[seg_start:seg_end]) if t in _PAST_TOKENS or t in _PRESENT_TOKENS]
    if own:
        return own[0] in _PAST_TOKENS if len(own) == 1 else (own[-1] in _PAST_TOKENS)
    if _STILL.search(clause):  # «I had a fever yesterday and STILL have it today»
        return False
    toks = am.tokens(clause)
    at = len(am.tokens(clause[:start]))
    best = None
    for i, tok in enumerate(toks):
        if tok in _PAST_TOKENS or tok in _PRESENT_TOKENS:
            dist = (abs(i - at), 0 if i >= at else 1)  # a tie goes to the verb AFTER the sign
            if best is None or dist < best[0]:
                best = (dist, tok in _PAST_TOKENS)
    return bool(best and best[1])


def signs_in(text: str) -> tuple[list[str], list[str]]:
    """(present, denied) accompanying signs named in the text. Polarity is read per CLAUSE: «تب و علامت دیگری ندارم» / «no fever or cough» denies the whole list,
    «تب و لرز دارم و بدنم درد نمی‌کند» keeps fever and chills and denies the body aches (a clause with an affirmative verb is never denied as a whole)."""
    t = am.norm(text)
    present: list[str] = []
    denied: list[str] = []
    where: dict = {}  # sign -> (clause index, said in the past, position) of the FIRST mention
    later: dict = {}  # sign -> clause indexes where it is said AFFIRMATIVELY in the present («the fever has returned»)
    clauses = _CLAUSE_SPLIT.split(t)
    named: list = []  # the signs each clause names (present or denied)
    for idx, clause in enumerate(clauses):
        toks = set(am.tokens(clause))
        deny_all = bool(toks & _NEG_TOKENS) and not (toks & _AFF_TOKENS)
        names: set = set()
        for key, rx in _SIGN_RX.items():
            m = rx.search(clause)
            if not m:
                continue
            names.add(key)
            before = clause[: m.start()][-40:] + " "
            after = clause[m.end():][:40]
            local = _NEG_BEFORE.search(before) or _NEG_LOCAL_AFTER.search(after)
            if local and not _NEG_BEFORE.search(before) and _NEG_EFFECT.search(clause[m.end():]):  # only the negation AFTER the sign; «no fever and the pill does not work» keeps its denial (Codex P2, round 4)  # Codex P1, PR 305: «a fever that is no longer RESPONDING to paracetamol» negates the treatment, not the fever
                local = None
            lacking = key == "appetite" and _LACK.search(clause)  # «no appetite» / «اشتها ندارم» SAYS the appetite is gone: the negation is the sign itself
            target = denied if ((deny_all or local) and not lacking) else present
            past_here = _said_in_past(clause, m.start()) if target is present else False
            if target is present and not past_here:
                later.setdefault(key, []).append(idx)
            if key not in present and key not in denied:
                target.append(key)
                if target is present:
                    where[key] = (idx, past_here, m.start())
        named.append(names)
    # DEBT-PT6-5 (Codex P1, PR 305): a sign is gone only when THE STATEMENT ABOUT IT says so - in its own clause («my nausea is gone», «تب داشتم و الان خوب شد») or, for a
    # sign said in the past, in the very next clause when that clause names no OTHER sign («I had nausea, but not now»). A «not now» about one sign never drops another.
    for key in [k for k in present if k in where]:
        idx, past, start = where[key]
        seg = clauses[idx][slice(*_segment(clauses[idx], start))]
        own = _resolves(seg) or (_resolves(clauses[idx]) and past and named[idx] == {key})
        nxt = past and idx + 1 < len(clauses) and _resolves(clauses[idx + 1]) and named[idx + 1] <= {key}
        returned = any(i > idx for i in later.get(key, ()))  # Codex P1: «I had a fever but not now. The fever has returned.»
        if (own or nxt) and not returned:
            present.remove(key)
            denied.append(key)
    return present, denied


def read_before(text: str) -> str:
    """``yes`` (it happened before) / ``first`` (first time) / '' (not said)."""
    t = am.norm(text)
    if _FIRST.search(t):
        return "first"
    if _AGAIN.search(t):
        return "yes"
    return ""


def read_answers(text: str, category: str) -> dict:
    """Everything the message says about the open slots: onset, severity, signs (with polarity), before. Strict - nothing is guessed."""
    out: dict = {}
    for key, fn in (("onset", si._x_onset), ("severity", si._x_severity)):
        got = fn(text)
        if got:
            out.update(got)
    present, denied = signs_in(text)
    if present:
        out["associated"] = "yes"
        out["signs"] = present
    elif denied or _LEAD_NO.search(am.norm(text)) or (am.nothing(text) and not read_before(text)):
        out["associated"] = "none"
    before = read_before(text)
    if before:
        out["before"] = before
    return out


_CAUSE_LEAD = re.compile(r"^\W*(?:فکر\s*(?:می\W*کنم|کنم)|به\s*نظرم|احتمالا[ًٌ]?|شاید|مثلا[ًٌ]?|i\s+think|i\s+guess|probably|maybe|it\s+is|it'?s|أظن|اظن|ربما)\W+", re.I)
_CAUSE_TAIL = re.compile(r"(?:\W+(?:است|هست|بوده|بود|می\W*باشد|باشد|is|was))+\W*$", re.I)


def clean_cause(text: str) -> str:
    """The cause as the user named it, without the hedge in front («فکر کنم از کم‌خوابی است» -> «از کم‌خوابی»), kept in his own spelling."""
    out = " ".join(str(text or "").split())
    for _ in range(2):
        out = _CAUSE_LEAD.sub("", out)
    out = _CAUSE_TAIL.sub("", out).strip(" ,.;،؛")
    return out[:80]


def _bind(answers: dict, asked: list[str], text: str, found: dict) -> None:
    """A SHORT reply that the readers did not recognise is the answer to the first slot Sedi asked (R-063 / R-124)."""
    awaited = [s for s in asked if s not in answers]
    words = len(text.split())
    if not awaited or not words or words > MAX_WORDS:
        return
    first = awaited[0]
    if first == "associated" and first not in found:
        yn = am.yes_no(text)
        answers["associated"] = "yes" if yn is True and "signs" not in answers else "none"  # «yes» without detail = some sign is there; any other plain answer = no alarm sign
    elif first == "cause" and first not in found:
        answers["cause"] = "unknown" if _UNKNOWN.search(am.norm(text)) else (clean_cause(text) or "unknown")
    elif first == "before" and first not in found:
        yn = am.yes_no(text)
        if yn is True:
            answers["before"] = "yes"
        elif yn is False:
            answers["before"] = "first"


# ---- the plan --------------------------------------------------------------------------------------------------------------------------------------
def plan(answers: dict, tries: dict, category: str) -> tuple[list[str], bool]:
    """(slots to ask now - at most MAX_ASK, enough?). The essentials are the accompanying signs and «has it happened before»; when it HAS happened before,
    the one more question is the WHY (what changed)."""
    need: list[str] = []
    if hypothesis(answers, category) == "illness":
        return [], True  # alarm signs are enough to read the picture; the history can be asked in the following talk
    if "associated" not in answers and tries.get("associated", 0) < MAX_TRIES:
        need.append("associated")
    if "before" not in answers and tries.get("before", 0) < MAX_TRIES:
        need.append("before")
    if not need and answers.get("before") == "yes" and "cause" not in answers and tries.get("cause", 0) < MAX_TRIES:
        need.append("cause")
    return need[:MAX_ASK], not need


def hypothesis(answers: dict, category: str) -> str:
    """illness | recurrent | simple | unclear - from the accompanying signs and the history, never a diagnosis."""
    present = set(answers.get("signs") or [])
    alarm = set(_ALARM.get(category, _ALARM["general"]))
    associated, before = answers.get("associated"), answers.get("before")
    if associated == "yes" and (present & alarm or not present):
        return "illness"  # an alarm sign (or «yes» without detail): it looks like an illness, not an ordinary complaint
    if before == "yes":
        return "recurrent"
    if associated in ("none", "n/a", "yes"):  # known and no alarm sign
        return "simple"
    return "unclear"


# ---- the words ---------------------------------------------------------------------------------------------------------------------------------------
def _cat(category: str) -> str:
    return category if category in CATEGORIES else "general"


def _t(key: str, lang: str, **kw: Any) -> str:
    return sedi_copy.t(key, lang, **kw)


def _topic(category: str, lang: str) -> str:
    return _t(f"medpack.iq.topic.{_cat(category)}", lang)


def _causes(category: str, lang: str) -> str:
    return _t(f"medpack.iq.causes.{_cat(category)}", lang)


def question(slots: list[str], category: str, lang: str) -> str:
    parts = []
    for slot in slots:
        if slot == "associated":
            parts.append(_t(f"medpack.iq.assoc.{_cat(category)}" if _cat(category) != "sleep" else "medpack.iq.assoc.general", lang))
        elif slot == "before":
            parts.append(_t("medpack.iq.before", lang, topic=_topic(category, lang)))
        elif slot == "cause":
            parts.append(_t("medpack.iq.cause", lang, causes=_causes(category, lang)))
    return " ".join(parts)


@dataclass
class Turn:
    text: str
    state: Optional[dict]  # the open interview (kept in the pack draft); None = finished
    done: bool = False


def _fits(entry: Any, category: str, text: str) -> bool:
    """The reviewed entry's suitability for THIS complaint (Codex P1, PR 296): the same check the one-shot answer made, sub-symptoms included."""
    if entry is None:
        return True
    try:
        from backend.app.services.medication_care import medicine_answer as ma

        return bool(entry.fits(category, ma.sub_symptoms(category, text)))
    except Exception:  # noqa: BLE001
        return True


def _nofit(entry: Any, name: str, category: str, lang: str) -> str:
    return _t("medpack.kb.nofit", lang, name=name, what=entry.text("what", lang), symptom=_t(f"medpack.symptom.{category}", lang))


def _intro(entry: Any, name: str, category: str, lang: str, direct: bool, memory_n: int, fit: bool = True) -> str:
    out = []
    if direct:
        out.append(_t("medpack.iq.sorry", lang))
    if entry is not None and not fit:
        out.append(_nofit(entry, name, category, lang))  # the medicine is usually not the first choice for this complaint: said at once, never hidden
    elif entry is not None and "fever" in (getattr(entry, "subs", None) or {}).get("cold", ()) and category in ("headache", "muscle", "general", "tooth"):
        out.append(_t("medpack.iq.also_cold", lang, name=name))  # the link Javad asked for: a pain / fever reliever is also a cold / flu medicine, so the complaint needs sorting
    if memory_n:
        out.append(_t("medpack.iq.known_before", lang, n=_n(memory_n, lang), topic=_topic(category, lang)))
    return " ".join(p for p in out if p)


def _n(n: int, lang: str) -> str:
    return str(n).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) if lang == "fa" else (str(n).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")) if lang == "ar" else str(n))


def _entry(generic: str, name: str, form: str) -> Any:
    try:
        from backend.app.services.medication_care import otc_knowledge

        return None if otc_knowledge.form_kind(form) == "topical" else otc_knowledge.find(generic, name)
    except Exception:  # noqa: BLE001
        return None


# ---- the two entry points ----------------------------------------------------------------------------------------------------------------------------
def begin(db: Any, uid: int, draft: dict, text: str, lang: str, *, direct: bool) -> Turn:
    """The user named the symptom: read it, add what memory already knows, then either ask (at most two linked questions) or conclude."""
    from backend.app.services.medication_care import medicine_answer as ma

    name = str(draft["name"])
    category = _cat(ma.category_of(text))
    answers = read_answers(text, category)
    if not _ALARM.get(category):
        answers.setdefault("associated", "n/a")  # nothing to sort by signs (sleep): go straight to the history and the why
    memory_n = he.known_before(db, uid, "symptom", category)
    if memory_n:
        answers.setdefault("before", "yes")  # memory already answers «has it happened before» - never asked again (R-170)
    state = {"cat": category, "answers": answers, "asked": [], "tries": {}, "name": name, "generic": str(draft.get("generic") or ""), "form": str(draft.get("form") or ""), "mem_n": memory_n, "said": " ".join(text.split())[:200]}
    ask, enough = plan(answers, state["tries"], category)
    if enough:
        return conclude(db, uid, state, lang)
    for slot in ask:
        state["tries"][slot] = state["tries"].get(slot, 0) + 1
    state["asked"] = ask
    entry = _entry(state["generic"], name, state["form"])
    fit = _fits(entry, category, text)
    state["nofit_said"] = entry is not None and not fit
    head = _intro(entry, name, category, lang, direct, memory_n, fit)
    return Turn(text="\n\n".join(p for p in (head, question(ask, category, lang)) if p), state=state)


def step(db: Any, uid: int, state: dict, text: str, lang: str) -> Optional[Turn]:
    """The user's reply to the interview question. None = not an answer (a long unrelated message goes to the normal chat, the interview stays open)."""
    category = _cat(str(state.get("cat") or "general"))
    answers = dict(state.get("answers") or {})
    found = read_answers(text, category)
    for key, value in found.items():
        if key not in answers or answers[key] in ("", None):
            answers[key] = value
    if "signs" in found:  # Codex P1, PR 296: a sign named LATER joins the ones named first (the first ones may not be alarm signs)
        answers["signs"] = sorted(set(answers.get("signs") or []) | set(found["signs"]))
        answers["associated"] = "yes"
    before_filled = len(answers)
    _bind(answers, list(state.get("asked") or []), text, found)
    if not found and len(answers) == before_filled and len(text.split()) > MAX_WORDS:
        return None  # not an answer to what was asked
    new = dict(state, answers=answers, tries=dict(state.get("tries") or {}))
    ask, enough = plan(answers, new["tries"], category)
    if enough:
        return conclude(db, uid, new, lang)
    for slot in ask:
        new["tries"][slot] = new["tries"].get(slot, 0) + 1
    new["asked"] = ask
    return Turn(text=question(ask, category, lang), state=new)


# ---- the conclusion + the record ---------------------------------------------------------------------------------------------------------------------------
def _signs_text(answers: dict, lang: str) -> str:
    signs = answers.get("signs") or []
    if signs:
        return ("، " if lang in ("fa", "ar") else ", ").join(_t(f"episode.sign.{s}", lang) for s in signs)
    return _t("episode.signs.none", lang) if answers.get("associated") in ("none", "n/a") else _t("episode.unknown", lang)


def record_episode(db: Any, uid: int, state: dict, hyp: str, lang: str, today: Optional[date] = None) -> bool:
    category, answers, name = _cat(str(state.get("cat"))), state.get("answers") or {}, str(state.get("name") or "")
    day = today or he._today()
    before = answers.get("before") or ""
    cause = str(answers.get("cause") or "")
    line = _t("episode.line", lang, date=day.isoformat(), topic=_topic(category, lang), name=name, signs=_signs_text(answers, lang),
              before=_t(f"episode.before.{before}", lang) if before in ("yes", "first") else _t("episode.unknown", lang),
              cause=cause if cause and cause != "unknown" else _t("episode.unknown", lang), hyp=_t(f"medpack.ic.hyp.{hyp}", lang))
    return he.record(db, uid, "symptom", category, line=line, today=day, m=name, on=answers.get("onset"), a=",".join(answers.get("signs") or []) or answers.get("associated"),
                     b=before, c=cause, s=answers.get("severity"), h=hyp)


def conclude(db: Any, uid: int, state: dict, lang: str, today: Optional[date] = None) -> Turn:
    """What Sedi understood + two practical steps + the label sentence + the signals from the user's own history; the episode is recorded."""
    from backend.app.services.medication_care import medicine_answer as ma

    category, answers = _cat(str(state.get("cat"))), state.get("answers") or {}
    name, generic, form = str(state.get("name") or ""), str(state.get("generic") or ""), str(state.get("form") or "")
    hyp = hypothesis(answers, category)
    before_rows = he.entries(db, uid)  # Codex P2, PR 296: an unresolved «not better» episode is judged BEFORE today's episode becomes the newest one
    prolonged = [x for x in he.signals(before_rows, "symptom", category, today) if x[0] == "prolonged"]
    saved = record_episode(db, uid, state, hyp, lang, today)
    rows = he.entries(db, uid) if saved else []
    sigs = prolonged + [x for x in (he.signals(rows, "symptom", category, today) if rows else []) if x[0] != "prolonged"]
    topic = _topic(category, lang)
    if hyp == "illness":
        body = _t(f"medpack.ic.illness.{category}", lang)
    elif hyp == "recurrent":
        body = _t("medpack.ic.recurrent", lang, topic=topic)
    elif hyp == "simple":
        body = _t("medpack.ic.simple", lang, topic=topic, causes=_causes(category, lang))
    else:
        body = _t("medpack.ic.unclear", lang)
    head = [body]
    cause = str(answers.get("cause") or "")
    if cause and cause != "unknown":
        head.append(_t("medpack.ic.cause_noted", lang, cause=cause))
    entry = _entry(generic, name, form)
    if entry is not None and not state.get("nofit_said") and not _fits(entry, category, str(state.get("said") or "")):
        head.insert(0, _nofit(entry, name, category, lang))
    parts = [" ".join(head)]
    for key, data in sigs:
        if key == "recurring":
            parts.append(_t("medpack.ic.sig.recurring", lang, n=_n(int(data["n"]), lang), days=_n(int(data["days"]), lang), topic=topic))
        elif key == "prolonged":
            parts.append(_t("medpack.ic.sig.prolonged", lang, days=_n(int(data["days"]), lang)))
    parts.append(" ".join((_t(f"medpack.care.{category}", lang), _t(f"medpack.food.{category}", lang))))  # R-179: rest + care + exactly what to eat and how much
    kind = _form_kind(form)
    facts = None
    if entry is None:  # a medicine the library does not know: the searched facts give the cautions, exactly as before
        facts = _web_facts(db, ma, generic, name, lang, uid)
        if facts is not None and getattr(facts, "urls", None):  # Codex P2 round 3, PR 296: the pages behind the answer stay askable («how do you know?»)
            try:
                ma.remember_sources(db, uid, name, tuple(facts.urls))
            except Exception:  # noqa: BLE001
                logger.info("symptom_dialogue_sources_skipped")
    with_food = (entry.with_food if entry is not None else (facts is not None and facts.food == "with_food")) and kind == "oral"
    use = None
    if entry is not None and kind != "topical" and _fits(entry, category, str(state.get("said") or "")):  # R-179: the usual adult use TIMES, as the leaflet / a doctor gives them
        use = otc_usage.line(entry.key, form, name, lang, _age(db, uid))
    label = [use or _t("medpack.label.food" if with_food else "medpack.label.plain", lang, name=name)]
    if entry is not None:  # DEBT-PT6-6: the «check you do not have these» comes BEFORE the dose, never after it
        label.insert(0, _t("medpack.cautions", lang, cautions=entry.text("care", lang, otc_knowledge.sex_of(db, uid))))
    elif facts is not None and facts.cautions:
        label.append(_t("medpack.cautions", lang, cautions=("، " if lang in ("fa", "ar") else ", ").join(list(facts.cautions[:4]))))
    parts.append(" ".join(label))
    tail = []
    if hyp in ("illness", "recurrent") or sigs:  # R-179: no doctor sentence for an ordinary, passing complaint - the user asked Sedi and the follow-up question already waits
        tail.append(_t("medpack.doctor", lang))
    if saved:
        tail.append(_t("medpack.ic.recorded", lang, topic=topic))
    if tail:
        parts.append(" ".join(tail))
    return Turn(text="\n\n".join(p for p in parts if p), state=None, done=True)


def _age(db: Any, uid: int) -> Optional[int]:
    """The user's age from the profile (birth year), or None - unknown never blocks the answer (DEBT-R179-2)."""
    try:
        from backend.app.services.i8 import today as td

        age = td._profile(db, uid, he._today()).get("age")
        return int(age) if isinstance(age, int) else None
    except Exception:  # noqa: BLE001
        return None


def _form_kind(form: str) -> str:
    try:
        from backend.app.services.medication_care import otc_knowledge

        return otc_knowledge.form_kind(form)
    except Exception:  # noqa: BLE001
        return "unknown"


def _web_facts(db: Any, ma: Any, generic: str, name: str, lang: str, user_id: Any = None) -> Any:
    try:
        facts = ma.db_.lookup_facts(generic or name, lang, None) or (ma.db_.lookup_facts(name, lang, None) if generic else None)
        facts = ma.safe_facts(facts)
        if facts is not None:
            ma._store_web_facts(db, generic, name, lang, facts, user_id, "symptom_interview")
        return facts
    except Exception:  # noqa: BLE001
        logger.info("symptom_dialogue_facts_skipped")
        return None
