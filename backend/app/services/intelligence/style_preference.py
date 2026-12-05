# backend.app.services.intelligence.style_preference
"""R-152 brick 1 (D-711 F2): an EXPLICIT style command in chat («کوتاه جواب بده», «answer briefly», «أجب باختصار») is recorded at once in the
EXISTING I6 key ``preferences.response_length`` (CR-04D owner: ``adaptive_interaction``; values brief | detailed) and read back for every
later reply, so the preference survives the turn instead of being forgotten after one «حتماً».

No new key, store or schema (R-005/R-152). Deterministic (no model). Consent-gated through ``write_fact`` / the read-only fact reader;
without consent the command still applies to the current reply but nothing is stored. Never raises."""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

DOMAIN = "preferences"
KEY = "response_length"
_MAX_WORDS = 10
_NEGATED = re.compile(
    r"(?:\bdo\s*not\b|\bdon'?t\b|\bnever\b|\bno\s+(?:short|brief|detail)|نده|ندی|نکن|نباش|نباید|نمی[‌ ]?خواهم|نمی[‌ ]?خوام|"
    r"لا\s|لا$|لا\s*تجب|لا\s*تشرح)",
    re.I,
)

_BRIEF = re.compile(
    r"(?:(?:کوتاه(?:[‌ ]?تر)?|مختصر(?:[‌ ]?تر)?)\s*(?:جواب|پاسخ|بگ|بنویس|توضیح|صحبت|حرف|باش|بده|بدی)"
    r"|(?:جواب|پاسخ|توضیح|حرف|صحبت)(?:[‌ ]?(?:ها|هات|هایت|ت))?\s*(?:را|رو)?\s*(?:کوتاه|مختصر)"
    r"|(?:کوتاه|مختصر)\s*(?:و\s*مفید\s*)?(?:بگو|بگین|بنویس)"
    r"|keep\s+(?:it|them|answers?|replies|responses)\s+(?:short|brief)"
    r"|(?:answer|reply|respond|talk|write|speak)\s+(?:in\s+)?(?:short|brief(?:ly)?|concise(?:ly)?)"
    r"|be\s+(?:brief|concise|short)"
    r"|(?:shorter|short|brief|concise)\s+(?:answers?|replies|responses)"
    r"|(?:أجب|اجب|جاوب|رد|تكلم|اكتب)\S{0,3}\s*(?:باختصار|بإيجاز|بشكل\s*مختصر)"
    r"|(?:إجابات|اجابات|ردود)\s*(?:قصيرة|مختصرة))",
    re.I,
)
_DETAILED = re.compile(
    r"(?:مفصل(?:[‌ ]?تر)?\s*(?:توضیح|جواب|پاسخ|بگو|بنویس)"
    r"|(?:توضیح|جواب|پاسخ)\s*(?:را|رو)?\s*مفصل"
    r"|با\s*جزئیات\s*(?:توضیح|جواب|پاسخ|بگو)"
    r"|(?:answer|explain|reply|respond)\s+(?:in\s+)?(?:more\s+)?detail"
    r"|detailed\s+(?:answers?|replies|responses)"
    r"|(?:اشرح|أجب|اجب)\S{0,3}\s*(?:بالتفصيل|بتفصيل))",
    re.I,
)


def detect_style_command(message: str) -> Optional[str]:
    """'brief' | 'detailed' | None. Only a SHORT message that is itself the request («کوتاه جواب بده») - a topic sentence that merely
    contains the word «کوتاه» is not a command."""
    text = " ".join((message or "").split())
    if not text or len(text.split()) > _MAX_WORDS:
        return None
    if _NEGATED.search(text):  # «do not keep it short» / «کوتاه جواب نده» is not a request for that style (Codex P2, PR 262)
        return None
    if _DETAILED.search(text):
        return "detailed"
    if _BRIEF.search(text):
        return "brief"
    return None


def read_stored_response_length(db, user_id: int) -> Optional[str]:
    """The user's stored preference ('brief' | 'detailed') through the consent-gated read-only fact reader; None when unknown."""
    if db is None or not user_id:
        return None
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=DOMAIN):
            if row.key == KEY:
                value = json.loads(getattr(row, "value_json", None) or "null")
                if isinstance(value, dict):
                    value = value.get("value") or value.get("text")
                value = str(value or "").strip().casefold()
                if value in ("brief", "detailed"):
                    return value
    except Exception:  # noqa: BLE001 - fail-open
        logger.info("style_preference_read_failed")
    return None


def capture_style_command(db, user_id: int, message: str) -> Optional[str]:
    """If ``message`` is an explicit style command, record it (consent-gated) and return the value; None otherwise. The value is
    returned even when it could not be stored, so the current reply still follows it."""
    value = detect_style_command(message)
    if value is None:
        return None
    try:
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), DOMAIN, KEY, value, source="chat", commit=True)
    except Exception:  # noqa: BLE001 - no consent / any problem: the reply still follows the command
        logger.info("style_preference_write_skipped")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    return value
