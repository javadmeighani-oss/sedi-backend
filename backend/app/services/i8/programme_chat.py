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
