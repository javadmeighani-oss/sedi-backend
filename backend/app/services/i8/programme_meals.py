"""R-163 (Javad 2026-12-08) package 2: SMARTER MEALS beside the exercise programme.

* ``breakfast`` mode - beside a light / daily exercise programme, when the user wants NO full meal plan, Sedi offers ONLY a breakfast with a set calorie figure.
* ``training`` mode - beside a PROFESSIONAL programme, a meal plan whose energy matches the training: the daily budget (the energy account) plus the training's own
  burn, covered by a snack before and a snack after the session, with the user's PROTEIN SUPPLEMENT taken into account.
* ability + motivation - Sedi asks whether the user can and wants to run the plan; a low answer gives a SIMPLER plan (at most three meals), because the aim is a plan
  that is carried out.
* substitutes - every meal carries up to two other real foods of about the same energy.

Deterministic, no model call, no storage of its own. Energy numbers are ESTIMATES from the energy account and the burn model - never a measurement. No supplement is
ever prescribed and no dose is given (R-033, R-153); a protein supplement is only counted at its approximate label energy. Names / texts live in the copy catalog
(programme.ix.* keys; R-043); foods come from ``food_energy`` (allergens and avoided foods are never offered)."""
from __future__ import annotations

import re
from typing import Any, Optional

# a protein-supplement scoop mixed with water or milk: about this much energy (the user's own label is the truth)
SUPPLEMENT_KCAL = 130
PRE_SHARE, POST_SHARE = 0.30, 0.50  # of the training's burn
BREAKFAST_SHARE = 0.25  # of the daily energy (the same share a full plan gives breakfast)
MAX_ALTERNATIVES = 2
BREAKFAST_FRUIT = ("orange", "apple", "banana", "kiwi", "pear", "peach", "strawberry")  # R-164: the fruit that makes a breakfast pleasant

_YES_SUPP = re.compile(r"(?:مصرف\s*می\s*کنم|مصرف\s*می‌کنم|می\s*خورم|می‌خورم|استفاده\s*می\s*کنم|استفاده\s*می‌کنم|دارم|\bwhey\b|\bcasein\b|\bprotein\s*(?:powder|shake|supplement)|\bi\s+(?:take|use|drink)\b|\byes\b|بله|آره|اره|وی\b|کازئین|أتناول|استخدم|نعم)", re.I)
_NO_SUPP = re.compile(r"(?:مصرف\s*نمی\s*کنم|مصرف\s*نمی‌کنم|نمی\s*خورم|نمی‌خورم|ندارم|استفاده\s*نمی|\bno\b|\bnone\b|\bdon'?t\b|\bnot\b|\bnope\b|خیر|نه\b|لا\b|لا\s*أتناول)", re.I)
_LOW_ABILITY = re.compile(r"(?:وقت(?:م|ی)?\s*(?:کم|ندارم)|کم\s*وقت|آماده\s*می\s*خورم|آماده\s*می‌خورم|آماده|فست\s*فود|نمی\s*پزم|نمی‌پزم|بلد\s*نیستم|\blittle\s+time\b|\bno\s+time\b|\bready[- ]made\b|\bdon'?t\s+cook\b|\bfast\s+food\b|وقتي\s*قليل|ما\s*عندي\s*وقت|جاهز)", re.I)
_HIGH_ABILITY = re.compile(r"(?:وقت(?:م|ی)?\s*(?:زیاد|کافی|دارم)|می\s*پزم|می‌پزم|خودم\s*(?:می\s*)?می‌?پزم|آشپزی\s*(?:دوست|بلدم)|\bplenty\b|\bi\s+cook\b|\blots\s+of\s+time\b|وقت\s*كثير|أطبخ)", re.I)
_HIGH_MOTIVATION = re.compile(r"(?:خیلی|زیاد|حتماً|حتما|مصمم|کاملاً|\bvery\b|\bhighly\b|\bdefinitely\b|\bmotivated\b|كثير|جدًا|جدا|بالتأكيد)", re.I)
_LOW_MOTIVATION = re.compile(r"(?:مطمئن\s*نیستم|فعلاً|فعلا|کم\b|بی\s*انگیزه|بی‌انگیزه|سخت|\bnot\s+sure\b|\bunsure\b|\blow\b|\bnot\s+very\b|\bhard\b|لست\s*متأكد|مش\s*متأكد|قليل)", re.I)


def parse_protein(text: str) -> Optional[str]:
    """«yes» / «no» to «do you take a protein supplement?»; None when the reply says neither."""
    t = " ".join(str(text or "").split())
    if not t:
        return None
    if _NO_SUPP.search(t):  # Codex P2: a negation wins - «نمی‌خورم» contains the affirmative «می‌خورم»
        return "no"
    if _YES_SUPP.search(t):
        return "yes"
    return None


def parse_ability(text: str) -> Optional[str]:
    """«low» (little time / ready-made food) | «high» | «medium» - any plain answer is accepted (the interview never stalls on it); None only for an empty reply."""
    t = " ".join(str(text or "").split())
    if not t:
        return None
    if _LOW_ABILITY.search(t):
        return "low"
    if _HIGH_ABILITY.search(t):
        return "high"
    return "medium"


def parse_motivation(text: str) -> Optional[str]:
    """«low» | «high» | «medium» from the answer to «how motivated are you?»; None only for an empty reply."""
    t = " ".join(str(text or "").split())
    if not t:
        return None
    if _LOW_MOTIVATION.search(t):
        return "low"
    if _HIGH_MOTIVATION.search(t):
        return "high"
    return "medium"


def is_simple(a: dict) -> bool:
    """A low ability or a low motivation = a SIMPLER plan (the user must be able and willing to run it)."""
    return a.get("ability") == "low" or a.get("motivation") == "low"


def is_professional(a: dict) -> bool:
    """The exercise interview's answers describe a professional / sport programme (a meal plan matched to the training is then offered)."""
    return a.get("athlete") == "athlete" or a.get("kind") in ("gym", "sport") or a.get("goal") in ("muscle", "endurance")


def shift_time(hhmm: Optional[str], minutes: int) -> Optional[str]:
    """«07:00» + 40 minutes -> «07:40» (wraps inside the day); None for an unreadable time."""
    m = re.match(r"^(\d{1,2}):(\d{2})$", str(hhmm or "").strip())
    if not m:
        return None
    total = (int(m.group(1)) * 60 + int(m.group(2)) + int(minutes)) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def training_load(items: list) -> dict:
    """From the saved exercise programme's card items (``kcal`` per item, ``days``): the heaviest training day's burn, its days and its length.
    {"kcal": int, "days": [..], "minutes": int, "time": "HH:MM"|None}; kcal 0 when nothing burns."""
    per_day: dict = {}
    for it in items or []:
        for d in it.get("days") or []:
            row = per_day.setdefault(int(d), {"kcal": 0, "minutes": 0})
            row["kcal"] += int(it.get("kcal") or 0)
            row["minutes"] += int(it.get("minutes") or 0)
    if not per_day:
        return {"kcal": 0, "days": [], "minutes": 0, "time": None}
    top = max(row["kcal"] for row in per_day.values())
    days = sorted(d for d, row in per_day.items() if top and row["kcal"] >= 0.5 * top)
    best = next(row for d, row in per_day.items() if row["kcal"] == top)
    time = next((it.get("time") for it in items or [] if it.get("time")), None)
    return {"kcal": int(top), "days": days, "minutes": int(best["minutes"]), "time": time}


def pre_post_kcal(train_kcal: int, protein: Optional[str]) -> tuple:
    """(pre, post_foods, supplement) kcal of the snack before the session and the food after it; with a protein supplement its approximate energy is taken
    out of the post-session food (the user's own label is the truth). (0, 0, 0) when the training burns almost nothing."""
    if train_kcal < 100:
        return 0, 0, 0
    pre = int(round(max(100, train_kcal * PRE_SHARE), -1))
    post = int(round(max(150, train_kcal * POST_SHARE), -1))
    if protein == "yes" and post - SUPPLEMENT_KCAL >= 40:
        return pre, post - SUPPLEMENT_KCAL, SUPPLEMENT_KCAL
    return pre, post, 0


def pick_with_alternatives(fe: Any, kcal: float, *, allergens: set, goal: str, slot: str, avoid: set, used: set) -> Optional[dict]:
    """{"food", "qty", "alternatives": [{food, qty}, ...]} - the best fitting real food of ``slot`` and up to two substitutes of about the same energy; None when
    nothing honest fits. A food the user avoids or an allergen is never offered; the main pick is not one already used by another meal when a fresh one exists."""
    for width in (8, 40):  # the avoided foods may empty the short list: look wider before giving up
        rows = [r for r in (fe.options(kcal, allergens=allergens, goal=goal, count=width, slot=slot) or []) if r.get("food") not in avoid]
        if not rows:
            continue
        main = next((r for r in rows if r.get("food") not in used), rows[0])
        alts = [{"food": r["food"], "qty": r.get("qty", 1.0)} for r in rows if r["food"] != main["food"]][:MAX_ALTERNATIVES]
        return {"food": main["food"], "qty": main.get("qty", 1.0), "alternatives": alts}
    return None
