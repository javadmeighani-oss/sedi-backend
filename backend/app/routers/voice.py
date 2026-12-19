# app/routers/voice.py
"""R-184 / R-185 V1b: Sedi speaks. ``POST /voice/speak`` reads aloud a reply Sedi already gave THIS user (by turn id, never free text).

JWT identity only. 404 FEATURE_DISABLED until SEDI_VOICE_SPEAK_ENABLED is set. The text of the chat is never affected: a reader failure is a 503.
Usage is metered as ``voice_assistant`` (replies <15 min apart = one conversation); NO cap is set (R-186 am.2) — only the infrastructure exists.
"""
import os

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.orm import Session

from backend.app import models
from backend.app.database import get_db
from backend.app.routers.auth_otp import get_current_user
from backend.app.services.i6.consent_service import PERM_READ, has_permission
from backend.app.services.i7.retention import eligible_raw_filter
from backend.app.services.plans import entitlements as plans
from backend.app.services.voice import speech_text, tts

router = APIRouter()


def speak_enabled() -> bool:
    return os.environ.get("SEDI_VOICE_SPEAK_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


class SpeakBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brief: StrictBool = False
    turn_id: int = Field(..., ge=1, description="The stored chat turn whose Sedi reply is read aloud (must belong to the caller)")


def _lang(turn: models.Memory, user: models.User) -> str:
    raw = (getattr(turn, "language", None) or getattr(user, "preferred_language", None) or "fa").split("-")[0].lower()
    return raw if raw in ("fa", "ar", "en") else "fa"


@router.post("/speak")
def speak(body: SpeakBody, auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not speak_enabled():
        raise HTTPException(status_code=404, detail="FEATURE_DISABLED")
    # Codex P1 (round 3): reading a stored reply back needs the same memory.read consent as the history and the audio player
    try:
        allowed = bool(has_permission(db, auth_user.id, PERM_READ))
    except Exception:  # noqa: BLE001
        allowed = False
    if not allowed:
        raise HTTPException(status_code=403, detail="MEMORY_READ_NOT_GRANTED")
    # Codex P1: only turns the history itself would show (a turn made ineligible after a failed finalisation is never read aloud)
    turn = (
        eligible_raw_filter(db.query(models.Memory))
        .filter(models.Memory.id == body.turn_id, models.Memory.user_id == auth_user.id)
        .first()
    )
    if turn is None:
        raise HTTPException(status_code=404, detail="NOT_FOUND")  # also for someone else's turn: never reveal it exists
    text = (turn.sedi_response or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="NOTHING_TO_SPEAK")
    plans.require(db, auth_user.id, "voice_assistant")  # 429 only when enforcement is ON and a cap is set (none today)
    lang = _lang(turn, auth_user)
    reading = speech_text.brief_reading(text, lang) if body.brief else text
    try:
        res = tts.synthesize(reading, lang, scope=(auth_user.id, turn.id))
    except tts.SpeechUnavailable:
        raise HTTPException(status_code=503, detail="SPEECH_UNAVAILABLE")
    plans.record(db, auth_user.id, "voice_assistant", model=res.model, tokens_in=res.tokens_in, tokens_out=res.tokens_out)
    return Response(
        content=res.audio,
        media_type=res.mime,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                 "X-Sedi-Speech-Truncated": "1" if res.truncated else "0",
                 "X-Sedi-Speech-Brief": "1" if reading != text else "0"},
    )


class VoiceSettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reply_with_voice: bool


@router.get("/settings")
def voice_settings(auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """R-184 am.3: the user's «Sedi replies with voice» switch (default OFF). Readable even while the reader itself is still off."""
    from backend.app.services.voice.reply_setting import get_reply_with_voice

    return {"reply_with_voice": get_reply_with_voice(db, auth_user.id), "speak_available": speak_enabled()}


@router.put("/settings")
def voice_settings_save(body: VoiceSettingsBody, auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Stores the switch as a consent-gated I6 fact. 403 MEMORY_WRITE_NOT_GRANTED without memory consent: the app then keeps its own copy."""
    from backend.app.services.i6.consent_service import ConsentDenied
    from backend.app.services.i6.memory_writes import MemoryWriteError
    from backend.app.services.voice.reply_setting import save_reply_with_voice

    try:
        value = save_reply_with_voice(db, auth_user.id, body.reply_with_voice)
    except ConsentDenied:
        raise HTTPException(status_code=403, detail="MEMORY_WRITE_NOT_GRANTED")
    except MemoryWriteError:
        raise HTTPException(status_code=422, detail="SETTING_NOT_SAVED")
    return {"reply_with_voice": value, "speak_available": speak_enabled()}
