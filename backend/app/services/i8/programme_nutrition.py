"""R-160 (Javad 2026-12-06): an exercise programme is linked to NUTRITION - a light bite BEFORE the session and a recovery bite AFTER it, for fitness.

No new engine (R-005): the food table, the allergy gate, the eating-disorder / child guard and the user's goal all come from ``food_energy`` / ``food_chat`` /
``today`` (the same owners the chat answers «what should I eat?» with). Deterministic, no model call, fail-open: any problem = an empty answer.
Physiotherapy programmes get none (rehabilitation, not fitness). Never a calorie target for a reduction below the user's own range; never an allergen."""
from __future__ import annotations

import logging
from typing import Any

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

# (before, after) kcal by the user's effective goal: a reduction stays light, a gain gets dense foods
_KCAL = {"lose": (120, 200), "gain": (220, 380)}
_DEFAULT = (160, 280)
# R-164 (D-763 item 8): a light home session (<= 45 minutes in total, gentle moves) gets a LIGHT bite - never a shake or a chicken meal after a ~100 kcal session
_LIGHT_MINUTES = 45
_KCAL_LIGHT = (80, 120)
_RECOVERY_LIGHT = frozenset({"boiled_egg", "yogurt", "milk", "kefir", "cheese_feta"})
# the recovery bite is a PROTEIN bite (the tip says so): only these foods are offered after the session, never a sweet or a spread
_RECOVERY = frozenset({"boiled_egg", "omelette", "yogurt", "milk", "kefir", "protein_shake", "tuna_can", "chicken_breast", "cheese_feta", "lentils_cooked"})


def _items(opts: list, lang: str) -> list:
    from backend.app.services.i8 import food_energy as fe

    out = []
    for o in opts:
        f = fe.FOODS[o["food"]]
        out.append({"food": o["food"], "name": fe.name(o["food"], lang), "qty": float(o.get("qty") or 1.0), "unit": sedi_copy.t(f"today.food.unit.{f['unit']}", lang),
                    "kcal": int(o.get("kcal") or 0)})
    return out


def _is_light(programme: dict) -> bool:
    """A home / gentle session whose planned minutes per day stay within ``_LIGHT_MINUTES`` (the daily light session of R-164)."""
    if programme.get("kind") not in ("home", "light", None, ""):
        return False
    per_day: dict = {}
    for it in programme.get("items") or []:
        for d in it.get("days") or []:
            per_day[d] = per_day.get(d, 0) + int(it.get("minutes") or 0)
    return bool(per_day) and max(per_day.values()) <= _LIGHT_MINUTES


def pairing(db: Any, user_id: int, programme: dict, lang: str) -> dict:
    """``{"status": "ok"|"none"|"withheld"|"ask_allergy", "before": {...}, "after": {...}}`` for one programme card."""
    code = lang if lang in ("fa", "ar", "en") else "fa"
    out = {"status": "none", "programme_id": programme.get("id"), "before": None, "after": None, "message": None}
    try:
        if programme.get("domain") != "exercise" or programme.get("kind") == "physio":
            return out
        from datetime import date

        from backend.app.services.i8 import food_chat as fc
        from backend.app.services.i8 import food_energy as fe

        state = fc._state(db, user_id, code)
        if fc._withheld(state):  # a sign of an eating disorder / a child: no food figures at all (R-133 guards)
            out["status"] = "withheld"
            return out
        known, allergens = fc._allergens(db, user_id)
        if not known:  # R-008: no food suggestion by guess - the allergy answer comes first
            out.update(status="ask_allergy", message=sedi_copy.t("programme.nutrition.ask_allergy", code))
            return out
        goal = (state.get("energy") or {}).get("goal_effective") or "maintain"
        light = _is_light(programme)
        before_kcal, after_kcal = _KCAL_LIGHT if light else _KCAL.get(goal, _DEFAULT)
        day = date.fromisoformat(state["day"]) if state.get("day") else date.today()
        prefer = fc._eaten_foods(db, user_id, day)
        before = fe.options(before_kcal, allergens=allergens, prefer=prefer, goal=goal, count=3, slot="snack")
        after = fe.options(after_kcal, allergens=allergens, prefer=prefer, goal=goal, count=3, only=_RECOVERY_LIGHT if light else _RECOVERY)
        if before:
            out["before"] = {"kcal": before_kcal, "tip": sedi_copy.t("programme.nutrition.before.tip", code), "items": _items(before, code)}
        if after:
            out["after"] = {"kcal": after_kcal, "tip": sedi_copy.t("programme.nutrition.after.tip", code), "items": _items(after, code)}
        out["status"] = "ok" if (before or after) else "none"
    except Exception:  # noqa: BLE001 - the page shows nothing rather than failing
        logger.info("programme_nutrition_failed")
        out.update(status="none", before=None, after=None)
    return out
