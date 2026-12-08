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

from backend.app.services.i8.move_catalog import SPECS

# id -> (activity, dose kind, sets, default reps / seconds, body areas that need care, gentle enough for an unknown limit)
MOVES: dict = {mid: row[:6] for mid, row in SPECS.items()}
CATEGORY: dict = {mid: row[6] for mid, row in SPECS.items()}  # «home» | «physio»
REGION: dict = {mid: row[7] for mid, row in SPECS.items()}  # the body part it works / rehabilitates (legs, back, core, chest, shoulders, arms, hips, neck, knee, ankle, wrist, balance, cardio)
LEGACY: set = set()  # the older session moves are ordinary library moves now (kept for imports)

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
    r"(?:چطور|چگونه|چجور|چه جور|طرز|نحوه|روش|آموزش|اموزش|یاد بده|یادم بده|یاد بدی|درست انجام|\bhow\b|\bteach\b|كيف|کیف|طریقة|طریقه|علمني|اشرح|شرح|"
    r"نشان\s*(?:م\s*)?بده|نشونم\s*بده|فیلم|ویدیو|ویدئو|ويديو|فيديو|فیدیو|تصویر|عکس|لینک|\bshow\s+me\b|\bvideo\b|\bpicture\b|\bphoto\b|\bimage\b|\blink\b|صورة|صوره|أرني|ارني)",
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


_SHORT = 4


def _name_aliases() -> tuple:
    """Every move is also recognised by its own name in fa / ar / en (and the part before a bracket) - folded, not shorter than 4 letters."""
    out: list = []
    for mid in MOVES:
        names: list = []
        for lang in ("fa", "ar", "en"):
            full = sedi_copy.t(f"move.{mid}.name", lang)
            names += [full, re.sub(r"\s*\(.*?\)", "", full)]
            names += [x.strip() for x in re.findall(r"\((.*?)\)", full)]
        out.append((mid, tuple(dict.fromkeys(n for n in names if len(n.strip()) >= _SHORT))))
    return tuple(out)


_ALL: list = []


def _aliases() -> tuple:
    """The explicit names people use + every move's own names (built once)."""
    if not _ALL:
        _ALL.append(tuple(_ALIASES) + _name_aliases())
    return _ALL[0]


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
    for move_id, names in _aliases():
        for name in names:
            n = _fold(name)
            if n and re.search(r"(?<![\w])" + re.escape(n) + r"(?:s|es)?(?![\w])", t) and len(n) > best[0]:
                best = (len(n), move_id)
    return best[1]


def find_moves(text: str, db: Any = None, user_id: int = 0, limit: int = 3) -> list:
    """Every library move a message names, in the order said (the longest name wins an overlap); a bare «شنا» that the sentences decide to be the push-up joins them."""
    t = _fold(text)
    spans: list = []
    for move_id, names in _aliases():
        for name in names:
            n = _fold(name)
            if not n:
                continue
            for m in re.finditer(r"(?<![\w])" + re.escape(n) + r"(?:s|es)?(?![\w])", t):
                spans.append((m.start(), m.end(), move_id))
    for m in _SWIM.finditer(t):
        if swim_or_push_up(db, user_id, text) == "push_up":
            spans.append((m.start(), m.end(), "push_up"))
    spans.sort(key=lambda x: (-(x[1] - x[0]), x[0]))
    taken: list = []
    for st, en, mid in spans:
        if all(en <= a or st >= b for a, b, _ in taken):
            taken.append((st, en, mid))
    out: list = []
    for _st, _en, mid in sorted(taken):
        if mid not in out:
            out.append(mid)
    return out[:limit]


def suitable(move_id: str, limit: bool, limit_areas: set) -> bool:
    """Is the move fine for this user? A known sensitive area removes the moves that load it; an unknown limit keeps only the gentle ones."""
    spec = MOVES.get(move_id)
    if spec is None:
        return False
    _act, _kind, _sets, _reps, avoid, gentle = spec
    if not limit:
        return True
    if limit_areas:
        return not (set(avoid) & set(limit_areas))
    return bool(gentle)


def dose(move_id: str, lang: str, sets: Optional[int] = None, reps: Optional[int] = None) -> str:
    spec = MOVES[move_id]
    if CATEGORY.get(move_id) == "warmup":  # R-158 am.3: a warm-up move is slow circles / swings, not rounds
        return sedi_copy.t("move.dose.warmup", lang, reps=reps or spec[3])
    return sedi_copy.t(f"move.dose.{spec[1]}", lang, sets=sets or spec[2], reps=reps or spec[3])


def note(move_id: str, lang: str, sets: int, reps: int) -> str:
    """The text on a programme item: the steps + the dose (one card per move, the note stays under the 300 characters of the item)."""
    head = sedi_copy.t(f"move.{move_id}.name", lang) + ": "
    tail = " " + dose(move_id, lang, sets, reps)
    how = sedi_copy.t(f"move.{move_id}.how", lang)
    room = 300 - len(head) - len(tail)
    if len(how) > room:  # the dose always survives: cut the steps at the last full sentence that fits
        cut = how[:room]
        stop = max(cut.rfind(". "), cut.rfind("؛"), cut.rfind("."))
        how = cut[: stop + 1] if stop > 40 else cut.rstrip()
    return head + how + tail


def brief(move_id: str, lang: str) -> str:
    """R-164: the short card text of a move inside a programme - the steps and the dose (the full answer with mistake / easier version stays one question away)."""
    return sedi_copy.t(f"move.{move_id}.how", lang) + "\n\n" + dose(move_id, lang)


def answer(move_id: str, lang: str, areas_of_user: Optional[set] = None, close: bool = True) -> str:
    """The deterministic «how do I do it» answer: name, steps, common mistake, easier version, a suggested start, and - only when the user's own
    memory names a sensitive area this move loads - one line of care."""
    spec = MOVES[move_id]
    text = sedi_copy.t(
        "move.answer", lang,
        name=sedi_copy.t(f"move.{move_id}.name", lang), how=sedi_copy.t(f"move.{move_id}.how", lang),
        mistake=sedi_copy.t(f"move.{move_id}.mistake", lang), easier=sedi_copy.t(f"move.{move_id}.easier", lang), dose=dose(move_id, lang),
    )
    if CATEGORY.get(move_id) == "physio":
        text += "\n\n" + sedi_copy.t("move.physio.note", lang)
    hit = [a for a in spec[4] if a in (areas_of_user or set())]
    if hit:
        text += "\n\n" + sedi_copy.t("move.caution", lang, area=sedi_copy.t(f"move.area.{hit[0]}", lang))
    if CATEGORY.get(move_id) == "home" and spec[0] == "home_workout":  # R-158 am.3: a strength / cardio move never starts cold
        text += "\n\n" + sedi_copy.t("move.warmup.remind", lang)
    return text + ("\n\n" + sedi_copy.t("move.answer.close", lang) if close else "")


_LIST_ASK = re.compile(
    r"(?:(?:لیست|فهرست|چه حرکت|کدام حرکت|چه تمرین|کدام تمرین|حرکات|تمرینات|تمرین ها|حرکت ها|(?:which|what)\s+(?:\w+\s+){0,2}(?:moves|exercises)|list of|"
    r"أي تمارين|ما هي التمارين|قائمة)\s*)", re.I)
_LIST_SCOPE_PHYSIO = re.compile(r"(?:فیزیوتراپی|توانبخشی|physio|rehab|علاج\s+(?:ال)?طبيعي|العلاج\s+الطبيعي|فيزيو)", re.I)
_LIST_SCOPE_HOME = re.compile(r"(?:خانگی|خونه|خانه|منزل|home|بیت|بيت|منزلي)", re.I)
_LIST_VERB = re.compile(r"(?:بلدی|می ?دانی|میدونی|داری|بگو|نشان بده|بده|بشناسی|know|show|give|list|tell|تعرف|اعرض)", re.I)


def list_reply(message: str, lang: str) -> Optional[str]:
    """«Which home / physiotherapy moves do you know?» - the library's own list, grouped by body part (names only; ask for one by name to get its steps)."""
    f = _fold(message) + " " + str(message or "")  # the Arabic spellings of the patterns match the original text, the Persian ones the folded one
    if not _LIST_ASK.search(f) or not _LIST_VERB.search(f):
        return None
    physio = bool(_LIST_SCOPE_PHYSIO.search(f))
    home = bool(_LIST_SCOPE_HOME.search(f))
    if not physio and not home:
        return None
    wanted = "physio" if physio and not home else ("home" if home and not physio else None)
    groups: dict = {}
    for mid, cat in CATEGORY.items():
        if wanted and cat != wanted and not (wanted == "home" and cat == "warmup"):  # R-159: the warm-up moves are home moves in the list
            continue
        groups.setdefault(REGION.get(mid, ""), []).append(sedi_copy.t(f"move.{mid}.name", lang))
    sep = "، " if lang in ("fa", "ar") else ", "
    lines = [f"{sedi_copy.t(f'move.region.{r}', lang)}: " + sep.join(names) for r, names in sorted(groups.items())]
    return sedi_copy.t("move.list.head", lang) + "\n" + "\n".join(lines) + "\n\n" + sedi_copy.t("move.list.tail", lang)


_WARM = re.compile(r"(?:گرم کردن|گرم کنم|گرم بشم|گرم شدن|گرم کنیم|warm up|warmup|warming up|احماء|إحماء|اسخن|تسخین)")
_WARM_NOT = re.compile(r"(?:غذا|شام|ناهار|صبحانه|آب|اب |چای|نان|سوپ|food|water|meal|soup|dinner|lunch|tea|طعام|(?<![\w])الماء)")
_WARM_ASK = re.compile(r"(?:چطور|چگونه|چجور|چه جور|طرز|نحوه|روش|آموزش|اموزش|یاد|توضیح|بگو|چیست|چیه|چی |چه |لازم|باید|مهم|\bhow\b|\bwhat\b|explain|should|need|\bwhy\b|کیف|كيف|اشرح|علمني|لماذا|ما هو|[?؟])", re.I)


def warmup_reply(message: str, lang: str) -> Optional[str]:
    """R-158 am.3: a question about warming the body up before exercise -> the explained five-minute warm-up (why + steps + the gentle variant)."""
    f = _fold(message)
    if not _WARM.search(f) or _WARM_NOT.search(f):
        return None
    if not _WARM_ASK.search(f) and len(f.split()) > 4:  # Codex P2, PR 272: the short command Sedi advertises («گرم‌کردن بدن», «warm-up», «إحماء الجسم») is a request on its own
        return None
    return sedi_copy.t("warmup.answer", lang)


def media_targets(db: Any, user_id: int, message: str) -> list:
    """The library moves a how-to / warm-up reply was about - the pictures and videos of these are shown below it (R-158 am.2)."""
    text = " ".join(str(message or "").split())
    if warmup_reply(text, "en"):
        return ["march_in_place", "arm_circles"]
    return find_moves(text, db, user_id) if text and _HOW.search(_fold(text)) else []


def handle(db: Any, user_id: int, message: str, lang: str) -> Optional[str]:
    """«How do I do a plank / push-up / ...?» -> the library answer; «شنا» alone with a how-question -> ONE question (pool or push-up).
    None = not a how-to question about a library move (the normal conversation goes on)."""
    text = " ".join(str(message or "").split())
    warm = warmup_reply(text, lang) if text else None
    if warm:
        return warm
    if text and not _HOW.search(_fold(text)):
        return list_reply(text, lang)  # «which home / physiotherapy moves do you know?»
    if not text:
        return None
    try:  # R-158 part 2: an EXPLICIT «search it» request with the search flag on goes to the research lane (sources + date), not to this table
        from backend.app.services.i5 import health_research as hr

        if hr.enabled() and hr.is_explicit_request(text):
            return None
    except Exception:  # noqa: BLE001
        pass
    moves = find_moves(text, db, user_id)  # «شنا و دراز و نشست»: every move named, the bare «شنا» read from the conversation (no question)
    if not moves:
        return None
    sensitive: set = set()
    try:  # R-115: what Sedi already knows about the user's pain is used, never asked again
        from backend.app.services.i8 import interview_engine as eng
        from backend.app.services.i8 import programme_interview as pi

        known = " ".join(t for t in eng.memory_texts(db, user_id, pi._PAIN_KEYS).values() if pi._has_pain(t)) if db is not None else ""  # a recovered / pain-free fact is no caution
        sensitive = pi._areas_in(known) | (pi._areas_in(text) if pi._has_pain(text) else set())  # «squats without hurting my knees» states no pain
    except Exception:  # noqa: BLE001 - memory is optional here
        sensitive = set()
    return "\n\n".join(answer(m, lang, sensitive, close=(n == len(moves) - 1)) for n, m in enumerate(moves))
