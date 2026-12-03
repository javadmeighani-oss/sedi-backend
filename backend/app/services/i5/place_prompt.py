"""R-131 am.1 (Javad 2026-12-04, D-608): a «near me» request (physiotherapy: nearness decides the order) while the user has NO confirmed home point.

Sedi answers at once from the neighbourhood centre, then asks the user - in her own words, once a day - to save and confirm the home location in
the profile («مکان‌های من»); after it is saved she repeats the search from the precise point. Everything is derived from the user's own recent
turns (the consent-gated, retention-filtered I7 reader) and the I6 place's ``set_at``: NO new storage, no new vocabulary key, no scheduler.
Fail-open: any problem = the plain answer, no promise (a promise is made only when Sedi can keep it: memory.read consent is required)."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

ASK_KEY = "places.ask_home"
RESUMED_KEY = "places.resumed"
RESUME_REQUEST_KEY = "places.resume_request"
ASK_EVERY = timedelta(hours=24)  # at most one request a day
RESUME_WINDOW = timedelta(days=7)  # the ask is forgotten a week later
_MAX_WORDS = 6  # a short reply; a real new question is never rewritten
_MAX_ROWS = 300  # a safety cap on the time window (not a recency limit: the window is applied first)
# The reply must ACKNOWLEDGE the save / ask to search again - a short NEW question («how can I improve my sleep») is never rewritten (Codex P2, PR 244).
_ACK = re.compile(
    r"(?<!\w)(?:ثبت\s*(?:کردم|شد)|ثبتش|ذخیره|تایید|تأیید|انجام\s*(?:شد|دادم)|کردم|شد|حله|اوکی|باشه|آماده|تمام|دوباره|بگرد|جست\s*و?\s*جو"
    r"|done|saved|ok|okay|ready|confirmed?|did\s+it|search\s+again|go\s+ahead|again"
    r"|سجّ?لت|حفظت|تم|انتهيت|جاهز|حسنا|حسناً|أكدت|اكدت|ابحث|مرة\s+أخرى)(?!\w)", re.I)


def _squash(text: Optional[str]) -> str:
    return re.sub(r"[\W_]+", "", (text or "").lower())


def _is(reply: Optional[str], key: str) -> bool:
    body = _squash(reply)
    if not body:
        return False
    for lang in ("fa", "ar", "en"):
        for variant in sedi_copy.variants(key, lang):
            if _squash(variant)[:16] and _squash(variant)[:16] in body:  # the opening words: robust to typography changes later in the text
                return True
    return False


def is_ask_reply(reply: Optional[str]) -> bool:
    return _is(reply, ASK_KEY)


def is_resumed_reply(reply: Optional[str]) -> bool:
    return _is(reply, RESUMED_KEY)


def _is_nearness_request(request_text: str, lang: str) -> bool:
    from backend.app.services.i5 import care_navigation_directory as cn
    from backend.app.services.i5.site_readers import NEARNESS_FIRST

    req = cn.parse_care_nav_request(request_text or "", language=lang)
    return (req.specialty_or_service or "") in NEARNESS_FIRST


def _recent_rows(db: Any, user_id: int, since: Optional[datetime] = None) -> Optional[list]:
    """The user's turns of the last ``since`` window, newest first (the window is applied BEFORE the row cap, so ordinary chat activity never hides
    Sedi's earlier request); None when memory.read is not granted (then nothing can be promised or continued)."""
    from backend.app.services.i6.consent_service import PERM_READ, has_permission_readonly
    from backend.app.services.i7.retention import query_eligible_raw

    if not has_permission_readonly(db, user_id, PERM_READ):
        return None
    return list(query_eligible_raw(db, user_id, since=since, limit=_MAX_ROWS) or [])


def resume(db: Any, user_id: Optional[int], message: str, lang: str) -> tuple:
    """(message, resumed): the user was asked to save the home point, did it since, and now sends a short reply -> that reply IS «search again»
    (an explicit physiotherapy request; the stored problem / area complete it from memory, R-114). Otherwise the message is returned unchanged."""
    try:
        if db is None or not user_id or not message or len(message.split()) > _MAX_WORDS or "?" in message or "؟" in message or not _ACK.search(message):
            return message, False
        from backend.app.services.i6.user_places import place_set_at, user_origin

        if user_origin(db, user_id) is None:
            return message, False
        rows = _recent_rows(db, user_id, datetime.utcnow() - RESUME_WINDOW)
        if not rows:
            return message, False
        saved_at = place_set_at(db, user_id, "home")
        now = datetime.utcnow()
        for row in rows:  # newest first
            reply = getattr(row, "sedi_response", None)
            if is_resumed_reply(reply):
                return message, False  # already continued once
            if is_ask_reply(reply):
                asked = getattr(row, "created_at", None)
                asked = asked.replace(tzinfo=None) if asked is not None else None
                if asked is None or now - asked > RESUME_WINDOW or saved_at is None or saved_at < asked:
                    return message, False  # too old, or the point was saved before she asked (nothing new to continue)
                code = lang if lang in ("fa", "ar", "en") else "en"
                return sedi_copy.t(RESUME_REQUEST_KEY, code), True
        return message, False
    except Exception:  # noqa: BLE001
        logger.info("place_prompt_resume_failed")
        return message, False


def decorate(db: Any, user_id: Optional[int], directory_message: Optional[str], request_text: str, lang: str, *, resumed: bool = False) -> Optional[str]:
    """The finished doctor / physiotherapy answer + (a) the «saved, here is the precise search» line when this turn resumed, or (b) the one-a-day
    request to save the home point when a nearness request had no confirmed point. Unchanged otherwise (fail-open)."""
    try:
        if db is None or not user_id or not directory_message:
            return directory_message
        code = lang if lang in ("fa", "ar", "en") else "en"
        if resumed:
            return sedi_copy.t(RESUMED_KEY, code) + chr(10) * 2 + directory_message
        from backend.app.services.i5.care_nav_interview import is_place_question
        from backend.app.services.i6.user_places import user_origin

        if is_place_question(directory_message) or not _is_nearness_request(request_text, code) or user_origin(db, user_id) is not None:
            return directory_message
        rows = _recent_rows(db, user_id, datetime.utcnow() - ASK_EVERY)
        if rows is None:
            return directory_message  # no memory.read: Sedi could not continue the search, so she does not promise to
        now = datetime.utcnow()
        for row in rows:
            created = getattr(row, "created_at", None)
            if created is not None and now - created.replace(tzinfo=None) > ASK_EVERY:
                break
            if is_ask_reply(getattr(row, "sedi_response", None)):
                return directory_message  # asked within the last day already
        return directory_message.rstrip() + chr(10) * 2 + sedi_copy.t(ASK_KEY, code)
    except Exception:  # noqa: BLE001
        logger.info("place_prompt_decorate_failed")
        return directory_message
