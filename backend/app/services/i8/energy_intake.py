"""R-133 am.2 + am.3 (Javad 2026-12-04): the facts the daily-energy budget needs come OUT OF THE CHAT - Sedi asks ONE question at a time, understands the short
answer, records it DIRECTLY (no «is this right?»), says what she recorded, and the user corrects it in chat if it is wrong. The profile page is not made heavier.

Deterministic (no model call), fail-open (anything unclear = None and the normal conversation runs), stateless: the open question is read from Sedi's own
previous turn in the I7 memory (the same sentinel technique as ``i5/place_prompt.py``).
  * a CALORIE question («امروز چقدر کالری باید بخورم؟») -> the budget, or the next missing question (sex, age, height, weight, then how the day goes, then the goal,
    and - only for a woman who wants to lose weight - the pregnancy question);
  * a SHORT reply to one of those questions IS the answer (answer-binding, R-063): recorded through the existing owners (``knowledge.service.apply_answer`` for
    the profile columns, ``energy_budget.save_profile`` for goal / day / pregnancy) and acknowledged in one sentence;
  * a short, self-contained statement («وزنم ۷۰ کیلو است») is recorded the same way. Longer messages are left to the normal flow (never swallowed).
The words are catalog texts (``today.energy.ask.*`` / ``recorded.*``)."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8 import burn_options as bo
from backend.app.services.i8 import energy_account as ea
from backend.app.services.i8 import energy_budget as eb

logger = logging.getLogger(__name__)

ASK_ORDER = ("sex", "age", "height", "weight", "day", "goal", "pregnant")
FOOD_ASKS = ("allergies",)  # R-133 P2b: asked before any food suggestion (R-008), by ``food_chat``; the answer is bound here like every other
ASK_WINDOW = timedelta(days=1)  # an open question is forgotten a day later
MAX_WORDS = 9  # a short reply / statement; anything longer is a real conversation
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬،", "01234567890123456789.,,")
_NUM = r"(\d{1,4}(?:[.,]\d{1,2})?)"

_ASK_CAL = re.compile(r"(?:کالری|کیلوکالری|انرژی\s*غذا|\bcalories?\b|\bkcal\b|\bcaloric\b|سعرات|سعرة)", re.I)
# a question about ONE FOOD's energy («این غذا چند کالری دارد؟») is not the user's own budget
_FOOD_CAL = re.compile(r"(?:دارد|داره|دارن|دارند|\bhas\b|\bhave\b|\bdoes\b|\bin\s+(?:a|an|the|this|one)\b|یحتوي|تحتوي)", re.I)
# the user's OWN need: «باید / لازم / نیاز / روزانه / امروز / هدف / من», "should / need / daily / target / my", «يجب / أحتاج / اليومي / هدف / لي»
_OWN_NEED = re.compile(
    r"(?:باید|لازم|نیاز|روزانه|امروز|هدف|\bمن\b|\bshould\b|\bneed\b|\bdaily\b|\btarget\b|\bmy\b|يجب|ينبغي|أحتاج|احتاج|اليومي|اليوم|هدف|لي\b)", re.I)
_REMINDER = re.compile(r"(?:یادم|یادآور|\bremind\b|ذكرني|تذكير)", re.I)


# the only words a plain answer to a numeric question may carry (units, «my / is / about», «I am»): anything else is another topic (Codex P2, PR 249)
_ANSWER_WORDS = {
    "age": {"سال", "ساله", "سالمه", "سن", "سنم", "عمر", "عمرم", "هستم", "ام", "م", "من", "حدود", "حدودا", "تقریبا", "years", "year", "old", "yo", "age", "is", "my", "i", "am",
            "about", "around", "سنة", "عاما", "عام", "عمري", "انا", "أنا", "تقريبا", "نحو"},
    "height": {"سانت", "سانتی", "سانتیمتر", "متر", "سم", "قد", "قدم", "طول", "هستم", "ام", "م", "من", "حدود", "حدودا", "تقریبا", "cm", "centimeters", "centimetres", "m", "meter",
               "meters", "metres", "height", "tall", "is", "my", "i", "am", "about", "around", "سنتيمتر", "سنتيمترا", "طولي", "انا", "أنا", "تقريبا", "نحو"},
    "weight": {"کیلو", "کیلوگرم", "وزن", "وزنم", "هستم", "ام", "م", "من", "حدود", "حدودا", "تقریبا", "kg", "kilos", "kilo", "kilograms", "weight", "weigh", "is", "my", "i", "am",
               "about", "around", "كيلو", "كيلوغرام", "كيلوجرام", "وزني", "انا", "أنا", "تقريبا", "نحو"},
}


def _looks_like_answer(item: str, text: str) -> bool:
    """A numeric answer is the number (with its unit / «my … is»), nothing else: «I walked 30 minutes» is not an age, an activity report is not an answer."""
    words = _ANSWER_WORDS.get(item)
    if words is None:
        return True
    tokens = [w.lower() for w in re.findall(r"[^\W\d_]+", text or "")]
    return all(w in words for w in tokens)


def _is_report_like(text: str) -> bool:
    try:
        from backend.app.services.i8 import today as td

        parsed = td.parse_report(text)
        return bool(parsed and parsed.get("activity"))
    except Exception:  # noqa: BLE001
        return False


def _num(text: str) -> Optional[float]:
    m = re.search(_NUM, (text or "").translate(_DIGITS))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


# ---- understanding ---------------------------------------------------------------------------------------------------------------------------------
def parse_sex(text: str) -> Optional[str]:
    t = " ".join((text or "").lower().split())
    female = re.search(r"(?:\bزن\b|زنم|خانم|دختر|\bwoman\b|\bfemale\b|\bgirl\b|\blady\b|امرأة|امراة|أنثى|انثى|بنت)", t)
    male = re.search(r"(?:\bمرد\b|مردم|آقا|اقا|پسر|\bman\b|\bmale\b|\bboy\b|\bguy\b|رجل|ذكر|ولد)", t)
    if female and not male:
        return "female"
    if male and not female:
        return "male"
    return None


def parse_age(text: str) -> Optional[int]:
    """An age in years, or a birth year (Gregorian 19xx / 20xx, Persian 13xx / 14xx) turned into an age."""
    value = _num(text)
    if value is None or value != int(value):
        return None
    n = int(value)
    year = datetime.utcnow().year
    if 1300 <= n <= 1450:
        n = year - (n + 621)
    elif 1900 <= n <= year:
        n = year - n
    return n if eb.AGE_LIMITS[0] <= n <= eb.AGE_LIMITS[1] else None


def parse_height(text: str) -> Optional[float]:
    t = (text or "").translate(_DIGITS)
    value = _num(t)
    if value is None:
        return None
    if 0.9 <= value <= 2.4 and re.search(r"(?:متر|\bm\b|\bmeters?\b|متر\b)", t, re.I) and not re.search(r"(?:سانت|\bcm\b)", t, re.I):
        value *= 100.0
    elif 0.9 <= value <= 2.4:  # «1.75» alone is a height in metres
        value *= 100.0
    return float(round(value)) if eb.HEIGHT_LIMITS[0] <= value <= eb.HEIGHT_LIMITS[1] else None


def parse_weight(text: str) -> Optional[float]:
    value = _num(text)
    return round(value, 1) if value is not None and eb.WEIGHT_LIMITS[0] <= value <= eb.WEIGHT_LIMITS[1] else None


def parse_day(text: str) -> Optional[str]:
    t = " ".join((text or "").lower().split())
    if re.search(r"(?:کار\s*بدنی|سنگین|کارگر|ساختمان|\bmanual\b|\bphysical(?:ly)?\b|\blabou?r\b|\bheavy\b|\bconstruction\b|جسدي|شاق|عامل)", t):
        return "hard"
    if re.search(r"(?:سرپا|ایستاده|در\s*حرکت|راه\s*می|فروشنده|\bstanding\b|\bon\s+my\s+feet\b|\bwalking\b|\bactive\b|واقف|متحرك|أتحرك|اتحرك)", t):
        return "stand"
    if re.search(r"(?:نشسته|پشت\s*میز|کارمند|اداری|\bdesk\b|\bsitting\b|\boffice\b|\bsedentary\b|\bseated\b|مكتب|جالس|أجلس|اجلس)", t):
        return "sit"
    return None


_NEG_GOAL = re.compile(
    r"(?:\b(?:not|no|never|don['’]t|do\s+not|dont|without)\b[^,.;]{0,25}?(?:lose|slim|cut|diet|gain|bulk|muscle)\w*|"
    r"(?:نمی\s*[‌ ]?(?:خوام|خواهم)|نه|بدون)[^،,.]{0,25}?(?:لاغر|کاهش|افزایش|چاق|عضله)\S*|"
    r"(?:لا|لست|لم)\s+(?:أريد|اريد|أرغب)?[^،,.]{0,25}?(?:إنقاص|انقاص|أخسر|اخسر|زيادة|أزيد|ازيد))",
    re.I,
)


def parse_goal(text: str) -> Optional[str]:
    t = " ".join((text or "").lower().split())
    t = _NEG_GOAL.sub(" ", t)  # «I do not want to lose weight» / «maintain, not lose» - a refused goal is never chosen (Codex P2, PR 249)
    if re.search(r"(?:لاغر|کاهش\s*وزن|وزن\s*(?:کم|کمتر)|چربی|\blose\b|\bslim\b|\bcut(?:ting)?\b|\bdiet\b|إنقاص|انقاص|أخسر|اخسر|نحافة)", t):
        return "lose"
    if re.search(r"(?:افزایش\s*وزن|چاق\s*شم|وزن\s*بگیرم|عضله|حجم|\bgain\b|\bbulk\b|\bmuscle\b|زيادة\s*الوزن|زيادة|أزيد|ازيد)", t):
        return "gain"
    if re.search(r"(?:حفظ|ثابت|همین|فرقی\s*نمی|\bmaintain\b|\bkeep\b|\bstay\b|\bsame\b|الحفاظ|ثابت|كما\s*هو)", t):
        return "maintain"
    return None


def parse_yes_no(text: str) -> Optional[bool]:
    t = " ".join((text or "").lower().split())
    if re.search(r"(?:نیستم|نه\b|خیر|\bno\b|\bnot\b|\bnope\b|لست|\bلا\b)", t):
        return False
    if re.search(r"(?:بله|آره|اره|هستم|باردارم|حامله|\byes\b|\byeah\b|\bpregnant\b|\bi\s+am\b|نعم|أجل|حامل)", t):
        return True
    return None


def parse_allergies(text: str) -> Optional[str]:
    """The allergy answer: the user's own words when they name an allergen / a food, «none» when they say they have none; None = not an answer."""
    from backend.app.services.i8 import plan_composer as pc

    t = " ".join((text or "").split())
    if not t or "?" in t or "؟" in t:
        return None
    if pc.parse_allergens(t):
        return t[:160]
    if re.search(r"(?:ندارم|نه\b|خیر|هیچ|\bnone\b|\bno\b|\bnothing\b|\bnope\b|لا\s+(?:يوجد|أعاني|اعاني)|\bلا\b)", t, re.I):
        return "none"
    return None


_PARSERS = {"allergies": parse_allergies, "sex": parse_sex, "age": parse_age, "height": parse_height, "weight": parse_weight, "day": parse_day, "goal": parse_goal, "pregnant": parse_yes_no}

# a short self-contained statement (any wording of «my weight is 70 kg» ...), recorded without having been asked
_STATEMENTS = (
    ("weight", re.compile(r"(?:وزنم|وزن\s*من|\bi\s+weigh\b|\bmy\s+weight\s+is\b|وزني)\s*(?:حدود\s*|about\s*|around\s*)?" + _NUM + r"|" + _NUM + r"\s*(?:کیلو(?:گرم)?|kg|kilos?)\s*(?:هستم|ام|م)\b", re.I)),
    ("height", re.compile(r"(?:قدم|قد\s*من|\bmy\s+height\s+is\b|\bi\s+am\s+" + _NUM + r"\s*cm\b|طولي)\s*(?:حدود\s*|about\s*)?" + _NUM + r"?", re.I)),
    ("age", re.compile(_NUM + r"\s*(?:ساله|years?\s*old|سنة|عاما)\s*(?:هستم|ام|م)?|(?:سنم|\bi\s+am\s+" + _NUM + r"\s*(?:years?\s*old)?|عمري)\s*" + _NUM + r"?", re.I)),
)


_POUNDS = re.compile(r"(?:\blbs?\b|\bpounds?\b|پوند|رطل)", re.I)
_UNSUPPORTED_LENGTH = re.compile(r"(?:\bfeet\b|\bfoot\b|\bft\b|\binch(?:es)?\b|اینچ|فوت|قدم\s+و)", re.I)


def _value_of(item: str, match: "re.Match", text: str) -> Optional[Any]:
    """The value of THIS matched statement (never the first number of the whole message - Codex P2, PR 249), with its unit honoured."""
    numbers = [g for g in match.groups() if g]
    if not numbers:
        return None
    n = float(numbers[0].replace(",", "."))
    if item == "weight":
        if _POUNDS.search(text):
            n *= 0.45359237  # pounds -> kilograms
        return round(n, 1) if eb.WEIGHT_LIMITS[0] <= n <= eb.WEIGHT_LIMITS[1] else None
    if item == "height":
        if _UNSUPPORTED_LENGTH.search(text):
            return None  # never a guess: feet / inches are not centimetres
        if 0.9 <= n <= 2.4:
            n *= 100.0
        return float(round(n)) if eb.HEIGHT_LIMITS[0] <= n <= eb.HEIGHT_LIMITS[1] else None
    if item == "age":
        return parse_age(numbers[0])
    return None


def _statements(text: str) -> list:
    """[(item, value), ...] of a short first-person statement («I am 30, my weight is 70 kg» gives both); [] when it is not one."""
    t = " ".join((text or "").split())
    t = re.sub(r"^(?:نه|خیر|no|nope|لا)[\s,،.!]+", "", t, flags=re.I)  # «نه، وزنم ۷۲ است» = a correction, not a negation
    if len(t.split()) > MAX_WORDS or "?" in t or "؟" in t or eb._NOT_SELF.search(t):  # not a question, not a negation, not about another person (Codex P2, PR 249)
        return []
    out = []
    for item, rx in _STATEMENTS:
        m = rx.search(t.translate(_DIGITS))
        if m:
            value = _value_of(item, m, t)
            if value is not None:
                out.append((item, value))
    return out


# ---- the open question (Sedi's own previous turn) ------------------------------------------------------------------------------------------------
def _squash(text: Optional[str]) -> str:
    return re.sub(r"[\W_]+", "", (text or "").lower())


def asked_item(reply: Optional[str]) -> Optional[str]:
    """Which question (if any) Sedi's reply ``reply`` was: matched on the opening words of the catalog ask text (robust to later typography)."""
    body = _squash(reply)
    if not body:
        return None
    for item in ASK_ORDER + FOOD_ASKS:
        for lang in ("fa", "ar", "en"):
            for variant in sedi_copy.variants(f"today.energy.ask.{item}", lang):
                head = _squash(variant)[:16]
                if head and head in body:
                    return item
    return None


def _open_question(db: Any, user_id: int) -> Optional[str]:
    """The item Sedi asked in her MOST RECENT turn (within a day), else None; nothing when memory.read is not granted."""
    try:
        from backend.app.services.i5.place_prompt import _recent_rows

        rows = _recent_rows(db, user_id, datetime.utcnow() - ASK_WINDOW)
        if not rows:
            return None
        row = rows[0]  # newest first = the previous turn (the current message is not stored yet)
        return asked_item(getattr(row, "sedi_response", None))
    except Exception:  # noqa: BLE001 - no memory read = no open question; the calorie question and short statements still work
        return None


# ---- recording (through the existing owners) ------------------------------------------------------------------------------------------------------
def _record(db: Any, user_id: int, item: str, value: Any, lang: str = "fa") -> None:
    from backend.app.services.knowledge.service import apply_answer

    if item == "allergies":  # the ONE owner of the allergy answer: the I6 intake fact the plan composer already reads (consent-gated)
        from backend.app.services.i8 import plan_builder as pb

        pb._write(db, user_id, "allergies", pb._NO_ALLERGY[lang if lang in pb._NO_ALLERGY else "fa"] if value == "none" else str(value))
        return

    if item == "sex":
        apply_answer(db, user_id, "sex", value)
    elif item == "age":
        apply_answer(db, user_id, "birth_year", datetime.utcnow().year - int(value))
    elif item == "height":
        apply_answer(db, user_id, "height_cm", int(value))
    elif item == "weight":
        apply_answer(db, user_id, "weight_kg", float(value))
    elif item == "day":
        eb.save_profile(db, user_id, {"day": value})
    elif item == "goal":
        eb.save_profile(db, user_id, {"goal": value})
    elif item == "pregnant":
        eb.save_profile(db, user_id, {"pregnant": bool(value)})


def _shown(item: str, value: Any, lang: str) -> str:
    if item == "allergies":
        return sedi_copy.t("today.energy.value.allergies.none", lang) if value == "none" else str(value)
    if item == "weight":
        return f"{value:g}"
    if item in ("sex", "day", "goal"):
        return sedi_copy.t(f"today.energy.value.{item}.{value}", lang)
    if item == "pregnant":
        return sedi_copy.t(f"today.energy.value.pregnant.{'yes' if value else 'no'}", lang)
    return str(int(value))


def _ack(item: str, value: Any, lang: str) -> str:
    return sedi_copy.t(f"today.energy.recorded.{item}", lang, value=_shown(item, value, lang))


def _ask(item: str, lang: str) -> str:
    return sedi_copy.t(f"today.energy.ask.{item}", lang)


# ---- what is still missing -----------------------------------------------------------------------------------------------------------------------
def next_item(energy: dict, stored: dict, *, skip: Optional[str] = None) -> Optional[str]:
    """The next question in ASK_ORDER: a missing profile fact first, then (only once the number exists) the day pattern, the goal, and the pregnancy answer
    for a woman who wants to lose weight. ``skip`` = the question that was just asked and not answered (never repeated back to back)."""
    needs = list(energy.get("needs") or [])
    for item in ("sex", "age", "height", "weight"):
        if item in needs and item != skip:
            return item
    if needs:
        return None  # an implausible stored value ("check"): the generic line explains
    if stored.get("day") is None and skip != "day":
        return "day"
    if not stored.get("goal_set") and skip != "goal":
        return "goal"
    if stored.get("goal") == "lose" and stored.get("pregnant") is None and "pregnancy_unknown" in (energy.get("guard") or []) and skip != "pregnant":
        return "pregnant"
    return None


def is_calorie_question(text: str) -> bool:
    return bool(_ASK_CAL.search(text) and _OWN_NEED.search(text) and not _FOOD_CAL.search(text) and not _REMINDER.search(text))


def _answer(db: Any, user_id: int, lang: str, *, prefix: str = "", skip: Optional[str] = None) -> Optional[str]:
    from backend.app.services.i8 import today as td

    state = td.today_state(db, int(user_id), lang)
    energy = state.get("energy")
    line = state.get("energy_line") or ""
    if not isinstance(energy, dict):
        return (prefix + line).strip() or None
    stored = eb.get_profile(db, user_id)
    item = next_item(energy, stored, skip=skip) if energy.get("state") != "withheld" else None
    if energy.get("state") == "needs" and item:
        return (prefix + _ask(item, lang)).strip()
    text = (prefix + line).strip()
    if item:
        text += "\n\n" + _ask(item, lang)
    return text or None


# ---- R-133 P2a: the burn options and the exercise share ----------------------------------------------------------------------------------------------
def _burn_answer(db: Any, user_id: int, text: str, lang: str) -> Optional[str]:
    """The real «how» options for the kcal the user named, else for today's burn target left; never a number for a child / an eating-disorder signal."""
    from datetime import date

    from backend.app.services.i8 import body_model as bm
    from backend.app.services.i8 import today as td

    if bm.eating_disorder_signs(text):
        return sedi_copy.t("today.energy.withheld.ed", lang)
    state = td.today_state(db, int(user_id), lang)
    energy = state.get("energy") or {}
    if energy.get("state") == "withheld":
        return sedi_copy.t("today.energy.withheld." + ("ed" if "ed" in (energy.get("guard") or []) else "child"), lang)
    day = date.fromisoformat(state["day"]) if state.get("day") else date.today()
    prof = td._profile(db, int(user_id), day)
    if not prof.get("weight_kg"):
        return _ask("weight", lang)
    kcal = bo.kcal_in(text) or ((state.get("account") or {}).get("burn") or {}).get("left_kcal")
    opts = bo.options(prof["weight_kg"], kcal, prof.get("stage"), preferred=bo.preferred_activities(db, int(user_id), day),
                      scale=bo.feedback_scale(db, int(user_id), day))
    return bo.line(opts, kcal, lang)


def _share_wish(db: Any, user_id: int, text: str, lang: str) -> Optional[str]:
    direction = ea.share_change(text)
    if not direction or _is_report_like(text):  # «I did more exercise today: walked 30 min» is a report for the ledger, not a wish (Codex P2, PR 250 round 2)
        return None
    new = ea.apply_share_change(db, int(user_id), direction)
    if new is None:
        return sedi_copy.t("today.account.share_limit", lang)
    ack = sedi_copy.t("today.account.share_up" if direction > 0 else "today.account.share_down", lang, pct=int(round(new * 100)))
    return _answer(db, user_id, lang, prefix=ack + "\n\n")


# ---- the entry point (called from today_chat) ---------------------------------------------------------------------------------------------------
def handle(db: Any, user_id: int, text: str, lang: str) -> Optional[str]:
    """Sedi's deterministic answer for the energy conversation, or None (not for this module / unclear)."""
    try:
        wish = _share_wish(db, user_id, text, lang)  # R-133 P2a: «more / less exercise» (a statement) moves the exercise part of a reduction
        if wish:
            return wish
        if bo.is_burn_question(text):  # R-133 P2a: «how do I burn N kcal / which exercise» -> REAL options fitted to the user
            return _burn_answer(db, user_id, text, lang)
        words = len(text.split())
        open_item = _open_question(db, user_id) if words <= MAX_WORDS else None
        bound = None
        if open_item and "?" not in text and "؟" not in text and not _is_report_like(text) and (open_item not in _ANSWER_WORDS or _looks_like_answer(open_item, text)):
            value = _PARSERS[open_item](text)
            if value is not None:
                bound = (open_item, value)
            elif open_item in ("age", "height", "weight") and _num(text) is not None:  # a number that cannot be right: ask again, never record
                return sedi_copy.t("today.energy.recheck", lang) + " " + _ask(open_item, lang)
        statements = [bound] if bound else _statements(text)
        if statements:
            for item, value in statements:
                _record(db, user_id, item, value, lang)
            acks = " ".join(_ack(item, value, lang) for item, value in statements)
            if not bound and not is_calorie_question(text):  # a statement outside the energy conversation: recorded and acknowledged, nothing more
                return acks
            return _answer(db, user_id, lang, prefix=acks + "\n\n")
        if is_calorie_question(text):
            from backend.app.services.i8 import body_model as bm

            if bm.eating_disorder_signs(text):  # the current message's own signal withholds the number even if it cannot be stored (Codex P1, PR 249)
                return sedi_copy.t("today.energy.withheld.ed", lang)
            return _answer(db, user_id, lang, skip=open_item)
        return None
    except Exception:  # noqa: BLE001
        logger.info("energy_intake_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
