"""Verify build-time asset boundaries and local-only pilot routing."""
import hashlib
import zipfile
from unittest.mock import Mock

import pytest

from backend.app.services.senses import registry
from backend.app.services.senses.models import ModelFile, ModelSpec
from backend.app.services.voice import mana_pilot, mana_trial, tts
from backend.scripts import package_mana_assets as assets
from backend.scripts import smoke_mana_pilot as smoke


@pytest.mark.parametrize("model,cut,tokens", [
    ("previous-reader", False, 0),
    (smoke.EXPECTED_READER, True, 0),
    (smoke.EXPECTED_READER, False, 1),
])
def test_candidate_rejects_fallback_truncation_or_provider_usage(monkeypatch, model, cut, tokens):
    monkeypatch.setattr(smoke, "prepare_mana_pilot", lambda: "ready")
    result = tts.SpeechResult(b"audio", "audio/wav", model, "mana", "wav", 1, cut,
                              tokens_in=tokens, cached=True)
    monkeypatch.setattr(tts, "synthesize", Mock(return_value=result))
    with pytest.raises(RuntimeError, match="case 1"):
        smoke.main()


def test_candidate_requires_exact_revision_and_listening_cases(monkeypatch):
    assert {"سلام.", "خدا را شکر، همه سالم رسیدند.", "همه سالم برگشتند.",
            "با همه دوستان صحبت کردم."}.issubset(smoke.CASES)
    monkeypatch.setattr(mana_trial.ManaTrial, "model_label", "wrong-revision")
    with pytest.raises(RuntimeError, match="revision"):
        smoke.main()


def small_spec(name: str) -> ModelSpec:
    content = name.encode()
    return ModelSpec("https://example.invalid", "test", "MIT", (
        ModelFile(name, hashlib.sha256(content).hexdigest()),
    ))


def test_extracts_only_verified_inference_entries(tmp_path, monkeypatch):
    ge = small_spec("model.safetensors")
    monkeypatch.setattr(assets, "GE", ge)
    archive = tmp_path / "weights.zip"
    output = tmp_path / "ge"
    output.mkdir()
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("model.safetensors", "model.safetensors")
        file.writestr("trainer_state.json", "ignored")
        file.writestr("../unexpected.txt", "ignored")
    assets.extract_ge_inference(archive, output)
    assert {path.name for path in output.iterdir()} == {"model.safetensors"}
    assert ge.verify(output) == "verified"
    assert not (tmp_path / "unexpected.txt").exists()


@pytest.mark.parametrize("duplicate", [False, True])
def test_rejects_bad_archive_inference_entry(tmp_path, monkeypatch, duplicate):
    monkeypatch.setattr(assets, "GE", small_spec("model.safetensors"))
    archive = tmp_path / "weights.zip"
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("model.safetensors", "invalid digest")
        if duplicate:
            with pytest.warns(UserWarning, match="Duplicate name"):
                file.writestr("model.safetensors", "model.safetensors")
    with pytest.raises(ValueError):
        assets.extract_ge_inference(archive, tmp_path)


def test_failure_never_publishes_partial_assets(tmp_path, monkeypatch):
    source = tmp_path / "source"
    for folder, name in (("mana", "voice.onnx"), ("ge", "model.safetensors")):
        monkeypatch.setattr(assets, "MANA" if folder == "mana" else "GE", small_spec(name))
        (source / folder).mkdir(parents=True)
        (source / folder / name).write_text(name if folder == "mana" else "bad digest")
    destination = tmp_path / "image-assets"
    with pytest.raises(ValueError, match="unverified source assets"):
        assets.package(destination, source=source)
    assert not destination.exists()
    (source / "ge" / "model.safetensors").write_text("model.safetensors")
    assets.package(destination, source=source)
    assert assets.GE.verify(destination / "ge") == "verified"
    assert assets.MANA.verify(destination / "mana") == "verified"
    with pytest.raises(FileExistsError):
        assets.package(destination, source=source)


def test_startup_is_opt_in_and_reports_initialization_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("SEDI_MANA_PILOT_ASSETS", str(tmp_path))
    monkeypatch.delenv("SEDI_VOICE_LOCAL_FA_ENABLED", raising=False)
    factory = Mock(return_value=object())
    starter = Mock(side_effect=[False, True])
    monkeypatch.setattr(mana_trial.ManaTrial, "from_local", factory)
    monkeypatch.setattr(tts, "start_local_trial", starter)
    assert mana_pilot.prepare_mana_pilot() == "disabled"
    factory.assert_not_called()
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    assert mana_pilot.prepare_mana_pilot() == "unavailable"
    assert mana_pilot.prepare_mana_pilot() == "ready"
    factory.assert_called_with(tmp_path / "mana", tmp_path / "ge")
    starter.assert_called_with(factory.return_value, prepare_phrases=True)


def test_pilot_fails_closed_for_hosted_persian_and_keeps_other_languages(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "_engines", {key: [] for key in registry.KINDS})
    monkeypatch.setenv("SEDI_MANA_PILOT_ASSETS", str(tmp_path))
    monkeypatch.setenv("SEDI_VOICE_LOCAL_FA_ENABLED", "1")
    tts.clear_cache()
    hosted = Mock()
    hosted.info = registry.EngineInfo("speak", "test-hosted", "1", frozenset({"fa", "en"}), False)
    hosted.normalize = None
    hosted.cache_id.return_value = hosted.info.name
    hosted.read.return_value = tts.SpeechResult(b"audio", "audio/wav", "test", "test", "wav", 1, False)
    registry.register(hosted)
    try:
        with pytest.raises(tts.SpeechUnavailable, match="NO_ENGINE"):
            tts.synthesize("سلام.", "fa", scope=(1, 1))
        hosted.ready.assert_not_called()
        hosted.read.assert_not_called()
        assert tts.synthesize("Hello.", "en", scope=(1, 2)).audio == b"audio"
        monkeypatch.delenv("SEDI_MANA_PILOT_ASSETS")
        assert tts.synthesize("سلام.", "fa", scope=(1, 1)).audio == b"audio"
    finally:
        tts.clear_cache()
