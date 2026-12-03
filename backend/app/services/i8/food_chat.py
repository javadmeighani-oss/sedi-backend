"""R-133 P2b (Javad 2026-12-04, am.4/am.7): the FOOD side of the energy account IN THE CHAT - report-first and «what should I eat?».

Deterministic (no model), before the orchestrator, fail-open (anything unclear = None and the normal conversation runs):
  * MEAL REPORT - «ناهار قورمه سبزی با برنج خوردم» / "I had two eggs and a banana" / «أكلت تفاحة»: a first-person, PAST, TODAY statement that names foods of the table is recorded
    ONCE in the ledger (``today.log_meal``, channel chat) with its approximate kcal, and Sedi answers with what she recorded and where the day stands against the intake range.
  * EAT QUESTION - «چی بخورم؟» / "what should I eat?" / «ماذا آكل؟» (with or without «۲۰۰ کالری»): REAL foods and portions that fill the kcal still open today (or the figure
    named), never an allergen the user told us (the allergy question is asked first, R-008), the user's own foods first.
Nothing is said or logged for a withheld state (an eating-disorder signal, a child): Sedi talks, never counts."""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8 import food_energy as fe

logger = logging.getLogger(__name__)

_EAT_VERBS = re.compile(
    r"(?:خوردم|خوردیم|نوشیدم|نوشیدیم|میل\s*کردم|صرف\s*کردم|خورده\s*ام|خورده‌ام|"
    r"\b(?:i|we)(?:'ve|\s+have|\s+just)?\s+(?:just\s+)?(?:ate|had|eaten|drank|drunk|finished)\b|^\s*(?:today\s+|just\s+)?(?:ate|had|drank)\b|"
    r"أكلت|اكلت|أكلنا|تناولت|شربت|شربنا)", re.I)
_EAT_Q = re.compile(
    r"(?:(?:چی|چه\s*چیز(?:ی)?|چه\s*غذا(?:یی)?|چه\s*خوراک(?:ی)?|چه\s*میوه(?:ای)?|چه\s*میان\s*[‌ ]?وعده(?:ای)?)\s*(?:را\s*|رو\s*)?(?:بخورم|بخوریم|مصرف\s*کنم|میل\s*کنم)|"
    r"(?:پیشنهاد|پیشنهادت|پیشنهادتون).{0,25}(?:غذا|خوراک|خوردن|بخورم)|"
    r"(?:پیشنهاد|پیشنهادت).{0,25}(?:صبحانه|ناهار|شام|عصرانه|عصرونه|میان\s*[‌ ]?وعده)|(?:صبحانه|ناهار|شام|عصرانه|عصرونه)\s*(?:چی|چه)\s*(?:پیشنهاد|چیزی)|"
    r"(?:چه|چی)\s*(?:نوشیدنی|چای|قهوه)(?:ای|یی)?\s*(?:را\s*|رو\s*)?(?:بنوشم|بخورم|بخوریم|مصرف\s*کنم)|(?:نوشیدنی).{0,20}پیشنهاد|پیشنهاد.{0,20}نوشیدنی|"
    r"\bwhat\b.{0,30}\b(?:eat|have|snack\s+on)\b|\b(?:suggest|recommend)\b.{0,25}\b(?:food|meal|eat|snack|breakfast|lunch|dinner|drink|beverage)\b|\b(?:what|which)\b.{0,25}\b(?:drink|beverage)\b|"
    r"ماذا\s+(?:أشرب|اشرب)|(?:اقترح|اقتراحك).{0,25}(?:مشروب|فطور|غداء|عشاء)|"
    r"(?:ماذا|ما\s+الذي).{0,25}(?:آكل|اكل|أتناول|اتناول)|(?:اقترح|اقتراحك).{0,25}(?:طعام|وجبة|آكل|اكل))", re.I)
_SLOTS = (("breakfast", r"(?:صبحانه|breakfast|فطور|إفطار)"), ("lunch", r"(?:نهار|ناهار|lunch|غداء|غذاء)"), ("dinner", r"(?:شام|dinner|supper|عشاء)"),
          ("snack", r"(?:میان\s*[‌ ]?وعده|عصرانه|عصرونه|snack|afternoon\s+tea|tea\s*time|وجبة\s+خفيفة|وجبة\s+عصرية)"))
_DRINK_Q = re.compile(
    r"(?:(?:چه|چی)\s*(?:نوشیدنی|چای|قهوه)|نوشیدنی.{0,20}پیشنهاد|پیشنهاد.{0,20}نوشیدنی|\b(?:drink|beverage)s?\b|ماذا\s+(?:أشرب|اشرب)|مشروب)", re.I)
SLOT_SHARE = {"breakfast": 0.25, "lunch": 0.35, "dinner": 0.30, "snack": 0.12}  # the part of the day's range a time of the day usually takes
_SLOT_WORDS = re.compile(r"(?:ال)?(?:غداء|غذاء|عشاء|فطور|إفطار|وجبة)", re.I)
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _slot(text: str) -> Optional[str]:
    for slot, rx in _SLOTS:
        if re.search(rx, text, re.I):
            return slot
    return None


def is_meal_report(text: str) -> bool:
    """A first-person PAST eating statement (not a question, a wish, a negation, another person, another day, a reminder) that names at least one table food."""
    from backend.app.services.i8 import today_chat as tc

    t = " ".join((text or "").split())
    if not t or "?" in t or "؟" in t or not _EAT_VERBS.search(t):
        return False
    plain = fe.strip_foods(_SLOT_WORDS.sub(" ", t))  # «الغداء / lunch / ناهار» are meal names here, not «غدا» (tomorrow); «ماهی» is not «ماه» (month), «سالاد» is not «سال» (year)
    if tc._OTHER.search(t) or tc._NOT_REPORT.search(plain) or re.search(r"(?:نخوردم|نخوردیم|نخورده|\bdidn['’]t\b|\bdid\s+not\b|لم\s+(?:آكل|اكل))", t, re.I):
        return False
    return bool(fe.find(t))


def is_eat_question(text: str) -> bool:
    t = " ".join((text or "").split())
    return bool(t and _EAT_Q.search(t) and not re.search(r"(?:یادم|یادآور|\bremind\b|ذكرني|تذكير)", t, re.I))


def items_text(items: list[dict], lang: str) -> str:
    parts = []
    for i in items:
        f = fe.FOODS[i["food"]]
        qty = float(i.get("qty") or 1.0)
        qtxt = f"{qty:g}"
        parts.append(sedi_copy.t("today.food.item", lang, qty=qtxt, unit=sedi_copy.t(f"today.food.unit.{f['unit']}", lang), name=fe.name(i["food"], lang)))
    joiner = {"fa": " و ", "ar": " و", "en": " and "}.get(lang, " and ")
    sep = ", " if lang == "en" else "، "
    return parts[0] if len(parts) == 1 else sep.join(parts[:-1]) + joiner + parts[-1]


def _options_text(opts: list[dict], lang: str) -> str:
    parts = [sedi_copy.t("today.food.item", lang, qty=f"{o['qty']:g}", unit=sedi_copy.t(f"today.food.unit.{fe.FOODS[o['food']]['unit']}", lang), name=fe.name(o["food"], lang)) for o in opts]
    joiner = {"fa": " یا ", "ar": " أو ", "en": " or "}.get(lang, " or ")
    sep = ", " if lang == "en" else "، "
    return parts[0] if len(parts) == 1 else sep.join(parts[:-1]) + joiner + parts[-1]


def progress_line(account: dict, lang: str) -> str:
    """Where the day stands against the intake range (catalog sentence), or '' when there is no range yet."""
    intake = (account or {}).get("intake") or {}
    energy = (account or {}).get("energy") or {}
    status = intake.get("status")
    if not status or not energy.get("low"):
        return ""
    eaten = int(intake.get("eaten_kcal") or 0)
    if status == "below":
        return sedi_copy.t("today.food.progress", lang, eaten=eaten, low=energy["low"], high=energy["high"], left=intake.get("left_to_low") or 0)
    if status == "within":
        return sedi_copy.t("today.food.within", lang, eaten=eaten, high=energy["high"], left=intake.get("left_to_high") or 0)
    return sedi_copy.t("today.food.over", lang, eaten=eaten, high=energy["high"])


def _state(db: Any, user_id: int, lang: str) -> dict:
    from backend.app.services.i8 import today as td

    return td.today_state(db, int(user_id), lang)


def _allergens(db: Any, user_id: int) -> tuple[bool, set]:
    """(known, set): ``known`` = the user ever answered the allergy question (R-008: no food suggestion by guess)."""
    from backend.app.services.i8 import plan_composer as pc

    answers, _ = pc.read_answers(db, int(user_id))
    known = bool(answers.get("allergies") or answers.get("medical_allergies"))
    return known, (pc.parse_allergens(answers.get("allergies", "")) | pc.parse_allergens(answers.get("medical_allergies", ""))) if known else set()


def _eaten_foods(db: Any, user_id: int, today) -> list[str]:
    try:
        from collections import Counter
        from datetime import timedelta

        from backend.app.services.i8 import today as td

        rows = td._rows(db, int(user_id), td.LEDGER_MEAL, today - timedelta(days=27), today)
        return [f for f, _ in Counter(i["food"] for r in rows for i in r.get("items") or [] if i.get("food")).most_common(6)]
    except Exception:  # noqa: BLE001
        return []


def _withheld(state: dict) -> bool:
    return (state.get("energy") or {}).get("state") == "withheld"


def _report(db: Any, user_id: int, text: str, lang: str) -> Optional[str]:
    from backend.app.services.i8 import today as td

    state = _state(db, user_id, lang)
    if _withheld(state):
        return None  # Sedi talks, never counts
    items = fe.find(text)
    kcal = fe.energy(items)
    if not items or kcal <= 0 or td.log_meal(db, int(user_id), items, kcal, slot=_slot(text), channel="chat") is None:
        return None
    from backend.app.services.i8 import energy_budget as eb
    from backend.app.services.i8 import energy_intake as ei

    state = _state(db, user_id, lang)  # re-read: the meal is part of today now
    head = sedi_copy.t("today.food.logged", lang, items=items_text(items, lang), kcal=kcal)
    line = progress_line({**(state.get("account") or {}), "energy": state.get("energy") or {}}, lang)  # the range lives at state["energy"] (Codex P2, PR 251)
    if line:
        return head + "\n\n" + line
    energy = state.get("energy") or {}
    if energy.get("state") == "needs":  # no range yet: ONE question that brings it closer
        item = ei.next_item(energy, eb.get_profile(db, user_id))
        if item:
            return head + "\n\n" + sedi_copy.t("today.food.need_range", lang) + " " + ei._ask(item, lang)
    return head


def _ask_answer(db: Any, user_id: int, text: str, lang: str) -> Optional[str]:
    from datetime import date

    from backend.app.services.i8 import energy_intake as ei

    state = _state(db, user_id, lang)
    energy = state.get("energy") or {}
    if _withheld(state):
        return sedi_copy.t("today.energy.withheld." + ("ed" if "ed" in (energy.get("guard") or []) else "child"), lang)
    known, allergens = _allergens(db, user_id)
    if not known:
        return ei._ask("allergies", lang)  # R-008: the allergy answer comes before any food suggestion
    day = date.fromisoformat(state["day"]) if state.get("day") else date.today()
    if _DRINK_Q.search(text) and not _slot(text):  # am.9: «what should I drink?» - tea, coffee, traditional infusions and distillates, not a calorie sum
        return sedi_copy.t("today.food.drinks", lang, items=_options_text(fe.drink_options(allergens=allergens, prefer=_eaten_foods(db, user_id, day), day_index=day.toordinal()), lang))
    named = ei_kcal(text)
    slot = _slot(text)
    intake = (state.get("account") or {}).get("intake") or {}
    if named:
        kcal, goal = named, energy.get("goal_effective") or "maintain"  # a named figure keeps the user's own goal: a reduction is never served cake (Codex P2, PR 251)
    elif intake.get("status") == "below":
        kcal, goal = intake.get("left_to_low"), energy.get("goal_effective") or "maintain"
    elif intake.get("status") == "within":
        kcal, goal = intake.get("left_to_high"), "lose"  # a small room: light things
    elif intake.get("status") == "over":
        return sedi_copy.t("today.food.over", lang, eaten=int(intake.get("eaten_kcal") or 0), high=energy.get("high"))
    else:
        return sedi_copy.t("today.food.no_figure", lang)
    if slot and not named and kcal and energy.get("low"):
        kcal = min(float(kcal), round(SLOT_SHARE.get(slot, 0.3) * float(energy["low"]), -1))  # a breakfast is a part of the day, not what is left of all of it
    opts = fe.options(kcal, allergens=allergens, prefer=_eaten_foods(db, user_id, day), goal=goal, slot=slot)
    if not opts or not kcal:
        return sedi_copy.t("today.food.none", lang)
    figure = int(round(float(kcal), -1)) if kcal >= 100 else int(kcal)
    if slot:
        return sedi_copy.t("today.food.slot_options", lang, slot=sedi_copy.t(f"today.food.slot.{slot}", lang), kcal=figure, items=_options_text(opts, lang))
    return sedi_copy.t("today.food.options", lang, kcal=figure, items=_options_text(opts, lang))


def ei_kcal(text: str) -> Optional[int]:
    """The kcal the user named in an eat question («۲۰۰ کالری چی بخورم»), 20 - 2500, or None."""
    m = re.search(r"(\d{2,4})\s*(?:کیلوکالری|کالری|kcal|cal(?:ories?)?|سعر(?:ة|ات)?)", str(text or "").translate(_DIGITS), re.I)
    if not m:
        return None
    v = int(m.group(1))
    return v if 20 <= v <= 2500 else None


def handle(db: Any, user_id: int, text: str, lang: str) -> Optional[str]:
    """Sedi's deterministic answer for a meal report / an eat question, or None."""
    try:
        report, question = is_meal_report(text), is_eat_question(text)
        if not (report or question):
            return None
        from backend.app.services.i8 import body_model as bm

        if bm.eating_disorder_signs(text):  # Codex P1, PR 251: the current message's own signal stops counting even when it could not be stored (no consent to write)
            return sedi_copy.t("today.energy.withheld.ed", lang) if question else None
        return _report(db, user_id, text, lang) if report else _ask_answer(db, user_id, text, lang)
    except Exception:  # noqa: BLE001
        logger.info("food_chat_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
