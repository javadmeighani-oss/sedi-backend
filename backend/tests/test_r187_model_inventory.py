"""Offline provenance and integrity checks for Sedi senses."""
import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from backend.app.services.senses import registry
from backend.app.services.senses.models import ModelFile, ModelSpec
from backend.app.services.voice import local_reader, tts


@pytest.fixture
def isolated(monkeypatch):
    monkeypatch.setattr(registry, "_engines", {kind: [] for kind in registry.KINDS})


def pin(name, payload):
    return ModelFile(name, hashlib.sha256(payload).hexdigest())


@pytest.mark.parametrize("name", ["../x", "dir/file", "C:\\x", "/x", ".", ""])
def test_invalid_file_names(name):
    with pytest.raises(ValueError):
        pin(name, b"x")


def test_reject_ambiguous_or_incomplete_pins():
    with pytest.raises(ValueError):
        ModelFile("model", "a" * 63)
    with pytest.raises(ValueError):
        ModelSpec("test", None, "MIT", (pin("model", b"a"),))
    with pytest.raises(ValueError):
        ModelSpec("test", "1", "MIT", (pin("model", b"a"), pin("MODEL", b"b")))
    with pytest.raises(ValueError):
        ModelSpec("test", "1", " ")
    assert ModelSpec("test", None, "unknown").verify(Path(".")) == "unverified"


def test_model_matches_build_pins_and_attribution():
    root = Path(__file__).resolve().parents[2]
    docker = (root / "Dockerfile").read_text(encoding="utf-8")
    notice = (root / "backend/THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    info = local_reader.LocalFaReader.info
    model = info.model
    assert info.languages == {"fa"} and info.on_sedi_server
    assert model.source in notice and model.revision in notice and model.revision in docker
    assert model.license_id == "CC-BY-4.0" and "CC BY 4.0" in notice
    assert {f.name for f in model.files} == {"model.onnx", "model.onnx.json"}
    for f in model.files:
        assert f.sha256 in docker


def test_local_audit_rechecks_both_files_after_warmup(isolated, monkeypatch, tmp_path):
    spec = replace(local_reader.MODEL, files=(pin("weights", b"voice"), pin("config", b"settings")))
    monkeypatch.setenv("SEDI_LOCAL_TTS_DIR", str(tmp_path))
    reader = local_reader.LocalFaReader()
    reader.info = replace(reader.info, model=spec)
    tts.use_own_engine(reader)
    weights, config = tmp_path / "weights", tmp_path / "config"
    weights.write_bytes(b"voice")
    config.write_bytes(b"settings")
    assert reader.ready()

    def check(expected):
        (row,) = registry.model_inventory("speak")
        assert row.integrity == expected and row.ready == (expected == "verified")
        assert str(tmp_path) not in repr(row)

    check("verified")
    config.write_bytes(b"changed!")
    check("hash_mismatch")
    config.write_bytes(b"settings")
    weights.write_bytes(b"noise")
    check("hash_mismatch")
    weights.unlink()
    check("missing_or_invalid")
    weights.write_bytes(b"voice")
    check("verified")


def test_hosted_audit_is_dynamic_and_offline(isolated, monkeypatch):
    registry.register(tts._HostedReader())
    monkeypatch.setattr(tts, "_default_client", lambda: pytest.fail("unexpected provider"))
    for name in ("fake-1", "fake-2"):
        monkeypatch.setenv("SEDI_TTS_MODEL", name)
        (row,) = registry.model_inventory()
        assert row.info.model.source == name and row.info.model.revision is None
        assert not row.info.model.files and row.integrity == "provider_managed"
        assert row.info.languages == {"fa", "ar", "en"}
        assert row.info.version == tts.style.STYLE_VERSION


def test_future_senses_replace_and_isolate_probe_failures(isolated):
    class Stub:
        def __init__(self, kind, version):
            self.info = registry.EngineInfo(kind, "test", version, frozenset({"fa"}), True)

        def ready(self):
            if self.info.kind == "listen":
                raise RuntimeError("private details")
            return True

    for kind in ("listen", "see"):
        registry.register(Stub(kind, "old"))
        registry.register(Stub(kind, "new"))
    failed, ok = registry.model_inventory()
    assert failed.integrity == "probe_error" and not failed.ready
    assert "private details" not in repr(failed)
    assert ok.ready and ok.integrity == "unverified" and ok.info.version == "new"
    assert registry.model_inventory("speak") == ()
    assert registry.model_inventory("see") == (ok,)
    with pytest.raises(ValueError):
        registry.model_inventory("unknown")


def test_declared_files_without_probe_do_not_pass(isolated):
    class Stub:
        info = local_reader.LocalFaReader.info

        def ready(self):
            return True

    registry.register(Stub())
    (row,) = registry.model_inventory()
    assert not row.ready and row.integrity == "unverified"


def test_unreadable_files_never_report_success(tmp_path, monkeypatch):
    spec = ModelSpec("test", "1", "MIT", (pin("weights", b"sample"),))
    (tmp_path / "weights").write_bytes(b"sample")

    def deny(*args, **kwargs):
        raise PermissionError("private path")

    monkeypatch.setattr(Path, "open", deny)
    assert spec.verify(tmp_path) == "unreadable"


def test_chat_reuses_ready_check_and_does_not_run_audit(monkeypatch, tmp_path):
    reader = local_reader.LocalFaReader()
    spec = ModelSpec("test", "1", "MIT", (pin("weights", b"sample"),))
    reader.info = replace(reader.info, model=spec)
    monkeypatch.setenv("SEDI_LOCAL_TTS_DIR", str(tmp_path))
    (tmp_path / "weights").write_bytes(b"sample")
    assert reader.ready()
    monkeypatch.setattr(reader, "file_status", lambda: pytest.fail("repeated hash"))
    assert reader.ready()
