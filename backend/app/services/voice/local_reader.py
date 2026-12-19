# backend.app.services.voice.local_reader
"""R-187: Sedi's OWN speaking engine, running on Sedi's server (no tokens, no outside service, the same words always sound the same).

It only READS the finished Persian text the brain produced (it cannot answer or add anything): text -> ``fa_reading`` (reading cues) ->
eSpeak NG phonemes (+ approved lexicon fixes) -> the pinned Persian VITS model (ONNX, CPU) -> one 16-bit mono WAV.

Model: «Persian VITS TTS» by Ali Fathi, https://huggingface.co/alifthi/persian-TTS revision 6187d763, CC BY 4.0 (attribution kept in
backend/THIRD_PARTY_NOTICES.md); speaker «mana» = the voice Javad approved in the D-911..D-921 listening rounds. The files are fetched at
image build time and their SHA-256 is checked here again; a missing or altered file makes the engine «not ready» (the chain falls back).
"""
from __future__ import annotations

import ctypes
import io
import json
import os
import re
import threading
import wave
from pathlib import Path
from typing import Any, Callable, Optional

from backend.app.services.senses.models import ModelFile, ModelSpec
from backend.app.services.senses.registry import EngineInfo, SenseUnavailable
from backend.app.services.voice import fa_reading

MODEL_REVISION = "6187d7638c4f22ec8b1ab79a07f7f369ffd94661"
MODEL_SHA256 = "1485d0360f92045b8a682cdfefa9d072cec604399f9e4585edaa2dcf5b77130b"
CONFIG_SHA256 = "7fd9193e5e1cc80d998535cee64b053e930f5cd28237bbcf9de9c9a7638b07c4"
MODEL = ModelSpec(
    source="https://huggingface.co/alifthi/persian-TTS",
    revision=MODEL_REVISION,
    license_id="CC-BY-4.0",  # backend/THIRD_PARTY_NOTICES.md
    files=(ModelFile("model.onnx", MODEL_SHA256), ModelFile("model.onnx.json", CONFIG_SHA256)),
)
SPEAKER = "mana"
DEFAULT_DIR = "/opt/sedi/voice"
GAP_MS = 180  # a calm breath between two prepared chunks
WAIT_S = 30  # one reading at a time on the small server; a longer queue falls back
PEAK = 30000


def _dir() -> Path:
    return Path(os.environ.get("SEDI_LOCAL_TTS_DIR") or DEFAULT_DIR)


class _Espeak:
    """eSpeak NG through ctypes (the same library build the listening rounds used: pip espeakng-loader 0.2.4)."""

    def __init__(self) -> None:
        lib = os.environ.get("SEDI_ESPEAK_LIB")
        data = os.environ.get("SEDI_ESPEAK_DATA")
        if not lib or not data:
            import espeakng_loader  # noqa: PLC0415 - optional at import time

            lib = lib or espeakng_loader.get_library_path()
            data = data or espeakng_loader.get_data_path()
        root = Path(data)
        if root.name == "espeak-ng-data":  # espeak_Initialize wants the folder that CONTAINS espeak-ng-data
            root = root.parent
        self._e = ctypes.CDLL(str(lib))
        if self._e.espeak_Initialize(2, 0, str(root).encode(), 0x8000) <= 0:
            raise RuntimeError("espeak init")
        if self._e.espeak_SetVoiceByName(b"fa") != 0:
            raise RuntimeError("espeak voice")
        self._e.espeak_TextToPhonemes.restype = ctypes.c_char_p
        self._e.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]

    def __call__(self, text: str) -> str:
        out = []
        for part in re.split(r"([،,.؟?!؛;:])", text):
            if not part.strip():
                continue
            if part in "،,.؟?!؛;:":
                out.append({"،": ",", "؟": "?", "؛": ",", ";": ",", ":": ","}.get(part, part) + " ")
                continue
            p = ctypes.c_char_p(part.strip().encode("utf-8"))
            clauses = []
            while p.value:  # eSpeak returns one clause per call; they are joined with a space (never glued together)
                clauses.append(self._e.espeak_TextToPhonemes(ctypes.byref(p), 1, 2).decode("utf-8").strip())
            out.append(" ".join(c for c in clauses if c))
        return "".join(out).strip()


_phoneme_lock = threading.Lock()
_phoneme_engine = None


def shared_phonemes(text: str) -> str:
    """eSpeak maintains process-global voice state, even across separate ctypes handles."""
    global _phoneme_engine
    with _phoneme_lock:
        if _phoneme_engine is None:
            _phoneme_engine = _Espeak()
        return _phoneme_engine(text)


class LocalFaReader:
    info = EngineInfo(
        kind="speak", name="sedi_fa_local", version=f"vits-{MODEL_REVISION[:8]}-{SPEAKER}-r1", languages=frozenset({"fa"}),
        on_sedi_server=True, model=MODEL,
    )
    model_label = f"sedi-fa-vits@{MODEL_REVISION[:8]}"

    def __init__(self, *, phonemize: Optional[Callable[[str], str]] = None, session: Any = None, config: Optional[dict] = None) -> None:
        self._phonemize = phonemize
        self._session = session
        self._config = config
        self._ready: Optional[bool] = None
        self._lock = threading.Lock()

    # -- readiness ---------------------------------------------------------------------------------------------------------
    def file_status(self) -> str:
        spec = self.info.model
        return spec.verify(_dir()) if spec is not None else "unverified"

    def ready(self) -> bool:
        if self._session is not None and self._phonemize is not None and self._config is not None:
            return True
        if self._ready is None:
            try:
                self._ready = self.file_status() == "verified"
            except Exception:  # noqa: BLE001 - missing files = not ready
                self._ready = False
        return self._ready

    def _load(self) -> None:
        if self._config is None:
            self._config = json.loads((_dir() / "model.onnx.json").read_text(encoding="utf-8"))
        if self._phonemize is None:
            self._phonemize = shared_phonemes
        if self._session is None:
            import onnxruntime as ort  # noqa: PLC0415

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = int(os.environ.get("SEDI_LOCAL_TTS_THREADS") or 2)
            opts.inter_op_num_threads = 1
            self._session = ort.InferenceSession(str(_dir() / "model.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])

    # -- reading -----------------------------------------------------------------------------------------------------------
    def phonemes(self, text: str) -> str:
        return fa_reading.fix_phonemes(self._phonemize(fa_reading.reading(text)))

    def _ids(self, phonemes: str):
        import numpy as np  # noqa: PLC0415

        table = self._config["phoneme_id_map"]
        ids = list(table["^"])
        for ch in phonemes:
            if ch in table:  # a symbol the model does not know is skipped, never invented
                ids.extend(table[ch])
                ids.extend(table["_"])
        ids.extend(table["$"])
        return np.array([ids], dtype=np.int64)

    def _pcm(self, phonemes: str) -> bytes:
        import numpy as np  # noqa: PLC0415

        ids = self._ids(phonemes)
        y = self._session.run(None, {
            "input": ids,
            "input_lengths": np.array([ids.shape[1]], np.int64),
            "scales": np.array([0.0, 1.0, 0.0], np.float32),  # no noise: the same text always gives the same sound
            "sid": np.array([self._config["speaker_id_map"][SPEAKER]], np.int64),
        })[0].reshape(-1)
        peak = float(np.max(np.abs(y))) if y.size else 0.0
        if not np.isfinite(y).all() or peak < 0.005:
            raise SenseUnavailable("EMPTY_AUDIO")
        return np.rint(y * (PEAK / peak)).astype("<i2").tobytes()

    def speak(self, parts: list, language: str) -> tuple:
        """Returns (wav bytes, sample rate). One reading at a time; a long queue is refused so the chain falls back."""
        if language != "fa" or not self.ready():
            raise SenseUnavailable("NOT_READY")
        if not self._lock.acquire(timeout=WAIT_S):
            raise SenseUnavailable("BUSY")
        try:
            self._load()
            rate = int(self._config["audio"]["sample_rate"])
            gap = b"\x00\x00" * (rate * GAP_MS // 1000)
            pcm = []
            for i, part in enumerate(parts):
                if i:
                    pcm.append(gap)
                pcm.append(self._pcm(self.phonemes(part)))
        except SenseUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - only the class name leaves (no text)
            raise SenseUnavailable(type(exc).__name__) from None
        finally:
            self._lock.release()
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(b"".join(pcm))
        return out.getvalue(), rate
