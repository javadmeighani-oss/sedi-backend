"""R-158 (Javad 2026-12-06): Sedi's HOME-EXERCISE MOVE LIBRARY - the structured knowledge of how to do a move.

One place holds: which moves exist (push-up family, sit-up / crunch, plank, lunge, squat, stretches, endurance), what each one needs (activity,
dose kind, default sets / repetitions, the body areas that need care, whether it is gentle enough for an unknown limit) and the free-text names
people use for it in fa / ar / en. The words (name, steps, common mistake, easier version) live in the copy catalog (``move.<id>.*``, R-043).

Used by (no parallel path): the home-session builder of ``programme_interview`` (``session_candidates`` + ``note``) and the chat answer to
«how do I do X?» (``handle``, called from ``today_chat``) - deterministic, no model call, no storage. It gives knowledge only: never a diagnosis,
a drug or a prescription change (R-033). Sedi's web search of sports sites (R-158 part 2) only adds CANDIDATES to the I5 library; this table is
the reviewed, certain core.
"""
from __future__ import annotations

import re
from typing import Any, Optional

from backend.app import sedi_copy

# id -> (activity, dose kind, sets, default reps / seconds, body areas that need care, gentle enough for an unknown limit)
MOVES: dict = {
    "push_up": ("home_workout", "reps", 2, 8, ("wrist", "shoulder", "elbow"), False),
    "knee_push_up": ("home_workout", "reps", 2, 8, ("wrist", "shoulder", "elbow"), False),
    "crunch": ("home_workout", "reps", 2, 10, ("back", "neck"), False),
    "sit_up": ("home_workout", "reps", 2, 10, ("back", "neck", "hip"), False),
    "plank": ("home_workout", "hold", 2, 20, ("shoulder", "wrist"), False),
    "side_plank": ("home_workout", "hold", 2, 15, ("shoulder", "wrist", "elbow"), False),
    "lunge": ("home_workout", "reps", 2, 8, ("knee", "hip", "ankle"), False),
    "squat": ("home_workout", "reps", 2, 12, ("knee", "hip", "ankle"), False),
    "superman": ("home_workout", "reps", 2, 10, ("back", "neck"), False),
    "cat_cow": ("stretching", "reps", 2, 10, (), True),
    "hamstring_stretch": ("stretching", "hold", 2, 30, (), True),
    "quad_stretch": ("stretching", "hold", 2, 30, ("knee",), False),
    "chest_stretch": ("stretching", "hold", 2, 30, ("shoulder",), True),
    "jumping_jack": ("home_workout", "reps", 2, 20, ("knee", "ankle", "back", "hip"), False),
    "mountain_climber": ("home_workout", "reps", 2, 20, ("wrist", "shoulder", "back", "knee"), False),
}
# moves of the older session table (copy under ``programme.move.*``): all gentle, nothing to avoid
LEGACY = {"bird_dog", "glute_bridge", "scapula_squeeze", "wall_push_up", "chair_squat", "calf_raise", "dead_bug"}

# folded (programme_interview.fold) names, longest first; «شنا» alone is NOT here: it is swimming OR a push-up and is asked once
_ALIASES: tuple = (
    ("side_plank", ("پلانک جانبی", "side plank", "بلانک جانبی", "البلانک الجانبی")),
    ("knee_push_up", ("شنا روی زانو", "شنای روی زانو", "knee push up", "knee pushup", "ضغط علی الرکبتین", "الضغط علی الرکبتین")),
    ("push_up", ("شنای سوئدی", "شنا سوئدی", "شنا سوییدی", "push up", "pushup", "بوش اب", "تمرین الضغط", "تمارین الضغط")),
    ("mountain_climber", ("کوهنورد", "mountain climber", "mountain climbers", "متسلق الجبل")),
    ("jumping_jack", ("جامپینگ جک", "جامپینگ", "jumping jack", "jumping jacks", "جامبینغ جاک")),
    ("hamstring_stretch", ("کشش پشت ران", "hamstring stretch", "اطالة خلف الفخذ", "إطالة خلف الفخذ")),
    ("quad_stretch", ("کشش جلو ران", "quad stretch", "quadriceps stretch", "اطالة امام الفخذ", "إطالة أمام الفخذ")),
    ("chest_stretch", ("کشش سینه", "chest stretch", "اطالة الصدر", "إطالة الصدر")),
    ("cat_cow", ("گربه و گاو", "گربه گاو", "cat cow", "القطة والبقرة")),
    ("sit_up", ("دراز و نشست", "دراز نشست", "sit up", "situp", "الجلوس من الاستلقاء")),
    ("crunch", ("کرانچ", "crunch", "crunches", "کرنش", "الکرنش")),
    ("plank", ("پلانک", "plank", "بلانک", "البلانک")),
    ("lunge", ("لانج", "lunge", "lunges", "اللانج", "الاندفاع")),
    ("squat", ("اسکات", "squat", "squats", "سکوات", "السکوات", "القرفصاء")),
    ("superman", ("سوپرمن", "superman", "سوبرمان", "السوبرمان")),
)
_HOW = re.compile(
    r"(?:چطور|چگونه|چجور|چه جور|طرز|نحوه|روش|آموزش|اموزش|یاد بده|یادم بده|یاد بدی|درست انجام|\bhow\b|\bteach\b|كيف|کیف|طریقة|طریقه|علمني|اشرح|شرح)",
    re.I,
)
_SWIM = re.compile(r"(?<![\w])شنا(?![\w])")
# «شنا» is swimming OR the push-up (R-158 am.1): Sedi reads the sentence and the conversation before it and decides - she does not ask
_PUSH_CUES = re.compile(
    r"(?:سوئدی|سوییدی|دراز|نشست|پلانک|لانج|اسکات|کرانچ|بارفیکس|وزنه|باشگاه|تمرین خانگی|ورزش خانگی|تمرین در خانه|ورزش در خانه|خانه|خونه|منزل|سینه|بازو|شکم|"
    r"عضله|عضلات|شانه|حرکات|حرکت|کشش|شکم|sit up|situp|plank|squat|lunge|crunch|push|gym|home workout|bodyweight|chest|abs|المنزل|البيت|تمارين)"
)
_SWIM_CUES = re.compile(r"(?:استخر|آب|دریا|کرال|قورباغه|پروانه|شناگر|شناور|سونا|swim|swimming|pool|laps|freestyle|breaststroke|سباحة|مسبح|بركة)")
_HISTORY_TURNS = 6


def _fold(text: str) -> str:
    from backend.app.services.i8 import programme_interview as pi

    return re.sub(r"[-_]+", " ", pi.fold(text).replace("ى", "ی").replace("ة", "ه"))


def _history(db: Any, user_id: int) -> list:
    """The user's last few turns (newest first) and Sedi's replies - the sentences BEFORE this one (memory.read consent respected, fail-open)."""
    try:
        from datetime import datetime, timedelta

        from backend.app.services.i5.place_prompt import _recent_rows

        rows = _recent_rows(db, user_id, datetime.utcnow() - timedelta(hours=24)) or []
        out: list = []
        for r in rows[:_HISTORY_TURNS]:
            out.append(str(getattr(r, "user_message", "") or ""))
            out.append(str(getattr(r, "sedi_response", "") or ""))
        return out
    except Exception:  # noqa: BLE001
        return []


def swim_or_push_up(db: Any, user_id: int, text: str) -> Optional[str]:
    """«شنا» alone: ``"push_up"`` / ``"swim"`` from the words of this message (weight 3), the turns before it (1 each) and the open programme interview
    (home / gym = push-up, a swimming answer = swim); None when the sentences do not decide - then the normal conversation (which sees the whole chat) answers,
    nobody is asked a clarifying question."""
    push = swim = 0
    here = _fold(text)
    push += 3 * len(_PUSH_CUES.findall(here))
    swim += 3 * len(_SWIM_CUES.findall(here))
    for turn in _history(db, user_id) if db is not None and user_id else []:
        f = _fold(turn)
        push += len(_PUSH_CUES.findall(f))
        swim += len(_SWIM_CUES.findall(f))
    try:
        from backend.app.services.i8 import programme_interview as pi

        draft = pi._read(db, user_id) if db is not None and user_id else {}
        kind = ((draft or {}).get("a") or {}).get("kind")
        push += 2 if kind in ("home", "gym", "own") else 0
        swim += 2 if (draft or {}).get("a", {}).get("activity") == "swimming" else 0
    except Exception:  # noqa: BLE001
        pass
    return "push_up" if push > swim else ("swim" if swim > push else None)


def find_move(text: str) -> Optional[str]:
    """The library move a free text names (fa / ar / en), longest name first, or None."""
    t = _fold(text)
    if not t:
        return None
    best: tuple = (0, None)
    for move_id, names in _ALIASES:
        for name in names:
            n = _fold(name)
            if n and re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", t) and len(n) > best[0]:
                best = (len(n), move_id)
    return best[1]


def suitable(move_id: str, limit: bool, limit_areas: set) -> bool:
    """Is the move fine for this user? A known sensitive area removes the moves that load it; an unknown limit keeps only the gentle ones."""
    spec = MOVES.get(move_id)
    if spec is None:
        return move_id in LEGACY
    _act, _kind, _sets, _reps, avoid, gentle = spec
    if not limit:
        return True
    if limit_areas:
        return not (set(avoid) & set(limit_areas))
    return bool(gentle)


def dose(move_id: str, lang: str, sets: Optional[int] = None, reps: Optional[int] = None) -> str:
    spec = MOVES[move_id]
    return sedi_copy.t(f"move.dose.{spec[1]}", lang, sets=sets or spec[2], reps=reps or spec[3])


def note(move_id: str, lang: str, sets: int, reps: int) -> str:
    """The text on a programme item: the steps + the dose (one card per move, the note stays under the 300 characters of the item)."""
    if move_id in MOVES:
        return (sedi_copy.t(f"move.{move_id}.how", lang) + " " + dose(move_id, lang, sets, reps))[:300]
    return sedi_copy.t(f"programme.move.{move_id}", lang, sets=sets, reps=reps)


def answer(move_id: str, lang: str, areas_of_user: Optional[set] = None) -> str:
    """The deterministic «how do I do it» answer: name, steps, common mistake, easier version, a suggested start, and - only when the user's own
    memory names a sensitive area this move loads - one line of care."""
    spec = MOVES[move_id]
    text = sedi_copy.t(
        "move.answer", lang,
        name=sedi_copy.t(f"move.{move_id}.name", lang), how=sedi_copy.t(f"move.{move_id}.how", lang),
        mistake=sedi_copy.t(f"move.{move_id}.mistake", lang), easier=sedi_copy.t(f"move.{move_id}.easier", lang), dose=dose(move_id, lang),
    )
    hit = [a for a in spec[4] if a in (areas_of_user or set())]
    if hit:
        text += "\n\n" + sedi_copy.t("move.caution", lang, area=sedi_copy.t(f"move.area.{hit[0]}", lang))
    return text + "\n\n" + sedi_copy.t("move.answer.close", lang)


def handle(db: Any, user_id: int, message: str, lang: str) -> Optional[str]:
    """«How do I do a plank / push-up / ...?» -> the library answer; «شنا» alone with a how-question -> ONE question (pool or push-up).
    None = not a how-to question about a library move (the normal conversation goes on)."""
    text = " ".join(str(message or "").split())
    if not text or not _HOW.search(_fold(text)):
        return None
    try:  # R-158 part 2: an EXPLICIT «search it» request with the search flag on goes to the research lane (sources + date), not to this table
        from backend.app.services.i5 import health_research as hr

        if hr.enabled() and hr.is_explicit_request(text):
            return None
    except Exception:  # noqa: BLE001
        pass
    move_id = find_move(text)
    if move_id is None:
        if _SWIM.search(_fold(text)) and swim_or_push_up(db, user_id, text) == "push_up":
            move_id = "push_up"  # «شنا» understood from the sentences before: the push-up (no question asked)
        else:
            return None
    sensitive: set = set()
    try:  # R-115: what Sedi already knows about the user's pain is used, never asked again
        from backend.app.services.i8 import interview_engine as eng
        from backend.app.services.i8 import programme_interview as pi

        known = " ".join(t for t in eng.memory_texts(db, user_id, pi._PAIN_KEYS).values() if pi._has_pain(t)) if db is not None else ""  # a recovered / pain-free fact is no caution
        sensitive = pi._areas_in(known) | pi._areas_in(text)
    except Exception:  # noqa: BLE001 - memory is optional here
        sensitive = set()
    return answer(move_id, lang, sensitive)
