"""Public clips must originate from the catalog, brief playback from a consented turn."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from backend.app import sedi_copy
from backend.app.services.senses import registry
from backend.app.services.voice import local_reader, speech_text, tts


class Local:
    info = local_reader.LocalFaReader.info

    def __init__(self):
        self.calls = []
        self.reject = None

    def ready(self):
        return True

    def speak(self, parts, language):
        self.calls.append(tuple(parts))
        if self.reject in parts:
            raise registry.SenseUnavailable("UNAVAILABLE")
        return (self.info.name + "|".join(parts)).encode(), 22050


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setattr(registry, "_engines", {k: [] for k in registry.KINDS})
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    tts.clear_cache()
    engine = Local()
    tts.use_own_engine(engine)
    (reader,) = registry.engines("speak")
    yield engine, reader
    tts.clear_cache()


def test_only_catalog_is_shared_even_under_concurrency(local):
    engine, reader = local
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: reader.prepare_public(), range(4))) == [4]*4
    for name in tts.PUBLIC_PHRASES:
        text = sedi_copy.t(name, "fa")
        for user in (10, 20):
            result = tts.synthesize(text, "fa", scope=(user, 1))
            assert result.cached and result.tokens_in == result.tokens_out == 0
    assert len(engine.calls) == 4 and not tts._cache and not tts._inflight
    assert reader.public_clip("سلام.", "ar") is None


@pytest.mark.parametrize("text", ["سلام، جواد.", "**سلام.**", "سلام. https://example.invalid/account",
                                  "سلام. ساعت ۹ یادآوری کن.", "سلام. 😊", "سلام.\nشماره ۲"])
def test_private_replies_cannot_seed_public_audio(local, text):
    engine, reader = local
    reader.prepare_public()
    for scope in [(1, 1), (2, 1), (1, 2)]:
        assert not tts.synthesize(text, "fa", scope=scope).cached
        assert tts.synthesize(text, "fa", scope=scope).cached
    assert reader.public_clip(text, "fa") is None
    assert len(engine.calls) == 7 and len(reader._public) == 4


def test_engine_version_and_catalog_placeholders(local, monkeypatch):
    _, reader = local
    monkeypatch.setitem(sedi_copy.CATALOG["voice.public.understood"], "fa", "سلام {name}")
    assert reader.prepare_public() == 3
    assert reader.public_clip("سلام {name}", "fa") is None
    assert reader.public_clip("سلام.", "fa")
    reader.info = replace(reader.info, version="new")
    assert reader.public_clip("سلام.", "fa") is None


def test_backup_only_after_failed_public_preparation_and_recovers(local):
    old, backup = local
    backup.prepare_public()
    active = Local()
    active.info = replace(old.info, name="candidate")
    active.reject = "سلام."
    reader = tts._OwnReader(active)
    registry.register(reader, first=True)
    assert reader.prepare_public() == 3
    assert tts.synthesize("سلام.", "fa").audio == backup.public_clip("سلام.", "fa").audio
    assert len(active.calls) == 4 and len(old.calls) == 4
    active.reject = None
    assert reader.prepare_public() == 4
    assert tts.synthesize("سلام.", "fa").audio.startswith(b"candidate")
    assert len(active.calls) == 5


def test_trial_prepares_only_missing_public_phrases_on_backup(local):
    old, backup = local
    active = Local()
    active.info = replace(old.info, name="candidate")
    active.reject = "سلام."
    active.warm_up = Mock()
    active.file_status = lambda: "verified"
    assert tts.start_local_trial(active, prepare_phrases=True)
    assert len(active.calls) == 4 and old.calls == [("سلام.",)]
    for user in range(10):
        assert tts.synthesize("سلام.", "fa", scope=(user,1)).cached
    assert len(active.calls) == 4 and len(old.calls) == 1
    assert not tts._cache


def references(title, label):
    return "\n\n**"+title+"**\n" + "\n".join(
        f"- [{label} {n}](https://example.invalid/{n})" for n in range(1, 7))


@pytest.mark.parametrize("lang,body,heading,label", [
    ("fa", "ساعت ۹ را فراموش نکن. برنامه را دیدی؟", "منابع", "منبع"),
    ("ar", "موعدك اليوم. هل قرأت الرسالة؟", "المصادر", "المصدر"),
    ("en", "The meeting is at 9. Did you see the note?", "Sources", "Source"),
])
def test_brief_keeps_every_sentence_and_uses_localized_notice(lang, body, heading, label):
    full = body + references(heading, label)
    brief = speech_text.brief_reading(full, lang)
    assert brief == body + "\n" + sedi_copy.t("voice.brief.sources",lang)
    assert speech_text.brief_reading(brief, lang) == brief
    assert len(speech_text.prepare(brief,lang)) < len(speech_text.prepare(full,lang))


@pytest.mark.parametrize("last", ["- دستور دوم را هم انجام بده.", "زمان شروع ساعت ۸ است.",
                                 "- [دوز ۵ میلی گرم](https://example.invalid/dose)",
                                 "[هشدار](https://example.invalid/warning)", "تماس بگیر."])
def test_unrecognized_or_actionable_items_are_never_removed(last):
    full = "متن اصلی." + references("منابع","منبع") + "\n" + last
    assert speech_text.brief_reading(full, "fa") == full


def test_no_shortening_without_explicit_section_or_when_longer():
    for text in ["سلام.\n[WHO](https://example.invalid/x)", "متن.\nمنابع\n[WHO](https://x.org)\n[NHS](https://y.org)",
                 "متن." + references("برنامه", "منبع"), references("منابع","منبع")]:
        assert speech_text.brief_reading(text,"fa") == text


def test_localized_digits_and_existing_speech_cap():
    appendix = references("منابع", "منبع").translate(str.maketrans("123456","۱۲۳۴۵۶"))
    assert speech_text.brief_reading("سلام." + appendix, "fa") == "سلام.\n" + sedi_copy.t("voice.brief.sources","fa")
    text = "سلام. " * 300 + appendix
    assert speech_text.brief_reading(text, "fa") == text


def test_brief_api_still_checks_consent_and_never_accepts_arbitrary_text(monkeypatch):
    from backend.app.routers import voice
    full = "این پیام را کامل بخوان." + references("منابع","منبع")
    turn = SimpleNamespace(sedi_response=full, language="fa", id=11)
    user = SimpleNamespace(id=9)
    db = Mock()
    eligible = Mock()
    eligible.filter.return_value.first.return_value = turn
    monkeypatch.setattr(voice, "eligible_raw_filter", lambda query: eligible)
    monkeypatch.setattr(voice, "speak_enabled", lambda: True)
    monkeypatch.setattr(voice, "has_permission", lambda *args: False)
    monkeypatch.setattr(voice.plans, "require", Mock())
    monkeypatch.setattr(voice.plans, "record", Mock())
    output = tts.SpeechResult(b"audio","audio/wav","mock","mana","wav",1,False)
    generate = Mock(return_value=output)
    monkeypatch.setattr(tts, "synthesize", generate)
    for invalid in ({"text":"other"}, {"brief":"yes"}):
        with pytest.raises(ValidationError):
            voice.SpeakBody(turn_id=11, **invalid)
    brief = voice.SpeakBody(turn_id=11,brief=True)
    with pytest.raises(voice.HTTPException) as denied:
        voice.speak(brief,user,db)
    assert denied.value.status_code == 403
    generate.assert_not_called()
    monkeypatch.setattr(voice, "has_permission", lambda *args: True)
    for body,expected in [(brief, speech_text.brief_reading(full,"fa")), (voice.SpeakBody(turn_id=11),full)]:
        response = voice.speak(body,user,db)
        generate.assert_called_with(expected,"fa",scope=(9,11))
        assert response.headers["X-Sedi-Speech-Brief"] == str(int(body.brief))
        assert response.headers["Cache-Control"] == "no-store"
        assert turn.sedi_response == full
    assert voice.plans.record.call_count == voice.plans.require.call_count == 2
