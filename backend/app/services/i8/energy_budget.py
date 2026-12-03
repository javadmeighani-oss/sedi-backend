"""R-133 P1 (Javad 2026-12-04, «تغذیه = مصرف کالری روزانه»): the DAILY ENERGY BUDGET - how many kilocalories the user needs in a day, from who they are
(age, sex, height, weight) and what they actually do (the activity ledger of the «امروز» engine), with a SAFETY GUARD in front of every number.

Deterministic, no model call, no new table (the goal / pregnancy answer / eating-disorder signal live in ONE I6 fact ``preferences.energy_profile``).
Owner: I8 (beside ``today.py`` / ``body_model.py``); read by the «امروز» state, the chat and later the plan pages and notifications. It REVISES the
R-126 am.5 boundary «no calorie target»: a number is allowed again, but only behind the guard below.

  budget = Mifflin-St Jeor resting energy x 1.2 (an ordinary day without planned exercise) + the average DAILY energy of the last 7 days of REPORTED activity
  goal   = maintain (default) | lose (-15 %) | gain (+10 %) - chosen by the USER
GUARD (never a number by guess):
  * missing age / sex / height / weight -> no number, the missing items are named (``needs``);
  * a child (< 13): no number at all (growth needs a paediatrician / dietitian); a teenager: maintenance only; an older adult (65+): maintenance only;
  * «lose» only for an adult / middle-aged person who is not pregnant (an explicit «no» is required for a woman) and shows no eating-disorder signs;
  * eating-disorder signs (stored once seen in the user's own words): NO number, ever, until a professional talk - Sedi talks, never diets;
  * a reduced target never goes below the resting energy nor below 1200 (women) / 1500 (men) kcal;
  * the answer is a RANGE (target -5 % .. +5 %), rounded to 10 kcal, and labelled approximate."""
from __future__ import annotations

import json
import logging
import math
import re
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.app import sedi_copy
from backend.app.services.i8 import body_model as bm

logger = logging.getLogger(__name__)

FACT_DOMAIN, FACT_KEY = "preferences", "energy_profile"
GOALS = ("lose", "maintain", "gain")
BASE_FACTOR = 1.2  # resting energy x 1.2 = an ordinary day without planned exercise (sitting)
DAY_FACTORS = {"sit": 1.2, "stand": 1.375, "hard": 1.55}  # how the day goes: mostly sitting / on the feet / heavy physical work (planned exercise is added from the ledger)
LOSE_PCT, GAIN_PCT, RANGE_PCT = 0.15, 0.10, 0.05
FLOOR_KCAL = {"female": 1200, "male": 1500}
ACTIVITY_DAYS = 7
SHARE_DEFAULT, SHARE_MIN, SHARE_MAX = 0.4, 0.2, 0.6  # of a reduction: the part done by exercise (the rest by eating less)
MIN_AGE_NUMBER = 13  # below this no number is given
AGE_LIMITS, WEIGHT_LIMITS, HEIGHT_LIMITS = (5, 110), (25.0, 300.0), (100.0, 230.0)


# ---- the stored profile (one consent-gated I6 fact) ----------------------------------------------------------------------------------------------
def get_profile(db: Session, user_id: int) -> dict:
    """{goal, pregnant (True / False / None = not answered), ed_signal} - defaults filled in; never raises."""
    out = {"goal": "maintain", "goal_set": False, "pregnant": None, "ed_signal": False, "day": None, "burn_share": SHARE_DEFAULT}
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=FACT_DOMAIN):
            if row.key == FACT_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict):
                    if data.get("goal") in GOALS:
                        out["goal"] = data["goal"]
                        out["goal_set"] = bool(data.get("goal_set", True))
                    if data.get("day") in DAY_FACTORS:
                        out["day"] = data["day"]
                    if isinstance(data.get("pregnant"), bool):
                        out["pregnant"] = data["pregnant"]
                    out["ed_signal"] = bool(data.get("ed_signal"))
                    share = data.get("burn_share")
                    if isinstance(share, (int, float)) and not isinstance(share, bool) and SHARE_MIN <= float(share) <= SHARE_MAX:
                        out["burn_share"] = round(float(share), 2)
                break
    except Exception:  # noqa: BLE001
        logger.info("energy_profile_read_failed")
    return out


def save_profile(db: Session, user_id: int, patch: dict) -> dict:
    """Validate + store (consent-gated I6 write). Raises ValueError(code) on bad input. ``ed_signal`` can only be set to True here (by the chat), never cleared."""
    from backend.app.services.i6.memory_writes import write_fact

    current = get_profile(db, user_id)
    if "goal" in patch and patch["goal"] is not None:
        if patch["goal"] not in GOALS:
            raise ValueError("GOAL_INVALID")
        current["goal"], current["goal_set"] = patch["goal"], True
    if "day" in patch and patch["day"] is not None:
        if patch["day"] not in DAY_FACTORS:
            raise ValueError("DAY_INVALID")
        current["day"] = patch["day"]
    if "pregnant" in patch:
        if patch["pregnant"] is not None and not isinstance(patch["pregnant"], bool):
            raise ValueError("PREGNANT_INVALID")
        current["pregnant"] = patch["pregnant"]
    if "burn_share" in patch and patch["burn_share"] is not None:  # R-133 P2a: the part of a reduction done by exercise (default 40 %)
        try:
            share = round(float(patch["burn_share"]), 2)
        except (TypeError, ValueError):
            raise ValueError("SHARE_INVALID")
        if not (SHARE_MIN <= share <= SHARE_MAX):
            raise ValueError("SHARE_INVALID")
        current["burn_share"] = share
    if patch.get("ed_signal") is True:
        current["ed_signal"] = True
    write_fact(db, int(user_id), FACT_DOMAIN, FACT_KEY, current, commit=True)
    return current


# a question («anorexia چیست؟»), a negation («I do not have anorexia») or another person («my sister ...») is NOT a self-disclosure (Codex P2, PR 249)
_NOT_SELF = re.compile(
    r"(?:[?؟]|\bwhat\s+is\b|\bwhat's\b|\bwhat\s+are\b|\bwhy\b|\bhow\b|چیست|چیه|چرا|چطور|چگونه|\bnot\b|\bnever\b|\bn['’]t\b|\bno\b|ندارم|نیستم|نداشتم|نه\b|"
    r"نمی\s*[‌ ]?(?:ترسم|ترسیدم)|\bhe\b|\bshe\b|\bthey\b|\bmy\s+(?:friend|sister|brother|son|daughter|wife|husband|mother|mom|father|dad|child|kid)\b|"
    r"دوستم|خواهرم|برادرم|پسرم|دخترم|همسرم|مادرم|پدرم|ابني|ابنتي|صديقي|أختي|أخي|ما\s+هو|ما\s+هي|لماذا|كيف|\bلا\b|ليس)",
    re.I,
)


_SENTENCE = re.compile(r"[^.!?؟\n]+[.!?؟]?")


def is_self_disclosure(message: Optional[str]) -> bool:
    """SOME sentence of the message affirms the signs about the user (Codex P2, PR 249: «I have anorexia. Can you help?» counts; a question about the
    condition, a negation or another person does not). Judged sentence by sentence: a sentence that is itself a question never discloses."""
    if not message:
        return False
    for raw in _SENTENCE.findall(str(message)):
        sentence = " ".join(raw.split())
        if not sentence or sentence[-1] in "?؟":
            continue
        if bm.eating_disorder_signs(sentence) and not _NOT_SELF.search(sentence):
            return True
    return False


def note_eating_disorder_signal(db: Session, user_id: int, message: Optional[str]) -> bool:
    """The user's own affirmative words carry eating-disorder signs -> remember it (so no number is ever shown) - fail-open, returns whether it was recorded."""
    try:
        if not user_id or not is_self_disclosure(message) or get_profile(db, user_id)["ed_signal"]:
            return False
        save_profile(db, int(user_id), {"ed_signal": True})
        return True
    except Exception:  # noqa: BLE001
        logger.info("energy_ed_signal_failed")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False


# ---- the maths ------------------------------------------------------------------------------------------------------------------------------------
def bmr(sex: Optional[str], weight_kg: Optional[float], height_cm: Optional[float], age: Optional[int]) -> Optional[int]:
    """Mifflin-St Jeor resting energy (kcal/day); None unless every input is present and plausible."""
    if sex not in ("male", "female") or weight_kg is None or height_cm is None or age is None:
        return None
    if not (WEIGHT_LIMITS[0] <= weight_kg <= WEIGHT_LIMITS[1] and HEIGHT_LIMITS[0] <= height_cm <= HEIGHT_LIMITS[1] and AGE_LIMITS[0] <= age <= AGE_LIMITS[1]):
        return None
    return int(round(10 * weight_kg + 6.25 * height_cm - 5 * age + (5 if sex == "male" else -161)))


def _r10(value: float) -> int:
    return int(round(value / 10.0) * 10)


def effective_goal(goal: str, stage: Optional[str], sex: Optional[str], pregnant: Optional[bool]) -> tuple[str, list]:
    """(goal that may be used, reason codes when the wish was changed). A reduction needs ``restriction_allowed`` AND, for a woman, an explicit «not pregnant»."""
    if goal == "maintain":
        return "maintain", []
    if stage in ("teen", "senior"):
        return "maintain", [stage]
    if stage not in ("adult", "middle"):
        return "maintain", ["stage"]
    if goal == "lose":
        if pregnant is True:
            return "maintain", ["pregnancy"]
        if sex == "female" and pregnant is not False:
            return "maintain", ["pregnancy_unknown"]
        if not bm.restriction_allowed(stage, pregnant=bool(pregnant)):
            return "maintain", ["restriction"]
    if goal == "gain" and pregnant is True:
        return "maintain", ["pregnancy"]
    return goal, []


def compute(*, sex: Optional[str], weight_kg: Optional[float], height_cm: Optional[float], age: Optional[int], stage: Optional[str],
            goal: str = "maintain", pregnant: Optional[bool] = None, ed_signal: bool = False, avg_activity_kcal: float = 0.0,
            today_activity_kcal: int = 0, day: Optional[str] = None) -> dict:
    """The budget from plain inputs (pure; the unit-test surface). ``state`` is one of ``ok`` | ``needs`` | ``withheld``."""
    base = {"state": "needs", "needs": [], "guard": [], "goal": goal if goal in GOALS else "maintain", "goal_effective": "maintain",
            "bmr": None, "maintenance_kcal": None, "target_kcal": None, "low": None, "high": None, "activity_kcal": None,
            "today_activity_kcal": int(today_activity_kcal or 0) or None}
    if ed_signal:
        return {**base, "state": "withheld", "guard": ["ed"]}
    if age is not None and age < MIN_AGE_NUMBER:
        return {**base, "state": "withheld", "guard": ["child"]}
    needs = [name for name, value in (("age", age), ("sex", sex), ("height", height_cm), ("weight", weight_kg)) if not value]
    resting = bmr(sex, weight_kg, height_cm, age) if not needs else None
    if needs or resting is None:
        return {**base, "state": "needs", "needs": needs or ["check"]}
    activity = max(0.0, float(avg_activity_kcal or 0.0))
    maintenance = resting * DAY_FACTORS.get(day or "sit", BASE_FACTOR) + activity
    goal_eff, reasons = effective_goal(base["goal"], stage, sex, pregnant)
    target = maintenance * (1 - LOSE_PCT if goal_eff == "lose" else 1 + GAIN_PCT if goal_eff == "gain" else 1.0)
    floor_kcal = None
    if goal_eff == "lose":
        floor_kcal = int(math.ceil(max(FLOOR_KCAL[sex], resting) / 10.0) * 10)  # rounded UP: a rounded figure never dips below the floor
        if target < floor_kcal:
            target, reasons = float(floor_kcal), reasons + ["floor"]
    low = _r10(target * (1 - RANGE_PCT))
    if floor_kcal is not None:
        low = max(low, floor_kcal)  # Codex P1 (PR 249): the LOWER end of a reduced range is clamped too
    return {**base, "state": "ok", "guard": reasons, "goal_effective": goal_eff, "bmr": _r10(resting), "activity_kcal": _r10(activity),
            "maintenance_kcal": _r10(maintenance), "target_kcal": max(_r10(target), floor_kcal or 0), "low": low,
            "high": max(_r10(target * (1 + RANGE_PCT)), low)}


# ---- the budget of one user (reads the profile + the activity ledger) ------------------------------------------------------------------------------
def budget(db: Session, user_id: int, prof: dict, today, *, today_reports: Optional[list] = None) -> dict:
    """``prof`` = ``today._profile`` (age, stage, sex, weight_kg, height_cm); ``today`` = the user's local date. Never raises: on error ``needs``."""
    try:
        from backend.app.services.i8 import today as td

        reports = td._rows(db, user_id, td.LEDGER_ACTIVITY, today - timedelta(days=ACTIVITY_DAYS - 1), today)
        total = sum(int(r.get("energy_kcal") or 0) for r in reports)
        done_today = sum(int(r.get("energy_kcal") or 0) for r in reports if r.get("_day") == today)
        stored = get_profile(db, user_id)
        return compute(sex=prof.get("sex"), weight_kg=prof.get("weight_kg"), height_cm=prof.get("height_cm"), age=prof.get("age"), stage=prof.get("stage"),
                       goal=stored["goal"], pregnant=stored["pregnant"], ed_signal=stored["ed_signal"], avg_activity_kcal=total / float(ACTIVITY_DAYS),
                       today_activity_kcal=done_today, day=stored["day"])
    except Exception:  # noqa: BLE001
        logger.info("energy_budget_failed")
        return {"state": "needs", "needs": ["check"], "guard": [], "goal": "maintain", "goal_effective": "maintain", "target_kcal": None}


# ---- the words (catalog) --------------------------------------------------------------------------------------------------------------------------
def line(energy: dict, language: Optional[str]) -> str:
    """ONE catalog sentence: the daily range (with the why when the wish was changed), what is missing, or the caring reason a number is withheld."""
    lang = language if language in ("fa", "ar", "en") else "fa"
    state = energy.get("state")
    if state == "withheld":
        return sedi_copy.t("today.energy.withheld." + ("ed" if "ed" in (energy.get("guard") or []) else "child"), lang)
    if state == "needs":
        names = [sedi_copy.t(f"today.energy.need.{n}", lang) for n in energy.get("needs") or [] if sedi_copy.has(f"today.energy.need.{n}")]
        if not names:
            return sedi_copy.t("today.energy.check", lang)
        return sedi_copy.t("today.energy.needs", lang, what=(" و " if lang == "fa" else " و " if lang == "ar" else " and ").join(names))
    if state != "ok" or not energy.get("target_kcal"):
        return ""
    key = "today.energy.range_" + energy["goal_effective"]
    text = sedi_copy.t(key, lang, low=energy["low"], high=energy["high"])
    for reason in energy.get("guard") or []:
        if sedi_copy.has(f"today.energy.guard.{reason}"):
            text += " " + sedi_copy.t(f"today.energy.guard.{reason}", lang)
    return text
