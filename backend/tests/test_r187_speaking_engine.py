"""R-187: Sedi's own speaking engine (senses layer, local Persian reader, reading cues). No network, no real model unless the env names it."""
from __future__ import annotations

import io
import os
import threading
import wave
from concurrent.futures import Future, ThreadPoolExecutor

import numpy as np
import pytest

from backend.app.services.senses import registry
from backend.app.services.senses.registry import EngineInfo, SenseUnavailable
from backend.app.services.voice import fa_reading, local_reader, tts


# --- the senses registry ------------------------------------------------------------------------------------------------------
class _E:
    def __init__(self, name, own, langs=("fa",)):
        self.info = EngineInfo("speak", name, "1", frozenset(langs), own)

    def ready(self):
        return True


def test_chain_puts_sedi_own_engine_first_only_when_switched_on_and_only_for_its_language(monkeypatch):
    monkeypatch.setattr(registry, "_engines", {k: [] for k in registry.KINDS})
    registry.register(_E("hosted", False, ("fa", "ar", "en")))
    registry.register(_E("own", True, ("fa",)))
    names = lambda c: [e.info.name for e in c]  # noqa: E731
    assert names(registry.chain("speak", "fa", own_first=lambda l: True)) == ["own", "hosted"]
    assert names(registry.chain("speak", "fa", own_first=lambda l: False)) == ["hosted"]
    assert names(registry.chain("speak", "ar", own_first=lambda l: True)) == ["hosted"]
    registry.register(_E("own", True, ("fa",)))  # same name replaces, never duplicates
    assert len(registry.engines("speak")) == 2
    with pytest.raises(ValueError):
        registry.register(type("X", (), {"info": EngineInfo("smell", "x", "1", frozenset(), True)})())


# --- the reader chain inside tts ---------------------------------------------------------------------------------------------
class _FakeOwn:
    info = local_reader.LocalFaReader.info
    model_label = "sedi-fa-vits@test"

    def __init__(self, *, fail=None, ready=True):
        self.fail, self._ready, self.calls = fail, ready, []

    def ready(self):
        return self._ready

    def speak(self, parts, language):
        self.calls.append((tuple(parts), language))
        if self.fail:
            raise SenseUnavailable(self.fail)
        return b"RIFFown" + "|".join(parts).encode(), 22050


@pytest.fixture
def chain(monkeypatch):
    tts.clear_cache()
    hosted_calls = []

    def fake_chunk(client, text, language, model, voice, fmt):
        hosted_calls.append(text)
        return b"HOSTED:" + text.encode(), 5, 7

    monkeypatch.setattr(tts, "_speak_chunk", fake_chunk)
    monkeypatch.setenv("SEDI_TTS_FORMAT", "mp3")
    original = [e for e in registry.engines("speak") if e.info.on_sedi_server]

    def use(engine):
        tts.use_own_engine(engine)
        return engine

    yield hosted_calls, use
    for e in original:
        registry.register(e)
    tts.clear_cache()


def test_flag_off_keeps_the_hosted_reader_and_sedi_own_engine_is_never_called(chain, monkeypatch):
    hosted, use = chain
    own = use(_FakeOwn())
    monkeypatch.delenv("SEDI_VOICE_LOCAL_FA_ENABLED", raising=False)
    res = tts.synthesize("سلام", "fa", client=object())
    assert own.calls == [] and hosted and res.tokens_out == 7


def test_flag_on_persian_is_read_by_sedi_own_engine_without_tokens(chain, monkeypatch):
    hosted, use = chain
    own = use(_FakeOwn())
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    res = tts.synthesize("سلام، من صدی هستم.", "fa", client=object())
    assert own.calls and not hosted
    assert (res.model, res.voice, res.fmt, res.mime) == ("sedi-fa-vits@test", "mana", "wav", "audio/wav")
    assert (res.tokens_in, res.tokens_out) == (0, 0)
    again = tts.synthesize("سلام، من صدی هستم.", "fa", client=object())
    assert again.cached and len(own.calls) == 1


def test_flag_on_arabic_and_english_stay_with_the_hosted_reader(chain, monkeypatch):
    hosted, use = chain
    own = use(_FakeOwn())
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    tts.synthesize("Hello", "en", client=object())
    tts.synthesize("مرحبا", "ar", client=object())
    assert own.calls == [] and len(hosted) == 2


@pytest.mark.parametrize("own", [_FakeOwn(fail="BUSY"), _FakeOwn(ready=False)])
def test_a_busy_or_missing_own_engine_falls_back_to_the_hosted_reader(chain, monkeypatch, own):
    hosted, use = chain
    use(own)
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    res = tts.synthesize("سلام", "fa", client=object())
    assert hosted and res.tokens_out == 7


def test_switching_the_engine_never_replays_the_other_engines_audio(chain, monkeypatch):
    hosted, use = chain
    use(_FakeOwn())
    monkeypatch.delenv("SEDI_VOICE_LOCAL_FA_ENABLED", raising=False)
    first = tts.synthesize("سلام", "fa", client=object())
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    second = tts.synthesize("سلام", "fa", client=object())
    assert first.audio != second.audio and not second.cached


def test_fallback_reused_only_after_primary_retry_in_same_scope(chain, monkeypatch):
    hosted, use = chain
    own = use(_FakeOwn(fail="BUSY"))
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")

    def speak(scope):
        return tts.synthesize("سلام", "fa", client=object(), scope=scope)

    first = speak((1, 2))
    replay = speak((1, 2))
    assert first.tokens_out == 7 and replay.cached and replay.tokens_out == 0
    assert len(own.calls) == 2 and len(hosted) == 1
    for scope in ((2, 2), (1, 3)):
        assert not speak(scope).cached
    own.fail = None
    recovered = speak((1, 2))
    assert recovered.audio.startswith(b"RIFFown") and not recovered.cached
    assert speak((1, 2)).cached and len(hosted) == 3


def test_fallback_cache_tracks_hosted_style(chain, monkeypatch):
    hosted, use = chain
    use(_FakeOwn(fail="BUSY"))
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    tts.synthesize("سلام", "fa", client=object())
    monkeypatch.setattr(tts.style, "STYLE_VERSION", "updated")
    assert not tts.synthesize("سلام", "fa", client=object()).cached
    assert len(hosted) == 2


def test_recovery_during_hosted_work_and_shared_hosted_billing(chain, monkeypatch):
    hosted, use = chain
    own = use(_FakeOwn(fail="BUSY"))
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    started, joined, release = threading.Event(), threading.Event(), threading.Event()
    chunk = tts._speak_chunk

    class ObservedFuture(Future):
        def result(self, timeout=None):
            joined.set()
            return super().result(timeout)

    def blocked(*args):
        started.set()
        assert release.wait(10)
        return chunk(*args)

    def speak():
        return tts.synthesize("سلام", "fa", scope=(1, 2), client=object())

    monkeypatch.setattr(tts, "Future", ObservedFuture)
    monkeypatch.setattr(tts, "_speak_chunk", blocked)
    with ThreadPoolExecutor(max_workers=3) as pool:
        first = pool.submit(speak)
        try:
            assert started.wait(3)
            own._ready = False
            second = pool.submit(speak)
            assert joined.wait(3)
            own._ready, own.fail = True, None
            recovered = pool.submit(speak).result(timeout=3)
            assert recovered.audio.startswith(b"RIFFown") and not recovered.cached
        finally:
            release.set()
        a, b = first.result(), second.result()
    assert a.audio == b.audio and a.tokens_out == 7 and b.cached and b.tokens_out == 0
    assert len(hosted) == 1 and speak().audio == recovered.audio


@pytest.mark.parametrize("timeout", [False, True])
def test_shared_local_failure_allows_fallback_but_wait_timeout_does_not(chain, monkeypatch, timeout):
    hosted, use = chain
    own = use(_FakeOwn(fail="BUSY"))
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    started, joined, release = threading.Event(), threading.Event(), threading.Event()
    speak = own.speak

    def blocked(*args):
        started.set()
        assert release.wait(10)
        return speak(*args)

    class ObservedFuture(Future):
        def result(self, timeout=None):
            joined.set()
            return super().result(timeout)

    monkeypatch.setattr(own, "speak", blocked)
    monkeypatch.setattr(tts, "Future", ObservedFuture)
    if timeout:
        monkeypatch.setattr(tts, "REQUEST_TIMEOUT_S", 0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(tts.synthesize, "سلام", "fa", client=object())
        try:
            assert started.wait(3)
            second = pool.submit(tts.synthesize, "سلام", "fa", client=object())
            assert joined.wait(3)
            if timeout:
                with pytest.raises(tts.SpeechUnavailable, match="WAIT_TIMEOUT"):
                    second.result(timeout=3)
                assert not hosted
        finally:
            release.set()
        results = [first.result()] if timeout else [first.result(), second.result()]
    assert len(own.calls) == len(hosted) == 1
    assert sum(r.tokens_out for r in results) == 7
    assert all(r.audio.startswith(b"HOSTED:") for r in results)
    assert not tts._inflight


def test_when_every_engine_fails_the_caller_gets_speech_unavailable(chain, monkeypatch):
    hosted, use = chain
    use(_FakeOwn(fail="BUSY"))
    monkeypatch.setattr(tts, "_speak_chunk", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    with pytest.raises(tts.SpeechUnavailable):
        tts.synthesize("سلام", "fa", client=object())


# --- Sedi's own Persian reader ------------------------------------------------------------------------------------------------
_CONFIG = {
    "audio": {"sample_rate": 22050},
    "speaker_id_map": {"fleurs": 0, "mana": 2},
    "phoneme_id_map": {"^": [1], "$": [2], "_": [0], " ": [3], ",": [8], "a": [20], "s": [21], "d": [22], "e": [23], "i": [24], "ˈ": [25]},
}


class _Session:
    def __init__(self):
        self.calls = []

    def run(self, _out, feed):
        self.calls.append(feed)
        n = int(feed["input"].shape[1])
        return [np.sin(np.arange(n * 100, dtype=np.float32) / 7.0).reshape(1, 1, -1) * 0.5]


def _reader(phonemize=lambda t: "sˈadi, sˈadi"):
    return local_reader.LocalFaReader(phonemize=phonemize, session=_Session(), config=_CONFIG)


def test_own_reader_makes_one_valid_wav_with_a_breath_between_chunks_and_is_deterministic():
    r = _reader()
    wav, rate = r.speak(["یک", "دو"], "fa")
    with wave.open(io.BytesIO(wav), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 22050)
        frames = w.readframes(w.getnframes())
    assert rate == 22050
    gap = b"\x00\x00" * (22050 * local_reader.GAP_MS // 1000)
    assert gap in frames
    assert r.speak(["یک", "دو"], "fa")[0] == wav


def test_own_reader_uses_the_approved_speaker_no_noise_and_skips_unknown_symbols():
    r = _reader(phonemize=lambda t: "sˈadi ☃")
    r.speak(["صدی"], "fa")
    feed = r._session.calls[0]
    assert int(feed["sid"][0]) == 2
    assert feed["scales"].tolist() == [0.0, 1.0, 0.0]
    ids = feed["input"][0].tolist()
    assert ids[0] == 1 and ids[-1] == 2 and 25 in ids  # ☃ was skipped, nothing invented
    # the approved name pronunciation: sˈadi -> sedˈi
    assert r.phonemes("صدی") == "sedˈi ☃"


def test_own_reader_refuses_other_languages_and_missing_model_files(tmp_path, monkeypatch):
    with pytest.raises(SenseUnavailable):
        _reader().speak(["hello"], "en")
    monkeypatch.setenv("SEDI_LOCAL_TTS_DIR", str(tmp_path))
    bare = local_reader.LocalFaReader()
    assert bare.ready() is False
    with pytest.raises(SenseUnavailable):
        bare.speak(["سلام"], "fa")


def test_own_reader_rejects_an_altered_model_file(tmp_path, monkeypatch):
    (tmp_path / "model.onnx").write_bytes(b"not the pinned model")
    (tmp_path / "model.onnx.json").write_text("{}")
    monkeypatch.setenv("SEDI_LOCAL_TTS_DIR", str(tmp_path))
    assert local_reader.LocalFaReader().ready() is False


def test_own_reader_gives_way_when_another_reading_holds_it_too_long(monkeypatch):
    r = _reader()
    monkeypatch.setattr(local_reader, "WAIT_S", 0.05)
    r._lock.acquire()
    try:
        with pytest.raises(SenseUnavailable, match="BUSY"):
            r.speak(["سلام"], "fa")
    finally:
        r._lock.release()


def test_an_engine_error_leaves_only_its_class_name(monkeypatch):
    r = _reader()
    r._session.run = lambda *_a: (_ for _ in ()).throw(ValueError("secret text"))
    with pytest.raises(SenseUnavailable) as exc:
        r.speak(["سلام"], "fa")
    assert "secret" not in str(exc.value)


# --- reading cues (ported from the D-921 rig) ---------------------------------------------------------------------------------
def _cue(text, lang="fa"):
    p = fa_reading.plan(text, lang)
    assert p.text == text and fa_reading.plan(p.cue, lang).cue == p.cue  # never changes the words, idempotent
    return p.cue


@pytest.mark.parametrize("head", ["زمان", "زمستان", "تابستان", "شب"])
@pytest.mark.parametrize("adv", ["زود", "آرام", "سریع"])
def test_a_subject_before_an_adverb_gets_a_pause_not_an_ezafe(head, adv):
    assert _cue(f"{head} {adv} می‌گذرد.") == f"{head}، {adv} می‌گذرد."


@pytest.mark.parametrize("text,cue", [
    ("زمان شروع جلسه را بگو.", "زمانِ شروعِ جلسه را بگو."),
    ("زمان حرکت قطار تغییر کرد.", "زمانِ حرکتِ قطار، تغییر کرد."),
    ("برنامه سفر را بگو.", "برنامهٔ سفر را بگو."),
    ("مسیر خانه کوتاه است.", "مسیرِ خانه، کوتاه است."),
    ("امروز باران آرام می‌بارد.", "امروز باران، آرام می‌بارد."),
    ("کلاس زود تمام شد.", "کلاس، زود، تمام شد."),
])
def test_noun_phrases_get_a_true_ezafe_and_close_before_the_predicate(text, cue):
    assert _cue(text) == cue


@pytest.mark.parametrize("text", [
    "زمان شروع شد.", "زمان، زود می‌گذرد.", "زمانِ شروع را بگو.", "باران آرام است.", "زمان شروع ساعت نه است.",
    "زمان شروع ۸:۳۰ است.", "زمان شروع دارو تغییر کرد.", "زمان شروع لغو نشد.", "«زمان شروع»", "زمان شروع https://example.com", "",
])
def test_uncertain_places_are_left_untouched(text):
    assert _cue(text) == text


@pytest.mark.parametrize("lang", ["ar", "en"])
def test_other_languages_are_never_touched(lang):
    assert _cue("زمان زود می‌گذرد.", lang) == "زمان زود می‌گذرد."


@pytest.mark.parametrize("text,out", [
    ("ساعت نه و ربع نوبت داری.", "ساعت نُه و ربع نوبت داری."),
    ("نه دقیقه صبر کن.", "نُه دقیقه صبر کن."),
    ("روزی نه قرص نخور.", "روزی نُه قرص نخور."),
    ("نه، نمی‌خواهم.", "نه، نمی‌خواهم."),
    ("نه این و نه آن.", "نه این و نه آن."),
])
def test_nine_is_never_read_as_no(text, out):
    assert fa_reading.number_nine(text) == out


def test_one_sentence_with_a_number_does_not_switch_off_the_cues_of_the_next():
    assert fa_reading.reading("ساعت ۹ است. زمان شروع جلسه را بگو.") == "ساعت ۹ است. زمانِ شروعِ جلسه را بگو."


def test_lexicon_matches_whole_words_only():
    assert fa_reading.fix_phonemes("sˈadi, xsˈadi lˈaq1v.") == "sedˈi, xsˈadi lˈaq1ɣv."


# --- the real pinned model (runs only where the files are present, e.g. the image or the listening rig) -----------------------
@pytest.mark.skipif(not local_reader.LocalFaReader().ready(), reason="pinned voice model not present here")
def test_real_model_reads_persian_deterministically():
    r = local_reader.LocalFaReader()
    a, rate = r.speak(["سلام، من صدی هستم."], "fa")
    b, _ = r.speak(["سلام، من صدی هستم."], "fa")
    assert a == b and rate == 22050 and len(a) > 20000
