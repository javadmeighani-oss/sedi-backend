"""R-171 P3a (PH-1 of the physio course program, R-134 + R-169): the user's PAIN from 0 to 10, recorded from the chat, kept as a dated trend, and read back.

A physiotherapy course is judged by how the pain changes, so Sedi keeps the numbers (I6 ``medical.pain_log``: «knee 2026-12-10 6; knee 2026-12-12 4», year-month-day,
newest 40) and tells the user the direction in plain words. Boundaries:
  * it never takes over a first complaint: the first number of a region is recorded and the normal conversation / care journey continues (it answers only when
    the number or the words are a safety matter); it speaks when the user is TRACKING (a second number, or the answer to its own question);
  * it asks «how strong is it now, 0 to 10?» only for a region the user already tracks (an entry in the last 30 days), one question, answer kept 24 h in
    ``preferences.pain_draft`` (machine state);
  * safety: the musculoskeletal red-flag guard (``care_journey.msk_guard``) and a score of 8 or more send the user to a doctor / physiotherapist soon;
    a worsening trend gets one direct offer to find a specialist (R-033 yes-routing); no drug or dose advice, no diagnosis, no change to any prescription.
Deterministic, no model call, fail-open (any error = None and the normal chat continues)."""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8 import answer_meaning as am

logger = logging.getLogger(__name__)

DRAFT_DOMAIN, DRAFT_KEY = "preferences", "pain_draft"
LOG_DOMAIN, LOG_KEY = "medical", "pain_log"
IDLE = timedelta(hours=24)
TRACK_DAYS = 30
MAX_ENTRIES = 40
HIGH = 8  # a score of 8..10 is sent to a doctor / physiotherapist soon

_f = am._f
_PAIN = re.compile(_f(r"درد|دردم|دردش|pain|hurts?|ache|ألم|الم|وجع|توجعني"), re.I)

# regions beyond the four of the anatomy owner (PH-5 will fold them into it)
_EXTRA = {
    "elbow": ("آرنج", "elbow", "مرفق"),
    "wrist": ("مچ دست", "wrist", "رسغ"),
    "hip": ("مفصل ران", "ران", "hip", "ورك", "الورك"),
    "ankle": ("مچ پا", "ankle", "كاحل", "الكاحل"),
    "heel": ("پاشنه", "heel", "الكعب"),
}
_EXTRA_RX = {k: re.compile(_f(r"(?<!\w)(?:" + "|".join(v) + r")(?:م|ت|ش|ام|مان)?(?!\w)"), re.I) for k, v in _EXTRA.items()}  # «آرنجم»: the possessive stays attached

_SCORE_A = re.compile(_f(r"(?<![\d.])(\d{1,2})(?:[.,]\d)? ?(?:از|/|out of|of|من|\\) ?(?:10|ده|عشره)(?!\d)"), re.I)
_SCORE_B = re.compile(_f(r"(?:نمره|شدت|درجه|score|level|intensity|مستوى)\D{0,12}?(?<![\d.])(\d{1,2})(?![\d])"), re.I)
_ZERO = re.compile(_f(r"بدون درد|درد ندارم|دیگر درد ندارم|دردم تمام شد|pain ?-?free|no pain|no longer (?:in )?pain|لا الم|لا وجع|ما عاد الم"), re.I)
_BARE = re.compile(r"^\D{0,14}?(\d{1,2})(?:[.,]\d)?\D{0,14}$")
_WORD_NUM = {"صفر": 0, "یک": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10, "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
             "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_ENTRY = re.compile(r"\b([a-z_]+) (\d{4}-\d{2}-\d{2}) (\d{1,2})\b")


def _norm(text: str) -> str:
    return am.norm(text)


# ---- reading the words -------------------------------------------------------------------------------------------------------------------------------
def score_of(text: str, *, answer: bool = False) -> Optional[int]:
    """0..10 from «۶ از ۱۰», «6/10», «نمره ۴», «pain score 7», «بدون درد»; with ``answer`` (Sedi just asked) also a bare «۶» / «six»."""
    t = _norm(text)
    for rx in (_SCORE_A, _SCORE_B):
        m = rx.search(t)
        if m:
            n = int(m.group(1))
            return n if 0 <= n <= 10 else None
    if _ZERO.search(t):
        return 0
    if answer:
        m = _BARE.match(t)
        if m:
            n = int(m.group(1))
            return n if 0 <= n <= 10 else None
        toks = [w for w in t.split() if w in _WORD_NUM]
        if len(toks) == 1 and len(t.split()) <= 4:
            return _WORD_NUM[toks[0]]
    return None


def region_of(text: str) -> str:
    from backend.app.services.i8 import anatomy

    t = _norm(text)
    for name, rx in _EXTRA_RX.items():
        if rx.search(t):
            return name
    return anatomy.find_region(text) or "general"


def area_name(region: str, lang: str) -> str:
    key = f"pain.area.{region}"
    return sedi_copy.t(key if sedi_copy.has(key) else "pain.area.general", lang)


# ---- the log (I6) ---------------------------------------------------------------------------------------------------------------------------------
def _fact(db: Any, user_id: int) -> str:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=LOG_DOMAIN):
            if row.key == LOG_KEY:
                raw = row.value_json
                val = json.loads(raw) if isinstance(raw, str) else raw
                return val if isinstance(val, str) else ""
    except Exception:  # noqa: BLE001
        logger.info("pain_log_read_failed")
    return ""


def entries(db: Any, user_id: int) -> list[tuple[str, date, int]]:
    out = []
    for region, day, score in _ENTRY.findall(_fact(db, user_id)):
        try:
            out.append((region, date.fromisoformat(day), int(score)))
        except ValueError:
            continue
    return out


def _save(db: Any, user_id: int, rows: list[tuple[str, date, int]]) -> bool:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        rows = sorted(rows, key=lambda r: r[1])[-MAX_ENTRIES:]
        write_fact(db, int(user_id), LOG_DOMAIN, LOG_KEY, "; ".join(f"{r} {d.isoformat()} {s}" for r, d, s in rows), source="chat", sensitivity_class="high", commit=True)
        return True
    except Exception:  # noqa: BLE001
        logger.info("pain_log_write_failed")
        return False


def record(db: Any, user_id: int, region: str, score: int, today: date) -> tuple[list[int], bool]:
    """Add (or replace the same day's) entry. Returns the region's scores oldest -> newest and whether the write succeeded."""
    rows = [r for r in entries(db, user_id) if not (r[0] == region and r[1] == today)]
    rows.append((region, today, int(score)))
    ok = _save(db, user_id, rows)
    return [s for r, d, s in sorted(rows, key=lambda x: x[1]) if r == region], ok


def tracks(db: Any, user_id: int, region: str, today: date) -> Optional[int]:
    """The newest score of a region entered in the last 30 days (the user is tracking it), else None."""
    rows = [r for r in entries(db, user_id) if r[0] == region and 0 <= (today - r[1]).days <= TRACK_DAYS]
    return sorted(rows, key=lambda r: r[1])[-1][2] if rows else None


def trend(scores: list[int]) -> str:
    """'first' | 'better' | 'worse' | 'same' | 'worse_again' (the last two moves were both up)."""
    if len(scores) < 2:
        return "first"
    d = scores[-1] - scores[-2]
    if d >= 2 and len(scores) >= 3 and scores[-2] > scores[-3]:
        return "worse_again"
    if d >= 2:
        return "worse"
    if d <= -2:
        return "better"
    return "same"


# ---- the open question (I6 draft) -----------------------------------------------------------------------------------------------------------------
def _read(db: Any, user_id: int) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=DRAFT_DOMAIN):
            if row.key == DRAFT_KEY:
                data = json.loads(row.value_json or "{}")
                if isinstance(data, dict) and data.get("region") and data.get("at"):
                    if datetime.utcnow() - datetime.fromisoformat(str(data["at"])) <= IDLE:
                        return data
    except Exception:  # noqa: BLE001
        logger.info("pain_draft_read_failed")
    return {}


def _write(db: Any, user_id: int, draft: dict) -> None:
    from backend.app.services.i6.memory_writes import write_fact

    draft = dict(draft)
    draft["at"] = datetime.utcnow().replace(microsecond=0).isoformat()
    write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, draft, commit=True)


def _clear(db: Any, user_id: int) -> None:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), DRAFT_DOMAIN, DRAFT_KEY, {}, commit=True)
    except Exception:  # noqa: BLE001
        logger.info("pain_draft_clear_failed")


def _interview_open(db: Any, user_id: int) -> bool:
    try:
        from backend.app.services.i8 import programme_interview as pi

        return bool(pi._read(db, int(user_id)))
    except Exception:  # noqa: BLE001
        return False


# ---- the reply ------------------------------------------------------------------------------------------------------------------------------------
def _reply(region: str, scores: list[int], saved: bool, msg: str, lang: str, *, answered: bool) -> Optional[str]:
    from backend.app.services.care_journey import msk_guard

    score = scores[-1]
    t = sedi_copy.t
    area = area_name(region, lang)
    kind = trend(scores)
    level = msk_guard.level(msg)
    safety = msk_guard.care_text(level, lang) or (t("pain.high", lang) if score >= HIGH else None)
    if kind == "first" and not answered and not safety:
        return None  # a first complaint stays with the normal conversation / care journey
    parts = [t("pain.recorded", lang, area=area, score=score) if saved else t("pain.heard", lang, area=area, score=score)]
    if kind == "first":
        parts.append(t("pain.first", lang))
    else:
        series = "، ".join(str(s) for s in scores[-5:]) if lang in ("fa", "ar") else ", ".join(str(s) for s in scores[-5:])
        parts.append(t(f"pain.trend.{kind}", lang, prev=scores[-2], score=score, series=series))
    if safety:
        parts.append(safety)
    if level != "urgent" and kind in ("worse", "worse_again"):
        parts.append(t("pain.offer", lang))  # the one direct offer is the LAST sentence (a question)
    return "\n\n".join(parts)


def handle(db: Any, user_id: Optional[int], text: str, lang: str) -> Optional[str]:
    """The pain-tracking answer, or None (not this subject / a first complaint without a safety matter / any error)."""
    try:
        if db is None or not user_id or not text or not text.strip():
            return None
        from backend.app.services.i8 import today as td

        uid = int(user_id)
        msg = " ".join(text.split())
        today = td._local_today(db, uid, None)
        draft = _read(db, uid)
        if draft:
            _clear(db, uid)
            score = score_of(msg, answer=True)
            named = region_of(msg)
            if score is not None and named in ("general", str(draft["region"])) and not am.mentions_other_person(msg):
                region = str(draft["region"])
                scores, ok = record(db, uid, region, score, today)
                return _reply(region, scores, ok, msg, lang, answered=True)
            # a different region named in the answer (or another person) is a new complaint: it goes the normal way below
        if am.mentions_other_person(msg) or _interview_open(db, uid) or not _PAIN.search(_norm(msg)):
            return None
        region = region_of(msg)
        score = score_of(msg)
        if score is None:
            from backend.app.services.care_journey import msk_guard

            flagged = msk_guard.care_text(msk_guard.level(msg), lang)
            if flagged:
                return flagged  # Codex P1, PR 288: a red flag is answered BEFORE any tracking question
            last = tracks(db, uid, region, today)
            if last is None:
                return None  # not tracking this region: the normal conversation takes the complaint
            _write(db, uid, {"region": region})
            return sedi_copy.t("pain.ask", lang, area=area_name(region, lang), last=last)
        scores, ok = record(db, uid, region, score, today)
        return _reply(region, scores, ok, msg, lang, answered=False)
    except Exception:  # noqa: BLE001
        logger.info("pain_log_failed")
        return None
