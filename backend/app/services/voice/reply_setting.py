# backend.app.services.voice.reply_setting
"""R-184 am.3: the «Sedi replies with voice» switch of the chat box. Sending voice is always possible; Sedi speaking back is ON only after the
user switches it on. Default OFF.

Stored as ONE I6 fact ``preferences.voice_reply`` = {"reply_with_voice": bool} (consent-gated write like ``plan_settings``; vocabulary only,
no migration). Without memory consent the value cannot be stored: the route says so and the app keeps its own copy.
"""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

FACT_DOMAIN = "preferences"
FACT_KEY = "voice_reply"


def _stored(db: Session, user_id: int) -> dict:
    from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

    for row in list_facts_readonly_or_empty(db, user_id, domain=FACT_DOMAIN):
        if row.key == FACT_KEY:
            try:
                data = json.loads(row.value_json or "{}")
            except (TypeError, ValueError):
                return {}
            return data if isinstance(data, dict) else {}
    return {}


def get_reply_with_voice(db: Session, user_id: int) -> bool:
    """False unless the user switched it on (never raises: an unreadable value is OFF)."""
    try:
        return _stored(db, user_id).get("reply_with_voice") is True
    except Exception:  # noqa: BLE001
        return False


def save_reply_with_voice(db: Session, user_id: int, enabled: bool) -> bool:
    """Consent-gated I6 write; raises ConsentDenied / MemoryWriteError like every other I6 write. Returns the stored value."""
    from backend.app.services.i6.memory_writes import write_fact

    value = bool(enabled)
    write_fact(db, user_id, FACT_DOMAIN, FACT_KEY, {"reply_with_voice": value}, commit=True)
    return value
