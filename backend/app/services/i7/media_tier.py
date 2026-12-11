# backend.app.services.i7.media_tier
"""R-185 / R-185 am.1 (M1): the media storage tier behind ``attachments.AttachmentStore`` — voice (and later images) kept as DATA.

Scope (V1, infrastructure only, no training use):
- Bytes are SEALED (Fernet, key ``SEDI_MEDIA_KEY`` or derived from the server secret) before they reach the database column; legacy plain rows still read.
- User VOICE bytes are kept only when ``SEDI_MEDIA_RETAIN_AUDIO_ENABLED`` is on (default OFF until the server upgrade), only when the bytes were
  really sealed, and only inside a per-user daily byte cap. Otherwise the existing behaviour stays: the audio is dropped right after transcription.
- The TRANSCRIPT (``UserAttachment.summary`` + the chat turn in I7) always stays; the audio BYTES are deleted after ``audio_retention_days()`` (default 90)
  by ``purge_expired_audio`` — run by the one existing scheduler (no second scheduler, R-005).
- Everything fails open: a missing cipher or a purge error never breaks chat, upload or transcription.
"""
from __future__ import annotations

import base64
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app import models

MAGIC = b"SMEDv1:"
DEFAULT_RETENTION_DAYS = 90
DEFAULT_AUDIO_BYTES_PER_USER_DAY = 30 * 1024 * 1024


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def media_tier_enabled() -> bool:
    """New bytes are sealed before storage (default OFF; legacy behaviour unchanged)."""
    return _flag("SEDI_MEDIA_TIER_ENABLED") or retain_audio_enabled()


def retain_audio_enabled() -> bool:
    """Voice bytes are kept (sealed) until the retention window ends instead of being dropped after transcription (default OFF)."""
    return _flag("SEDI_MEDIA_RETAIN_AUDIO_ENABLED")


def audio_retention_days() -> int:
    try:
        n = int(os.environ.get("SEDI_MEDIA_AUDIO_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))
    except ValueError:
        n = DEFAULT_RETENTION_DAYS
    return max(1, min(n, 365))


def audio_bytes_per_user_day() -> int:
    try:
        n = int(os.environ.get("SEDI_MEDIA_AUDIO_BYTES_PER_USER_DAY", DEFAULT_AUDIO_BYTES_PER_USER_DAY))
    except ValueError:
        n = DEFAULT_AUDIO_BYTES_PER_USER_DAY
    return max(0, n)


def _cipher():
    """Fernet with ``SEDI_MEDIA_KEY`` when set, otherwise a key derived (HKDF-SHA256) from the server's signing secret; None when unavailable."""
    try:
        from cryptography.fernet import Fernet

        raw = os.getenv("SEDI_MEDIA_KEY", "")
        if raw:
            return Fernet(raw.encode("utf-8"))
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        from backend.app.core.security import SECRET_KEY

        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"sedi-media-v1").derive(str(SECRET_KEY).encode("utf-8"))
        return Fernet(base64.urlsafe_b64encode(key))
    except Exception:  # noqa: BLE001
        return None


def is_sealed(blob: Optional[bytes]) -> bool:
    return bool(blob) and bytes(blob[: len(MAGIC)]) == MAGIC


def seal(data: bytes) -> bytes:
    """Sealed bytes for storage; the plain bytes when sealing is off or impossible (the caller can check ``is_sealed``)."""
    if not media_tier_enabled():
        return data
    c = _cipher()
    if c is None:
        return data
    try:
        return MAGIC + c.encrypt(data)
    except Exception:  # noqa: BLE001
        return data


def unseal(blob: Optional[bytes]) -> Optional[bytes]:
    """Plain bytes: sealed blobs are decrypted (None if the key is wrong/tampered), legacy plain blobs pass through."""
    if blob is None:
        return None
    blob = bytes(blob)
    if not is_sealed(blob):
        return blob
    c = _cipher()
    if c is None:
        return None
    try:
        return c.decrypt(blob[len(MAGIC):])
    except Exception:  # noqa: BLE001
        return None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def should_keep_audio(db: Session, row: models.UserAttachment) -> bool:
    """After transcription: keep the (already sealed) voice bytes only when retention is on, the bytes are really sealed, and the user's
    daily voice-byte cap still has room; otherwise the caller drops them as before."""
    try:
        if not retain_audio_enabled() or not is_sealed(row.content):
            return False
        since = _utcnow() - timedelta(days=1)
        used = (
            db.query(func.coalesce(func.sum(models.UserAttachment.size_bytes), 0))
            .filter(
                models.UserAttachment.user_id == row.user_id,
                models.UserAttachment.kind == "audio",
                models.UserAttachment.content.isnot(None),
                models.UserAttachment.created_at >= since,
                models.UserAttachment.id != row.id,
            )
            .scalar()
            or 0
        )
        return int(used) + int(row.size_bytes or 0) <= audio_bytes_per_user_day()
    except Exception:  # noqa: BLE001
        return False


def purge_expired_audio(db: Session, now: Optional[datetime] = None, days: Optional[int] = None, limit: int = 500) -> dict[str, Any]:
    """Delete the audio BYTES older than the retention window; the row and its transcript stay (the words stay in memory, R-185 am.1)."""
    cutoff = (now or _utcnow()) - timedelta(days=days if days is not None else audio_retention_days())
    purged = 0
    try:
        # ids only, then one bulk UPDATE: deleting bytes never has to load the (large) recordings into memory
        ids = [
            int(i)
            for (i,) in db.query(models.UserAttachment.id)
            .filter(
                models.UserAttachment.kind == "audio",
                models.UserAttachment.content.isnot(None),
                models.UserAttachment.created_at < cutoff,
            )
            .limit(max(1, limit))
            .all()
        ]
        if ids:
            purged = (
                db.query(models.UserAttachment)
                .filter(models.UserAttachment.id.in_(ids))
                .update({models.UserAttachment.content: None}, synchronize_session=False)
            )
            db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        return {"purged": 0, "error": True}
    return {"purged": purged, "error": False}
