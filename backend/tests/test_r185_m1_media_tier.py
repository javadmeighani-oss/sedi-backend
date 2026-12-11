"""R-185 / M1: media tier — sealed bytes, audio retention behind a flag with a daily cap, 90-day byte purge that keeps the transcript."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app import models
from backend.app.services.i7 import attachments as att
from backend.app.services.i7 import media_tier as mt

M4A = b"\x00\x00\x00\x18ftypM4A " + b"sedi-test-audio" * 20
JPEG = b"\xff\xd8\xff\xe0" + b"sedi-test-image" * 20
NOW = datetime(2026, 12, 11, 12, 0, 0)


@pytest.fixture()
def sdb():
    eng = create_engine("sqlite://")
    models.UserAttachment.__table__.create(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()


def _row(s, uid=1, kind="audio", data=M4A, age_days=0, sha="a", summary="سلام"):
    r = models.UserAttachment(
        user_id=uid, kind=kind, mime="audio/m4a" if kind == "audio" else "image/jpeg", size_bytes=len(data), sha256=sha + str(age_days) + str(uid),
        status="ready", summary=summary, created_at=NOW - timedelta(days=age_days), updated_at=NOW,
    )
    att.AttachmentStore.put(r, data)
    s.add(r)
    s.commit()
    return r


def test_everything_is_off_by_default_and_legacy_behaviour_is_unchanged(monkeypatch):
    for k in ("SEDI_MEDIA_TIER_ENABLED", "SEDI_MEDIA_RETAIN_AUDIO_ENABLED"):
        monkeypatch.delenv(k, raising=False)
    assert not mt.media_tier_enabled() and not mt.retain_audio_enabled()
    assert mt.seal(M4A) == M4A and not mt.is_sealed(mt.seal(M4A))
    assert mt.unseal(M4A) == M4A  # a legacy plain blob always reads


def test_seal_roundtrip_wrong_key_and_tamper(monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_TIER_ENABLED", "true")
    blob = mt.seal(M4A)
    assert mt.is_sealed(blob) and M4A not in blob and mt.unseal(blob) == M4A
    assert mt.unseal(blob[:-3] + b"xxx") is None  # tampered -> not readable, never garbage
    from cryptography.fernet import Fernet

    monkeypatch.setenv("SEDI_MEDIA_KEY", Fernet.generate_key().decode())
    assert mt.unseal(blob) is None  # a different key cannot read it
    assert mt.unseal(None) is None


def test_retention_flag_implies_sealing_and_numbers_are_bounded(monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_RETAIN_AUDIO_ENABLED", "1")
    assert mt.media_tier_enabled() and mt.is_sealed(mt.seal(M4A))
    monkeypatch.setenv("SEDI_MEDIA_AUDIO_RETENTION_DAYS", "9999")
    assert mt.audio_retention_days() == 365
    monkeypatch.setenv("SEDI_MEDIA_AUDIO_RETENTION_DAYS", "junk")
    assert mt.audio_retention_days() == 90
    monkeypatch.setenv("SEDI_MEDIA_AUDIO_RETENTION_DAYS", "0")
    assert mt.audio_retention_days() == 1


def test_store_get_roundtrip_through_the_attachment_store(sdb, monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_TIER_ENABLED", "true")
    r = _row(sdb, kind="image", data=JPEG)
    assert mt.is_sealed(bytes(r.content)) and att.AttachmentStore.get(r) == JPEG


def test_audio_is_dropped_after_transcription_when_retention_is_off(sdb, monkeypatch):
    monkeypatch.delenv("SEDI_MEDIA_RETAIN_AUDIO_ENABLED", raising=False)
    r = _row(sdb)
    assert mt.should_keep_audio(sdb, r) is False


def test_audio_is_kept_only_when_retention_on_sealed_and_under_the_daily_cap(sdb, monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_RETAIN_AUDIO_ENABLED", "true")
    r = _row(sdb, sha="k")
    assert mt.should_keep_audio(sdb, r) is True
    # plain (unsealed) bytes are never retained even with the flag on
    plain = models.UserAttachment(user_id=2, kind="audio", mime="audio/m4a", size_bytes=len(M4A), sha256="p", status="ready", content=M4A,
                                  created_at=NOW, updated_at=NOW)
    sdb.add(plain)
    sdb.commit()
    assert mt.should_keep_audio(sdb, plain) is False
    # the daily cap
    monkeypatch.setenv("SEDI_MEDIA_AUDIO_BYTES_PER_USER_DAY", str(len(M4A) + 10))
    second = _row(sdb, data=M4A + b"1", sha="q")
    second.created_at = datetime.utcnow()
    first = _row(sdb, data=M4A + b"2", sha="r")
    first.created_at = datetime.utcnow()
    sdb.commit()
    assert mt.should_keep_audio(sdb, first) is False  # the other recent clip already uses the room


def test_purge_deletes_old_audio_bytes_but_keeps_the_transcript_and_other_kinds(sdb, monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_TIER_ENABLED", "true")
    old = _row(sdb, age_days=100, sha="o", summary="متن قدیمی می‌ماند")
    fresh = _row(sdb, age_days=10, sha="f")
    img = _row(sdb, kind="image", data=JPEG, age_days=200, sha="i")
    out = mt.purge_expired_audio(sdb, now=NOW)
    assert out == {"purged": 1, "error": False}
    sdb.refresh(old), sdb.refresh(fresh), sdb.refresh(img)
    assert old.content is None and old.summary == "متن قدیمی می‌ماند"  # bytes gone, words stay
    assert fresh.content is not None and img.content is not None  # inside the window / not audio -> untouched
    assert mt.purge_expired_audio(sdb, now=NOW)["purged"] == 0  # idempotent


def test_cryptography_is_a_declared_deployment_dependency():
    """Codex P1: the sealing library must come with the Docker image, otherwise the tier silently stores plain bytes."""
    from pathlib import Path

    reqs = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text(encoding="utf-8").lower().splitlines()
    assert any(line.strip().startswith("cryptography") for line in reqs)


def test_purge_never_loads_the_audio_payload(sdb, monkeypatch):
    """Codex P2: only ids are read, then one bulk update; the ORM objects (with their bytes) are not materialised."""
    monkeypatch.setenv("SEDI_MEDIA_TIER_ENABLED", "true")
    for n in range(3):
        _row(sdb, age_days=100 + n, sha=f"b{n}")
    sdb.expire_all()
    assert mt.purge_expired_audio(sdb, now=NOW, limit=2)["purged"] == 2  # the batch limit is honoured
    assert mt.purge_expired_audio(sdb, now=NOW)["purged"] == 1
    assert sdb.query(models.UserAttachment).filter(models.UserAttachment.content.isnot(None)).count() == 0


def test_purge_window_is_configurable_and_fails_open(sdb, monkeypatch):
    r = _row(sdb, age_days=40, sha="w")
    assert mt.purge_expired_audio(sdb, now=NOW, days=30)["purged"] == 1
    sdb.refresh(r)
    assert r.content is None

    class Boom:
        def query(self, *a, **k):
            raise RuntimeError("db down")

        def rollback(self):
            pass

    assert mt.purge_expired_audio(Boom(), now=NOW) == {"purged": 0, "error": True}  # never raises into the scheduler
