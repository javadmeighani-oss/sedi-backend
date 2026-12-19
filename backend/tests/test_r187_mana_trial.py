"""Only fake renderers. Importing the candidate must not activate it."""
import io
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from backend.app.services.senses import registry
from backend.app.services.senses.registry import SenseUnavailable
from backend.app.services.voice import mana_trial as mt, tts


@pytest.fixture
def unregistered(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_engines", {k: [] for k in registry.KINDS})
    monkeypatch.setattr(mt.ManaTrial, "file_status", lambda self: "verified")
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    tts.clear_cache()
    render = Mock(return_value=b"\x10\x01" * mt.RATE)
    loader = Mock(return_value=render)
    engine = mt.ManaTrial(tmp_path, tmp_path, {23: "بیست و سوم"}.__getitem__, loader)
    yield engine, loader, render
    tts.clear_cache()


@pytest.fixture
def trial(unregistered):
    tts.use_own_engine(unregistered[0])
    return unregistered


def test_disabled_trial_does_not_load_or_replace(unregistered, monkeypatch):
    engine, loader, _ = unregistered
    monkeypatch.delenv("SEDI_VOICE_LOCAL_FA_ENABLED")
    assert not tts.start_local_trial(engine)
    loader.assert_not_called()
    assert not registry.engines("speak")


@pytest.mark.parametrize("failure", ["load", "probe", "silence", "integrity", "disabled"])
def test_failed_warmup_preserves_original_chain(unregistered, monkeypatch, failure):
    engine, loader, render = unregistered
    tts.use_own_engine(tts.local_reader.LocalFaReader())
    original = registry.engines("speak")
    if failure == "load":
        loader.side_effect = RuntimeError("private")
    elif failure == "probe":
        render.side_effect = RuntimeError("private")
    elif failure == "silence":
        render.return_value = bytes(2*mt.RATE)
    elif failure == "integrity":
        monkeypatch.setattr(engine, "file_status", Mock(side_effect=["verified", "hash_mismatch"]))
    else:
        def disable(text):
            monkeypatch.delenv("SEDI_VOICE_LOCAL_FA_ENABLED")
            return render.return_value
        render.side_effect = disable
    assert not tts.start_local_trial(engine)
    assert registry.engines("speak") == original
    assert not tts._cache and not tts._inflight


def test_concurrent_startup_uses_one_probe_and_keeps_old_reader_available(unregistered):
    engine, loader, render = unregistered
    started, release = threading.Event(), threading.Event()
    old = Mock(info=tts.local_reader.LocalFaReader.info, normalize=None, model_label="previous")
    old.speak.return_value = (b"old audio", mt.RATE)
    tts.use_own_engine(old)

    def blocked(text):
        started.set()
        assert release.wait(10)
        return render.return_value

    render.side_effect = blocked
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(tts.start_local_trial, engine) for _ in range(2)]
        try:
            assert started.wait(5)
            assert tts.synthesize("سلام.", "fa").model == "previous"
        finally:
            release.set()
        assert all(job.result(timeout=5) for job in jobs)
    assert [r.info.name for r in registry.engines("speak")] == [engine.info.name, old.info.name]
    assert loader.call_count == render.call_count == 1
    assert len(tts._cache) == 1 and not tts._inflight
    assert tts.synthesize("سلام.", "fa").model == engine.model_label


def test_probe_failure_allows_explicit_retry(unregistered):
    engine, loader, render = unregistered
    render.side_effect = [ValueError("private"), render.return_value]
    assert not tts.start_local_trial(engine)
    assert not registry.engines("speak")
    assert tts.start_local_trial(engine)
    assert loader.call_count == 1 and render.call_count == 2
    assert not tts._cache


def test_not_enabled_by_import():
    assert not any(e.info.name == mt.ManaTrial.info.name for e in registry.engines("speak"))


def test_reject_missing_assets_before_load(tmp_path):
    engine = mt.ManaTrial(tmp_path, tmp_path, str, lambda: pytest.fail("unverified"))
    assert not engine.ready()
    with pytest.raises(SenseUnavailable):
        engine.preload()


def test_recheck_before_lazy_load(trial, monkeypatch):
    engine, loader, _ = trial
    monkeypatch.setattr(engine, "file_status", lambda: "hash_mismatch")
    with pytest.raises(SenseUnavailable):
        engine.speak(["سلام."], "fa")
    assert not engine.ready()
    loader.assert_not_called()


def test_date_only_affects_trial_and_keeps_distinct_cache_keys(trial):
    engine, loader, render = trial
    engine.preload()
    first = tts.synthesize("قرار ما ۲۳ مهر است.", "fa")
    assert first.tokens_out == 0 and not first.cached
    render.assert_called_once_with("قرار ما بیست و سوم مهر است.")
    assert tts.synthesize("قرار ما 23 مهر است.", "fa").cached
    assert not tts.synthesize("قرار ما بیست و سه مهر است.", "fa").cached
    assert loader.call_count == 1


def test_previous_reader_gets_original_normalization_on_failure_and_can_recover(trial):
    engine, _, render = trial
    old = Mock()
    old.info = tts.local_reader.LocalFaReader.info
    old.normalize = None
    old.speak.return_value = (b"old", mt.RATE)
    tts.use_own_engine(old)
    render.side_effect = ValueError("private text")
    assert tts.synthesize("قرار ما ۲۳ مهر است.", "fa").audio == b"old"
    old.speak.assert_called_once_with(["قرار ما بیست و سه مهر است."], "fa")
    render.side_effect = None
    assert tts.synthesize("قرار ما ۲۳ مهر است.", "fa").model == engine.model_label


@pytest.mark.parametrize("text", ["همهٔ بچه‌ها رسیدند.", "همۀ بچه‌ها رسیدند."])
def test_mana_reads_explicit_ezafe_with_both_spellings(trial, text):
    _, _, render = trial
    first = tts.synthesize(text, "fa", scope=(1, 2))
    repeat = tts.synthesize("همه‌ی بچه‌ها رسیدند.", "fa", scope=(1, 2))
    render.assert_called_once_with("همه‌ی بچه‌ها رسیدند.")
    assert repeat.cached and repeat.audio == first.audio


def test_written_ezafe_normalization_is_persian_and_idempotent(trial):
    engine, _, _ = trial
    text = "خانهٔ کوچک، حتماً روشن است."
    normalized = "خانه‌ی کوچک، حتمن روشن است."
    assert engine.normalize(text, "fa") == normalized
    assert engine.normalize(normalized, "fa") == normalized
    assert engine.normalize(text, "ar") == text


def test_join_complete_sentences(trial):
    _, _, render = trial
    result = tts.synthesize("سلام. خوبی؟", "fa")
    with wave.open(io.BytesIO(result.audio)) as f:
        assert f.getframerate() == mt.RATE and f.getnchannels() == 1 and f.getsampwidth() == 2
        assert f.getnframes() == 2*mt.RATE + mt.RATE*mt.GAP_MS//1000
    assert [c.args[0] for c in render.call_args_list] == ["سلام.", "خوبی؟"]


@pytest.mark.parametrize("text", ["سلام ABC", "قرار ما ۳۲ مهر است.", "قرار ۳۱ آبان است."])
def test_unsupported_text_does_not_silently_drop_words(trial, text):
    with pytest.raises(tts.SpeechUnavailable):
        tts.synthesize(text, "fa")
    trial[1].assert_not_called()


@pytest.mark.parametrize("bad", [b"", b"\x00"*44100, b"x"*44101])
def test_bad_audio_is_not_cached(trial, bad):
    render = trial[2]
    render.return_value = bad
    with pytest.raises(tts.SpeechUnavailable):
        tts.synthesize("سلام.", "fa")
    render.return_value = b"\x20\x01"*mt.RATE
    assert not tts.synthesize("سلام.", "fa").cached


def test_no_partial_sentence_or_private_error(trial):
    render = trial[2]
    render.side_effect = [render.return_value, ValueError("private text")]
    with pytest.raises(tts.SpeechUnavailable, match="^TRIAL_FAILED$"):
        tts.synthesize("سلام. خوبی؟", "fa")
    assert not tts._inflight
