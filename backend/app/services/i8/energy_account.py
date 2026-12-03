"""R-133 P2a (Javad 2026-12-04, D-630 / am.5-am.6): the DAILY ENERGY ACCOUNT - what replaces fixed meal-by-meal / exercise-by-exercise plans.

  intake range today  +  burn target today  (a reduction is shared: ``share`` by exercise - default 40 % - the rest by eating less; the user can change it in chat)
  done so far (reported activity)  ->  what is left;  the REAL «how» options come from ``burn_options`` (and, in P2b, the food table).

Pure functions over the P1 budget (``energy_budget``) and the «امروز» read model; the guard of P1 is untouched (a withheld / needs state passes through unchanged,
a guarded goal never creates a reduction, the lower end of an intake range never dips below P1's floor)."""
from __future__ import annotations

import re
from typing import Optional

from backend.app import sedi_copy
from backend.app.services.i8 import energy_budget as eb

MAX_EXTRA_BURN = 600  # kcal/day of EXTRA exercise a reduction may ask for
STEP = 0.1


def split(energy: dict, share: float) -> dict:
    """The P1 budget with the reduction shared between eating less and exercise: ``target/low/high`` become the INTAKE range, ``burn_extra_kcal`` the exercise part.
    Only a reduction (goal_effective == lose) is shared; anything else (withheld, needs, maintain, gain) comes back unchanged with ``burn_extra_kcal`` = 0."""
    out = dict(energy or {})
    out.setdefault("burn_extra_kcal", 0)
    out["burn_share"] = share
    if out.get("state") != "ok" or out.get("goal_effective") != "lose" or not out.get("target_kcal") or not out.get("maintenance_kcal"):
        return out
    deficit = float(out["maintenance_kcal"]) - float(out["target_kcal"])
    if deficit <= 0:
        return out
    extra = min(MAX_EXTRA_BURN, eb._r10(share * deficit))
    if extra <= 0:
        return out
    target = float(out["target_kcal"]) + extra
    out.update({"target_kcal": eb._r10(target), "low": max(eb._r10(target * (1 - eb.RANGE_PCT)), int(out["low"])), "high": eb._r10(target * (1 + eb.RANGE_PCT)),
                "burn_extra_kcal": extra})
    return out


def _intake(energy: dict, eaten: Optional[int]) -> dict:
    """{eaten_kcal, left_to_low, left_to_high, status} against the intake RANGE: below (still room to the lower end), within (between the ends), over (past the top)."""
    if energy.get("state") != "ok" or not energy.get("low"):
        return {"eaten_kcal": eaten, "left_to_low": None, "left_to_high": None, "status": None}
    e = int(eaten or 0)
    low, high = int(energy["low"]), int(energy["high"])
    status = "below" if e < low else ("within" if e <= high else "over")
    return {"eaten_kcal": eaten, "left_to_low": max(0, low - e) or None, "left_to_high": max(0, high - e) or None, "status": status}


def account(state: dict, stored: dict) -> dict:
    """{energy (split), burn {target_kcal, done_kcal, left_kcal}, share}: the ONE account read by chat, the Lifestyle page and the notifications."""
    share = float((stored or {}).get("burn_share") or eb.SHARE_DEFAULT)
    energy = split(state.get("energy") or {}, share)
    t = state.get("today") or {}
    if energy.get("state") == "withheld":  # an eating-disorder signal / a child: no calorie figure of any kind, burning included
        return {"energy": energy, "share": share, "burn": {"target_kcal": None, "done_kcal": None, "left_kcal": None}, "intake": _intake(energy, None)}
    done = int(t.get("done_activity_kcal") or 0)
    # ``target_activity_kcal`` is what is LEFT of the movement target (the minutes already done are subtracted there), so the whole day's target is left + done
    # (Codex P2, PR 250); the extra burn of a shared reduction is a whole-day figure.
    extra = int(energy.get("burn_extra_kcal") or 0)
    who_left = int(t.get("target_activity_kcal") or 0)
    baseline = int(energy.get("activity_kcal") or 0)
    # the extra burn of a shared reduction is ON TOP of the usual activity the maintenance figure already holds, so the full-day activity target is usual + extra
    # (Codex P2, PR 250 round 3); the movement target's own remainder is independent of it
    target = max(baseline + extra if extra else 0, who_left + done)
    # The maintenance figure already contains the user's USUAL daily activity (7-day average): only what goes beyond it counts toward the EXTRA burn of a
    # shared reduction (Codex P2, PR 250 round 2); the movement target's own remainder is independent of it.
    extra_left = max(0, baseline + extra - done) if extra else 0
    left = max(who_left, extra_left)
    return {"energy": energy, "share": share,
            "burn": {"target_kcal": target or None, "done_kcal": done or None, "left_kcal": left or None},
            "intake": _intake(energy, t.get("eaten_kcal"))}


def line(acc: dict, language: Optional[str]) -> str:
    """The ONE energy sentence: a shared reduction names both parts («eat X - Y, burn Z»); everything else is P1's sentence."""
    lang = language if language in ("fa", "ar", "en") else "fa"
    energy = acc.get("energy") or {}
    burn = (acc.get("burn") or {}).get("target_kcal")
    if energy.get("state") == "ok" and energy.get("goal_effective") == "lose" and energy.get("burn_extra_kcal") and burn:
        text = sedi_copy.t("today.account.lose", lang, low=energy["low"], high=energy["high"], burn=burn)
        for reason in energy.get("guard") or []:
            if sedi_copy.has(f"today.energy.guard.{reason}"):
                text += " " + sedi_copy.t(f"today.energy.guard.{reason}", lang)
        return text
    return eb.line(energy, lang)


# ---- the user's wish «more / less exercise» (in chat) -----------------------------------------------------------------------------------------------
_MORE = re.compile(
    r"(?:(?:ورزش|تمرین|حرکت)\s+(?:بیشتر|زیادتر)|بیشتر\s+(?:ورزش|تمرین)|\bmore\s+(?:exercise|workouts?|training)\b|\b(?:exercise|train|work\s*out)\s+more\b|"
    r"(?:رياضة|تمارين)\s+أكثر|أكثر\s+(?:رياضة|تمارين))", re.I)
_LESS = re.compile(
    r"(?:(?:ورزش|تمرین|حرکت)\s+(?:کمتر|کمی\s+کمتر)|کمتر\s+(?:ورزش|تمرین)|\bless\s+(?:exercise|workouts?|training)\b|\b(?:exercise|train|work\s*out)\s+less\b|"
    r"(?:رياضة|تمارين)\s+أقل|أقل\s+(?:رياضة|تمارين))", re.I)


def share_change(text: Optional[str]) -> int:
    """+1 / -1 when the user (a statement or request, not a question) wants more / less of the reduction done by exercise, else 0."""
    t = " ".join(str(text or "").split())
    if not t or eb._NOT_SELF.search(t):
        return 0
    more, less = bool(_MORE.search(t)), bool(_LESS.search(t))
    return 1 if more and not less else (-1 if less and not more else 0)


def apply_share_change(db, user_id: int, direction: int) -> Optional[float]:
    """Move the share one step (kept inside the limits); returns the new share, or None when it could not change."""
    stored = eb.get_profile(db, user_id)
    new = round(min(eb.SHARE_MAX, max(eb.SHARE_MIN, float(stored["burn_share"]) + direction * STEP)), 2)
    if new == round(float(stored["burn_share"]), 2):
        return None
    eb.save_profile(db, int(user_id), {"burn_share": new})
    return new
