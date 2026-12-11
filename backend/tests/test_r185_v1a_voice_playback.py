"""R-185 V1a: play a kept voice, the words always stay, a chat turn points at its voice, «سدی» -> «صدی» where she is addressed."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app import models
from backend.app.services.i7 import attachments as att
from backend.app.services.i7 import media_tier as mt
from backend.app.services.i7 import voice_text as vt
from backend.app.services.i7.governed_raw import voice_of_turn

M4A = b"\x00\x00\x00\x18ftypM4A " + b"sedi-test-audio" * 20


@pytest.fixture()
def sdb(monkeypatch):
    eng = create_engine("sqlite://")
    models.UserAttachment.__table__.create(eng)
    models.Memory.__table__.create(eng)
    s = sessionmaker(bind=eng)()
    monkeypatch.setattr(att, "_has", lambda db, uid, perm: True)  # consent is covered by its own tests; here the logic under test is isolated
    yield s
    s.close()


def _clip(s, uid=1, kept=True, text="سلام صدی", sha="c", age_minutes=0):
    r = models.UserAttachment(user_id=uid, kind="audio", mime="audio/mp4", size_bytes=len(M4A), sha256=sha, status="ready", summary=text,
                              created_at=datetime.utcnow() - timedelta(minutes=age_minutes), updated_at=datetime.utcnow())
    if kept:
        att.AttachmentStore.put(r, M4A)
    s.add(r)
    s.commit()
    return r


def _turn(s, uid=1, text="سلام صدی", minutes_ago=0):
    m = models.Memory(user_id=uid, user_message=text, sedi_response="سلام", language="fa", created_at=datetime.utcnow() - timedelta(minutes=minutes_ago))
    s.add(m)
    s.commit()
    return m


# ------------------------------------------------------------------------------ playback
def test_owner_plays_a_kept_voice_sealed_or_legacy_plain(sdb, monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_TIER_ENABLED", "true")
    sealed = _clip(sdb, sha="s")
    assert mt.is_sealed(bytes(sealed.content))
    assert att.get_audio(sdb, 1, sealed.id) == (M4A, "audio/mp4")
    monkeypatch.delenv("SEDI_MEDIA_TIER_ENABLED")
    plain = _clip(sdb, sha="p")
    assert att.get_audio(sdb, 1, plain.id) == (M4A, "audio/mp4")  # legacy plain bytes read too


def test_someone_else_or_a_missing_clip_is_a_404_never_a_hint(sdb):
    r = _clip(sdb)
    for who, aid in ((2, r.id), (1, 9999)):
        with pytest.raises(att.AttachmentError) as e:
            att.get_audio(sdb, who, aid)
        assert e.value.http == 404 and e.value.code == "NOT_FOUND"


def test_without_memory_read_consent_nobody_listens(sdb, monkeypatch):
    r = _clip(sdb)
    monkeypatch.setattr(att, "_has", lambda db, uid, perm: False)
    with pytest.raises(att.AttachmentError) as e:
        att.get_audio(sdb, 1, r.id)
    assert e.value.http == 404


def test_purged_or_never_kept_audio_is_410_but_the_words_stay(sdb, monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_TIER_ENABLED", "true")
    old = _clip(sdb, sha="o", text="متن می‌ماند", age_minutes=60 * 24 * 100)
    assert mt.purge_expired_audio(sdb)["purged"] == 1
    sdb.refresh(old)
    with pytest.raises(att.AttachmentError) as e:
        att.get_audio(sdb, 1, old.id)
    assert e.value.http == 410 and e.value.code == "AUDIO_NOT_KEPT"
    meta = att._meta(old)
    assert meta["transcript"] == "متن می‌ماند" and meta["audio_available"] is False and meta["audio_expires_at"] is None
    never = _clip(sdb, kept=False, sha="n")
    with pytest.raises(att.AttachmentError) as e2:
        att.get_audio(sdb, 1, never.id)
    assert e2.value.http == 410


def test_wrong_key_is_a_410_not_garbage(sdb, monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_TIER_ENABLED", "true")
    r = _clip(sdb)
    from cryptography.fernet import Fernet

    monkeypatch.setenv("SEDI_MEDIA_KEY", Fernet.generate_key().decode())
    with pytest.raises(att.AttachmentError) as e:
        att.get_audio(sdb, 1, r.id)
    assert e.value.http == 410


def test_audio_meta_tells_when_the_sound_will_be_removed(sdb, monkeypatch):
    monkeypatch.setenv("SEDI_MEDIA_AUDIO_RETENTION_DAYS", "90")
    r = _clip(sdb)
    meta = att._meta(r)
    assert meta["audio_available"] is True
    assert meta["audio_expires_at"] == (r.created_at + timedelta(days=90)).isoformat()
    doc = models.UserAttachment(user_id=1, kind="image", mime="image/jpeg", size_bytes=3, sha256="i", status="ready", content=b"abc",
                                created_at=datetime.utcnow(), updated_at=datetime.utcnow())
    sdb.add(doc)
    sdb.commit()
    assert "audio_available" not in att._meta(doc)  # only voice rows carry the audio fields


# ------------------------------------------------------------------------------ the chat turn points at its voice
def test_link_turn_marks_the_matching_turn_and_history_can_read_it(sdb):
    r = _clip(sdb, text="امروز سردرد دارم")
    _turn(sdb, text="یک چیز دیگر", minutes_ago=1)
    t = _turn(sdb, text="امروز   سردرد دارم")  # whitespace differences do not matter
    out = att.link_turn(sdb, 1, r.id)
    assert out == {"linked": True, "turn_id": t.id}
    sdb.refresh(t)
    assert voice_of_turn(t) == {"attachment_id": r.id}
    assert json.loads(t.provenance_json)["voice"] == {"attachment_id": r.id}


def test_link_turn_needs_memory_write_consent_and_writes_nothing_without_it(sdb, monkeypatch):
    """Codex P2: after the user withdraws memory consent no new pointer is written into durable memory."""
    r = _clip(sdb, text="سلام")
    t = _turn(sdb, text="سلام")
    monkeypatch.setattr(att, "_has", lambda db, uid, perm: False)
    with pytest.raises(att.AttachmentError) as e:
        att.link_turn(sdb, 1, r.id)
    assert e.value.http == 403 and e.value.code == "MEMORY_WRITE_NOT_GRANTED"
    sdb.refresh(t)
    assert t.provenance_json is None and voice_of_turn(t) is None


def test_link_turn_keeps_existing_provenance_and_accepts_an_edited_message(sdb):
    r = _clip(sdb, text="متن اولیه")
    t = _turn(sdb, text="متن ویرایش‌شده")
    t.provenance_json = json.dumps({"links": [{"url": "https://x.example", "label": "x"}]})
    sdb.commit()
    assert att.link_turn(sdb, 1, r.id, message="متن ویرایش‌شده")["linked"] is True
    sdb.refresh(t)
    prov = json.loads(t.provenance_json)
    assert prov["links"] and prov["voice"] == {"attachment_id": r.id}


def test_link_turn_does_not_match_old_other_user_or_different_text_and_never_raises(sdb):
    r = _clip(sdb, text="سلام")
    _turn(sdb, text="سلام", minutes_ago=45)  # too old
    _turn(sdb, uid=2, text="سلام")  # someone else's turn
    _turn(sdb, text="چیز دیگری")
    assert att.link_turn(sdb, 1, r.id) == {"linked": False}
    with pytest.raises(att.AttachmentError) as e:
        att.link_turn(sdb, 2, r.id)  # not their clip
    assert e.value.http == 404
    typed = models.Memory(user_id=1, user_message="تایپ‌شده", sedi_response="x", language="fa", created_at=datetime.utcnow())
    assert voice_of_turn(typed) is None


# ------------------------------------------------------------------------------ the name «صدی» in a transcript (R-007)
@pytest.mark.parametrize("text,expected", [
    ("سلام سدی، امروز حالم خوب است", "سلام صدی، امروز حالم خوب است"),
    ("سدی جان یک سؤال دارم", "صدی جان یک سؤال دارم"),
    ("سدی، یادآوری دارویم را بگذار", "صدی، یادآوری دارویم را بگذار"),
    ("ببین سدی من خسته‌ام", "ببین صدی من خسته‌ام"),
    ("خب سدی عزیز کمک کن", "خب صدی عزیز کمک کن"),
    ("ممنون. سدی، فردا ساعت هشت", "ممنون. صدی، فردا ساعت هشت"),
])
def test_persian_name_is_fixed_only_where_she_is_addressed(text, expected):
    assert vt.fix_brand(text, "fa") == expected


@pytest.mark.parametrize("text", [
    "این سدی بسیار بزرگ است",  # a real word (a dam-like barrier) in the middle of a sentence
    "کنار سدی ایستادیم",
    "مسدی را دیدم",  # a longer word that merely contains the letters
    "سدیم خون من پایین است",  # «سدیم» (sodium) must never change
    "صدی درست است",  # already right
    "",
])
def test_persian_real_words_and_correct_text_stay_untouched(text):
    assert vt.fix_brand(text, "fa") == text


@pytest.mark.parametrize("text,expected", [
    ("مرحبا سدي، كيف حالك", "مرحبا صدي، كيف حالك"),
    ("يا سدي أحتاج مساعدة", "يا صدي أحتاج مساعدة"),
    ("سدي عزيزتي ساعديني", "صدي عزيزتي ساعديني"),
    ("شكرا. سدي، غدا الساعة الثامنة", "شكرا. صدي، غدا الساعة الثامنة"),
])
def test_arabic_name_is_fixed_where_she_is_addressed(text, expected):
    assert vt.fix_brand(text, "ar") == expected


def test_arabic_real_words_and_other_languages_stay_untouched():
    assert vt.fix_brand("هذا سدي كبير", "ar") == "هذا سدي كبير"
    assert vt.fix_brand("Hello Sedi, سلام سدی", "en") == "Hello Sedi, سلام سدی"  # English is never edited
    assert vt.stt_hint("fa") and vt.stt_hint("ar") and vt.stt_hint("en") and vt.stt_hint("de") == ""


def test_processing_applies_the_name_fix_and_keeps_the_words(sdb, monkeypatch):
    """The words of a voice are recorded with the fixed name, stay after the bytes are gone, and the (injected) transcriber is untouched by retention."""
    monkeypatch.delenv("SEDI_MEDIA_RETAIN_AUDIO_ENABLED", raising=False)
    monkeypatch.setattr(att, "_owned", lambda db, uid, aid: sdb.query(models.UserAttachment).get(aid))
    r = _clip(sdb, kept=True, text=None)
    r.status = "stored"
    sdb.commit()
    out = att.process_attachment(sdb, 1, r.id, language="fa", transcriber=lambda b, n, m: "سلام سدی، امروز خوب هستم")
    assert out["transcript"] == "سلام صدی، امروز خوب هستم" and out["audio_available"] is False  # retention off -> dropped as before, words stay
    sdb.refresh(r)
    assert r.summary == "سلام صدی، امروز خوب هستم" and r.content is None
