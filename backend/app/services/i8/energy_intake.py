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
BODY_ITEMS = ("sex", "age", "height", "weight")  # R-170: the body facts one cluster question asks for together
MAX_WORDS_BODY = 24  # the answer to the cluster question is longer than a one-number reply («۴۰ ساله، قدم ۱۸۳ سانت و وزنم ۹۵ کیلو است»)
WEIGHT_STALE_DAYS = 28  # R-170 am.1: weight is a care fact - a value older than four weeks is confirmed once before it feeds a plan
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


def _head_in(key: str, body: str) -> bool:
    for lang in ("fa", "ar", "en"):
        for variant in sedi_copy.variants(key, lang):
            head = _squash(variant)[:16]
            if head and head in body:
                return True
    return False


def asked_item(reply: Optional[str]) -> Optional[str]:
    """Which question (if any) Sedi's reply ``reply`` was: matched on the opening words of the catalog ask text (robust to later typography)."""
    body = _squash(reply)
    if not body:
        return None
    if _head_in("today.energy.ask.body", body):  # R-170: the cluster question (age + height + weight asked together)
        return "body"
    if _head_in("today.energy.ask.weight_again", body):  # R-170 am.1: «the last weight you told me was ... how much now?» is the weight question
        return "weight"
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


# ---- R-170: ONE question for the whole body topic (age + height + weight) --------------------------------------------------------------------------
def _join(parts: list, lang: str) -> str:
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    comma, and_ = ("، ", " و ") if lang in ("fa", "ar") else (", ", " and ")
    return comma.join(parts[:-1]) + and_ + parts[-1]


def body_question(missing: list, lang: str) -> str:
    """The ONE question that asks every still-missing body fact together (never a fact Sedi already holds)."""
    wanted = [i for i in BODY_ITEMS if i in missing]
    items = [sedi_copy.t(f"today.energy.body.item.{i}", lang) for i in wanted]
    example = [sedi_copy.t(f"today.energy.body.example.{i}", lang) for i in wanted]
    return sedi_copy.t("today.energy.ask.body", lang, items=_join(items, lang), example=("، " if lang in ("fa", "ar") else ", ").join(example))


def _ask_for(item: str, needs: list, lang: str) -> str:
    """The question for ``item``: when two or more body facts are missing they are asked together; one missing = its own short question."""
    if item in BODY_ITEMS:
        missing = [i for i in BODY_ITEMS if i in needs]
        if len(missing) >= 2:
            return body_question(missing, lang)
    return _ask(item, lang)


_UNIT = {
    "age": r"(?:سال(?:ه|م)?(?!\w)|سنم(?!\w)|سنة|عاما|(?<![a-z])years?(?![a-z])|(?<![a-z])yrs?(?![a-z])|(?<![a-z])y/?o(?![a-z]))",
    "height": r"(?:سانتی\s*متر|سانتیمتر|سانت(?!\w)|(?<!\w)سم(?!\w)|(?<![a-z])cm(?![a-z])|centimet(?:er|re)s?|سنتيمتر|سنتم|(?<!\w)متر(?!\w)|(?<![a-z])m(?![a-z])|(?<![a-z])metres?(?![a-z])|(?<![a-z])meters?(?![a-z]))",
    "weight": r"(?:کیلو(?:گرم)?|(?<![a-z])kgs?(?![a-z])|(?<![a-z])kilos?(?![a-z])|kilograms?|كيلو(?:غرام|جرام)?|كغ|كج)",
}
_PRE = {
    "age": r"(?:(?<!\w)سن(?:م)?(?!\w)|(?<!\w)عمر(?:م|ي)?(?!\w)|(?<![a-z])age(?![a-z]))",
    "height": r"(?:(?<!\w)قد(?:م)?(?!\w)|(?<!\w)طول(?:ي)?(?!\w)|(?<![a-z])height(?![a-z])|(?<![a-z])tall(?![a-z]))",
    "weight": r"(?:(?<!\w)وزن(?:م|ي)?(?!\w)|(?<![a-z])weigh(?:t|s)?(?![a-z]))",
}
_NUMBER = r"(\d{1,3}(?:[.,]\d{1,2})?)"


def _as_item(item: str, raw: str, text: str) -> Optional[Any]:
    """The plausible value of a number for a body item (unit honoured), else None."""
    try:
        n = float(raw.replace(",", "."))
    except ValueError:
        return None
    if item == "age":
        return parse_age(raw) if n == int(n) else None
    if item == "height":
        if _UNSUPPORTED_LENGTH.search(text):
            return None
        if 0.9 <= n <= 2.4:
            n *= 100.0
        return float(round(n)) if eb.HEIGHT_LIMITS[0] <= n <= eb.HEIGHT_LIMITS[1] else None
    if item == "weight":
        if _POUNDS.search(text):
            n *= 0.45359237
        return round(n, 1) if eb.WEIGHT_LIMITS[0] <= n <= eb.WEIGHT_LIMITS[1] else None
    return None


def parse_body(text: str, missing: Optional[list] = None) -> list:
    """[(item, value), ...] of ONE reply that gives several body facts («۴۰ ساله، ۱۸۳ سانت، ۹۵ کیلو», «I am 40, 183 cm, 95 kg», «قدم ۱۸۳ و وزنم ۹۵»). Numbers with a unit or a
    «my age / height / weight» label are bound to that fact; leftover bare numbers are bound only when they fit the open facts uniquely (a plausible range each,
    the order of the question first). Anything ambiguous is left out: Sedi asks only for what is still missing, never records a guess."""
    wanted = [i for i in BODY_ITEMS if (missing is None or i in missing)]
    t = " ".join((text or "").split()).translate(_DIGITS)
    out: dict = {}
    taken: list = []
    if "sex" in wanted:
        sex = parse_sex(text)
        if sex:
            out["sex"] = sex
    for item in ("age", "height", "weight"):
        if item not in wanted:
            continue
        for rx in (_NUMBER + r"\s*" + _UNIT[item], _PRE[item] + r"\D{0,12}?" + _NUMBER):
            m = re.search(rx, t, re.I)
            if m:
                value = _as_item(item, m.group(1), t)
                if value is not None:
                    out[item] = value
                    taken.append(m.span(1))
                    break
    open_items = [i for i in ("age", "height", "weight") if i in wanted and i not in out]
    if open_items:
        bare = [m for m in re.finditer(r"(?<![\d.,])" + _NUMBER + r"(?![\d])", t) if not any(s <= m.start(1) < e for s, e in taken)]
        numbers = [m.group(1) for m in bare]
        if len(numbers) == len(open_items):
            from itertools import permutations

            valid = [p for p in permutations(numbers, len(open_items)) if all(_as_item(i, n, t) is not None for i, n in zip(open_items, p))]
            pick = valid[0] if valid and (len(valid) == 1 or tuple(numbers) in valid) else None
            if pick is not None and (tuple(numbers) in valid):
                pick = tuple(numbers)  # the order of the question wins when it is plausible
            if pick is not None:
                for item, n in zip(open_items, pick):
                    out[item] = _as_item(item, n, t)
    return [(i, out[i]) for i in BODY_ITEMS if i in out]


def _ack_many(statements: list, lang: str) -> str:
    """ONE acknowledgement for several recorded facts (not one «recorded ... if wrong tell me» sentence per fact)."""
    if len(statements) == 1:
        item, value = statements[0]
        return _ack(item, value, lang)
    facts = []
    for item, value in statements:
        key = f"today.energy.fact.{item}"
        facts.append(sedi_copy.t(key, lang, value=_shown(item, value, lang)) if item in ("age", "height", "weight") else _shown(item, value, lang))
    return sedi_copy.t("today.energy.recorded.many", lang, facts=_join(facts, lang))


def _missing_body(db: Any, user_id: int, lang: str) -> list:
    """The body facts Sedi does not hold yet (the energy owner's own «needs»)."""
    try:
        from backend.app.services.i8 import today as td

        energy = (td.today_state(db, int(user_id), lang) or {}).get("energy") or {}
        return [i for i in BODY_ITEMS if i in list(energy.get("needs") or [])]
    except Exception:  # noqa: BLE001
        return []


# ---- R-170 am.1: weight is a care fact - Sedi learns it from the conversation and keeps its history ----------------------------------------------------
_WEIGHT_MENTION = re.compile(
    r"(?<!\w)(?:وزنم|وزن\s*من|وزن\s*الانم|my\s+weight|i\s+weigh(?:ed)?|وزني)[^\d؟?]{0,25}?" + _NUMBER + r"\s*(?:کیلو(?:گرم)?|kgs?|kilos?|كيلو|كغ|lbs?|pounds?|پوند)?", re.I)
_WEIGHT_GOAL = re.compile(
    r"(?:هدف|می\s*[‌ ]?خوا(?:م|هم)|میخوا(?:م|هم)|بشه|بشود|بشم|برسم|برسد|برسه|دوست\s*دارم|\btarget\b|\bgoal\b|\bwant\b|\bwish\b|\breach\b|\bwould\s+like\b|\bhope\b|أريد|اريد|أتمنى)", re.I)
_WEIGHT_PAST = re.compile(r"(?:قبلاً|قبلا|پارسال|سال\s*پیش|ماه\s*پیش|هفته\s*پیش|قبل\s*از|\bused\s+to\b|\blast\s+(?:year|month|week)\b|\bago\b|\bbefore\b|\bwas\b|بود|بودم|كان|كنت)", re.I)
_OTHER_PERSON = re.compile(
    r"(?:\bhe\b|\bshe\b|\bthey\b|\bhis\b|\bher\b|\bmy\s+(?:friend|sister|brother|son|daughter|wife|husband|mother|mom|father|dad|child|kid|boyfriend|girlfriend|partner|colleague)\b|"
    r"دوستم|خواهرم|برادرم|پسرم|دخترم|همسرم|مادرم|پدرم|همکارم|او\s|اون\s|ابني|ابنتي|صديقي|أختي|أخي|زوجتي|زوجي|أمي|أبي|هو\s|هي\s)", re.I)
_WEIGHT_NOW = re.compile(r"(?:امروز|الان|اکنون|همین\s*حالا|صبح|\btoday\b|\bnow\b|\bthis\s+morning\b|اليوم|الآن|الان)", re.I)


def weight_mention(text: str) -> Optional[float]:
    """The weight (kg) the user states about THEMSELVES NOW inside any message, however long («امروز رفتم باشگاه و وقتی وزن کردم، وزنم ۹۲ بود»); None for a goal, a past
    value, a question, another person or an implausible number. With several mentions every marker («last year», «now», «I want») belongs to the NEAREST mention
    and the LAST valid one wins («last year 90 kg, now 80 kg» = 80)."""
    t = " ".join((text or "").split()).translate(_DIGITS)
    found = list(_WEIGHT_MENTION.finditer(t))
    chosen = None
    for i, m in enumerate(found):
        window_start, window_end = max(0, m.start() - 40), m.end() + 40

        def mine(rx):
            for hit in rx.finditer(t, window_start, window_end):
                centre = (hit.start() + hit.end()) / 2
                nearest = min(range(len(found)), key=lambda k: 0 if found[k].start() <= centre <= found[k].end() else min(abs(centre - found[k].start()), abs(centre - found[k].end())))
                if nearest == i:
                    return True
            return False

        window = t[window_start:window_end]
        if "?" in window or "؟" in window or mine(eb._NOT_SELF) or mine(_WEIGHT_GOAL):
            continue
        if mine(_WEIGHT_PAST) and not mine(_WEIGHT_NOW):
            continue
        chosen = m
    if chosen is None:
        return None
    m = chosen
    try:
        n = float(m.group(1).replace(",", "."))
    except ValueError:
        return None
    if _POUNDS.search(m.group(0)):
        n *= 0.45359237
    return round(n, 1) if eb.WEIGHT_LIMITS[0] <= n <= eb.WEIGHT_LIMITS[1] else None


def watch_weight(db: Any, user_id: int, text: str, lang: str = "fa") -> Optional[float]:
    """Record a weight the user mentions in a LONG message (the short statement path records its own); silent, fail-open. The profile + the dated ledger keep it."""
    try:
        if len((text or "").split()) <= MAX_WORDS:
            return None
        kg = weight_mention(text)
        if kg is None:
            return None
        _record(db, int(user_id), "weight", kg, lang)
        return kg
    except Exception:  # noqa: BLE001
        logger.info("weight_watch_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None


def last_weight(db: Any, user_id: int) -> Optional[tuple]:
    """(kg, days ago) of the newest weight in the dated ledger, else None."""
    try:
        from backend.app.services.i8 import today as td

        day = td._local_today(db, int(user_id), None)
        rows = td._rows(db, int(user_id), td.LEDGER_WEIGHT, day - timedelta(days=730), day)
        if not rows:
            return None
        last = rows[-1]
        return float(last["kg"]), max(0, (day - last["_day"]).days)
    except Exception:  # noqa: BLE001
        return None


def stale_weight(db: Any, user_id: int) -> Optional[tuple]:
    """(kg, days) when the newest known weight is older than ``WEIGHT_STALE_DAYS`` (then it is confirmed once), else None."""
    got = last_weight(db, user_id)
    return got if got and got[1] > WEIGHT_STALE_DAYS else None


def weight_again_question(kg: float, days: int, lang: str) -> str:
    return sedi_copy.t("today.energy.ask.weight_again", lang, kg=f"{kg:g}", days=int(days))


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
    needs = list(energy.get("needs") or [])
    if energy.get("state") == "needs" and item:
        return (prefix + _ask_for(item, needs, lang)).strip()  # R-170: two or more missing body facts are ONE question
    text = (prefix + line).strip()
    if item:
        text += "\n\n" + _ask_for(item, needs, lang)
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
        open_item = _open_question(db, user_id) if words <= MAX_WORDS_BODY else None
        if open_item != "body" and words > MAX_WORDS:
            open_item = None
        bound = None
        body_got: list = []
        if open_item == "body" and "?" not in text and "؟" not in text and not _is_report_like(text) and not _OTHER_PERSON.search(text):  # R-170: the ONE cluster question - every fact the reply gives is recorded
            missing = _missing_body(db, user_id, lang) or list(BODY_ITEMS)
            body_got = parse_body(text, missing)
            if not body_got and _num(text) is not None:  # numbers that fit nothing: ask again for the still-missing facts only, never record a guess
                return sedi_copy.t("today.energy.recheck", lang) + " " + body_question(missing, lang)
        elif open_item and open_item != "body" and "?" not in text and "؟" not in text and not _is_report_like(text) and (open_item not in _ANSWER_WORDS or _looks_like_answer(open_item, text)):
            value = _PARSERS[open_item](text)
            if value is not None:
                bound = (open_item, value)
            elif open_item in ("age", "height", "weight") and _num(text) is not None:  # a number that cannot be right: ask again, never record
                return sedi_copy.t("today.energy.recheck", lang) + " " + _ask(open_item, lang)
        statements = body_got or ([bound] if bound else _statements(text))
        if statements:
            for item, value in statements:
                _record(db, user_id, item, value, lang)
            acks = _ack_many(statements, lang)
            if not (bound or body_got) and not is_calorie_question(text):  # a statement outside the energy conversation: recorded and acknowledged, nothing more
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
