"""R-162 (Javad 2026-12-08): the chat TICKS the user's programme. «I did today's workout» / «I did not train, I was tired» / «I had my planned lunch» is understood
as an answer about the programme steps planned for today, recorded through the ONE owner (``programmes.tick``: card, ledger, I7 «done» / «not done» + reason) and
answered with what Sedi recorded and where the week stands - so the chat, the card, the progress chart, the memory and the notifications all tell the same story.

No second engine (R-005): detection is deterministic and narrow (an exercise / meal word + a done / not-done word, no question mark, an open programme step today);
anything else returns None and the normal conversation goes on. Fail-open: any problem = None."""
from __future__ import annotations

import logging
import re
from typing import Optional

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

_EXERCISE = re.compile(r"(?:تمرین|تمرینات|ورزش|تمرين|تمارين|رياضة|رياضه|workout|training|trained|train|exercise|exercised|session|routine|gym)", re.I)
_MEAL_SLOT = {
    "breakfast": re.compile(r"(?:صبحانه|إفطار|افطار|breakfast)", re.I),
    "lunch": re.compile(r"(?:ناهار|غداء|lunch)", re.I),
    "dinner": re.compile(r"(?:شام|عشاء|dinner|supper)", re.I),
    "snack": re.compile(r"(?:میان\s*وعده|میان‌وعده|میانوعده|وجبة خفيفة|snack)", re.I),
}
_PLAN_WORD = re.compile(r"(?:برنامه|برنامج|خطة|plan|programme|program)", re.I)
_DONE = re.compile(
    r"(?:انجام\s*دادم|انجامش\s*دادم|کردم|تموم\s*کردم|تمام\s*کردم|تموم\s*شد|تمام\s*شد|انجام\s*شد|خوردم|خورد[مه]|نوش\s*جان\s*کردم|"
    r"أنهيت|أتممت|انتهيت|نفذت|مارست|تناولت|أكلت|"
    r"\b(?:did|done|finished|completed|had|ate|eaten)\b)", re.I)
_NOT_DONE = re.compile(
    r"(?:نکردم|نتونستم|نتوانستم|انجام\s*ندادم|انجامش\s*ندادم|نرفتم|نخوردم|نشد\b|نتونستم|"
    r"لم\s+(?:أتمرن|أنفذ|أستطع|أمارس|آكل|اكل)|"
    r"\b(?:didn'?t|did\s+not|couldn'?t|could\s+not|skipped|missed|haven'?t)\b)", re.I)
_REASON = (
    ("pain", re.compile(r"(?:درد|ألم|pain|hurt)", re.I)),
    ("too_hard", re.compile(r"(?:سخت|صعب|hard|too\s+difficult)", re.I)),
    ("tired", re.compile(r"(?:خسته|کسل|بی\s*حال|متعب|تعب|tired|exhausted|sick|مریض|مريض)", re.I)),
    ("no_time", re.compile(r"(?:وقت|فرصت|مشغول|وقت\s*نداشتم|مصروف|time|busy)", re.I)),
)
# Codex P2: an earlier day is not today's tick, and an explicit negation next to a done-word is a NOT-done answer.
_PAST_DAY = re.compile(r"(?:دیروز|پریروز|هفتهٔ?\s*پیش|هفته\s*گذشته|شب\s*قبل|أمس|امس|البارحة|الأسبوع\s*الماضي|yesterday|last\s+(?:night|week|month)|days?\s+ago|\bago\b)", re.I)
_NEGATION = re.compile(r"(?:\bnot\b|\bnever\b|n't\b|\bno\b|\bnone\b|\bلم\b|\bلن\b|\bلا\b|هرگز|اصلا|اصلاً|\bنه\b|\bنیست|\bنبود)", re.I)
_TOMORROW_OR_FUTURE = re.compile(r"(?:فردا|بعدا|بعداً|می\s*خوام|میخوام|می‌خواهم|خواهم|سأ|غدا|غدًا|tomorrow|later|will|going\s+to|want\s+to)", re.I)


def _reason_of(text: str) -> str:
    for key, rx in _REASON:
        if rx.search(text):
            return key
    return "other"


def _kind(text: str) -> Optional[tuple]:
    """(domain, slot|None, done) when the sentence is a done / not-done answer about the programme, else None."""
    if not text or "?" in text or "؟" in text or _TOMORROW_OR_FUTURE.search(text) or _PAST_DAY.search(text):
        return None
    not_done = bool(_NOT_DONE.search(text)) or bool(_DONE.search(text) and _NEGATION.search(text))
    done = bool(_DONE.search(text)) and not not_done
    if not (done or not_done):
        return None
    slot = next((k for k, rx in _MEAL_SLOT.items() if rx.search(text)), None)
    if slot and _PLAN_WORD.search(text):
        return "nutrition", slot, done
    if _EXERCISE.search(text):
        return "exercise", None, done
    return None


def _names(card: dict, keys: set) -> str:
    return "، ".join(str(it.get("name") or "") for it in card.get("items") or [] if it.get("key") in keys and it.get("name"))


def handle(db, user_id: int, text: str, lang: str, now=None) -> Optional[str]:
    try:
        from backend.app.services.i8 import programmes as pg

        code = lang if lang in ("fa", "ar", "en") else "fa"
        got = _kind(" ".join((text or "").split()))
        if got is None:
            return None
        domain, slot, done = got
        if domain == "nutrition":
            hit = pg.find_open_for_chat(db, user_id, domain="nutrition", slot=slot, now=now)
            if hit is None:
                return None
            programme, item = hit
            out = pg.tick(db, user_id, programme["id"], item["key"], done=done, reason=_reason_of(text), channel="chat", now=now, lang=code)
        else:
            open_programmes = pg.open_today(db, user_id, "exercise", now=now)
            if not open_programmes:
                return None
            programme = open_programmes[0]
            out = pg.tick(db, user_id, programme["id"], None, done=done, reason=_reason_of(text), channel="chat", now=now, lang=code)
        if not out or not out.get("items"):
            return None
        card = pg.view(db, user_id, out["programme"], now=now, lang=code)
        keys = {it.get("key") for it in out["items"]}
        title = str(programme.get("title") or "")
        if not done:
            reason = _reason_of(text)
            return sedi_copy.t("programme.chat.skipped", code, title=title) + chr(10) * 2 + sedi_copy.t(f"programme.skip.{reason}", code)
        kcal = sum(int(it.get("kcal") or 0) for it in card.get("items") or [] if it.get("key") in keys)
        percent = (card.get("week") or {}).get("percent")
        key = "programme.chat.meal.done" if domain == "nutrition" else "programme.chat.done"
        reply = sedi_copy.t(key, code, title=title, items=_names(card, keys), kcal=kcal)
        if percent is not None:
            reply += " " + sedi_copy.t("programme.chat.week", code, percent=percent)
        return reply
    except Exception:  # noqa: BLE001 - never break the chat
        logger.info("programme_chat_failed")
        return None


# R-166: «برنامهٔ من چیست؟ / فردا چه تمرینی دارم؟ / what is my plan?» is answered from what Sedi RECORDED (the same content lines the chat context carries)
_MINE = re.compile(r"(?:برنامه(?:‌ی)?\s*(?:\S+\s+)?(?:ام|من)\b|برنامهٔ?\s*من\b|برنامه‌ام|(?:چه|چی|کدام|کدوم)\s*(?:تمرین|ورزش|غذا|وعده)\w*\s*(?:دارم|داشتم)|"
                   r"\bmy\s+(?:programme|program|plan|workout|workouts|exercise|meal\s*plan|diet)\b|\bwhat\s+(?:workout|exercise|meal|training)s?\s+do\s+i\s+have\b|"
                   r"برنامجي|خطتي|ما\s+(?:هو|هي)\s+(?:برنامجي|خطتي)|أي\s+تمرين\s+لدي)", re.I)
_ASKING = re.compile(r"(?:چیست|چیه|چی\s*هست|چی\s*بود|کدام|کدوم|بگو|بگویید|نشان\s*بده|نمایش|ببینم|یادآوری|یادم\s*بنداز|دارم\s*[؟?]|\bwhat\b|\bshow\b|\btell\b|\bremind\b|\bwhich\b|\bdo\s+i\s+have\b|"
                     r"ما\s+هو|ما\s+هي|أخبر|اعرض|ذكر|لدي)", re.I)
_BUILD = re.compile(r"(?:می\s*[‌ ]?خوا(?:هم|م)|میخوام|بساز|آماده\s*کن|درست\s*کن|تغییر|عوض|حذف|پاک|\bbuild\b|\bmake\b|\bcreate\b|\bchange\b|\bdelete\b|\bremove\b|\bi\s+want\b|أريد|اريد|أنشئ|احذف)", re.I)
_FOOD_WORD = re.compile(r"(?:غذا|وعده|تغذیه|رژیم|صبحانه|ناهار|شام|meal|diet|food|breakfast|lunch|dinner|غذاء|وجبة)", re.I)
_MOVE_WORD = re.compile(r"(?:تمرین|ورزش|حرکت|workout|exercise|training|gym|تمرين|رياضة|تمارين)", re.I)


def ask(db, user_id: int, text: str, lang: str) -> Optional[str]:
    """The recorded programmes (content, not only titles) when the user asks what their programme is; None for anything else. Fail-open."""
    try:
        t = " ".join((text or "").split())
        if not t or len(t) > 120 or not _MINE.search(t) or _BUILD.search(t):
            return None
        if not (_ASKING.search(t) or "?" in t or "؟" in t):
            return None
        from backend.app.services.i8 import programmes as pg

        code = lang if lang in ("fa", "ar", "en") else "fa"
        cards = pg.list_programmes(db, user_id, lang=code)
        food, move = bool(_FOOD_WORD.search(t)), bool(_MOVE_WORD.search(t))
        if food != move:
            cards = [c for c in cards if c.get("domain") == ("nutrition" if food else "exercise")]
        lines = pg.content_lines(db, user_id, code, cards=cards)
        if not lines:
            return sedi_copy.t("programme.ask.none", code)
        return sedi_copy.t("programme.ask.head", code) + chr(10) * 2 + (chr(10) * 2).join(lines)
    except Exception:  # noqa: BLE001 - never break the chat
        logger.info("programme_ask_failed")
        return None
