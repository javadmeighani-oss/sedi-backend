"""Opt-in local Mana/GE evaluation adapter. No registration, downloads or hosted calls on import."""
from __future__ import annotations

import io
import re
import threading
import wave
from pathlib import Path
from typing import Callable

from backend.app.services.senses.models import ModelFile, ModelSpec
from backend.app.services.senses.registry import EngineInfo, SenseUnavailable
from backend.app.services.voice.local_reader import GAP_MS, WAIT_S

MANA = ModelSpec(
    "https://huggingface.co/MahtaFetrat/Mana-Persian-Piper",
    "ad9dd8518bedf517bd7cbc9f63b8e5c844bf5bc0", "MIT",
    (
        ModelFile("fa_IR-mana-medium.onnx", "e390c0e74ba71fd97c49ba662ee0c6e1724b462ba2d4561698af4f564840f126"),
        ModelFile("fa_IR-mana-medium.onnx.json", "d102276a05436613a05e1fbad8f125abcf8f56759aaf4fd36adf216653949997"),
    ),
)
GE = ModelSpec(
    "https://huggingface.co/MahtaFetrat/Homo-GE2PE-Persian",
    "9587f1e7966e41eaa0c514453cff7fb89db3473e", "MIT",
    (
        ModelFile("added_tokens.json", "0004781309423057d33b9edf50d2669253d4347873ea33d4e7755cb866f23883"),
        ModelFile("config.json", "6a9b98d91a24cd063d93852dcd67d2db0d3cc4ba3c7f9b3e2a22cb64b555d6b9"),
        ModelFile("generation_config.json", "2241e6c6299566078d54e7fe2b82b5dfbe296c8d1219b390010c4f3e5a4e3fbf"),
        ModelFile("model.safetensors", "e84200ee35a0e5b253da0a2ed993c2d2e0e65a5095f8f709f6aa8018cae85542"),
        ModelFile("special_tokens_map.json", "3c2572df5f4ec60a476e5d90a1f52a989f9eefbbf381d358924a44a648bf0edb"),
        ModelFile("tokenizer_config.json", "3be33c710b17ac8686cd2b82ec044b0cd1122ff92c651d7170bfe1af8256ebfb"),
    ),
)
RATE = 22050
_MONTHS = "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند".split()
_DATE = re.compile(r"(?<!\S)([0-9۰-۹٠-٩]{1,2}) +(" + "|".join(_MONTHS) + r")(?=$|[\s.،؟])")
_WORD = r"[ءآأؤإئابتثجحخدذرزسشصضطظعغفقکگلمنوهیپچژۀيكة]+"
_WORD = rf"{_WORD}(?:‌{_WORD})*"
_SENTENCE = re.compile(rf"{_WORD}(?:،? +{_WORD})*[.؟]?")
_PERSIAN_TANWIN = re.compile(r"(?<![\w\u200c])(حتم|بعد|لطف|واقع)(?:ا\u064b|\u064bا)(?![\w\u200c])")
_WRITTEN_EZAFE = re.compile(r"(?<=[آ-ی])(?:ه\u0654|ۀ)(?=$|[\s.،؟!?؛…:])")


class ManaTrial:
    """Local reader with explicit model directories and optional, lazy dependencies."""

    info = EngineInfo("speak", "mana_ge_trial", "mana-ad9dd851-ge-9587f1e7-s2-r4",
                      frozenset({"fa"}), True, MANA, (GE,))
    model_label = info.version

    @classmethod
    def from_local(cls, voice_dir: Path, ge_dir: Path) -> "ManaTrial":
        from .mana_phonemes import ordinal

        def load():
            from .mana_runtime import build_renderer
            return build_renderer(voice_dir, ge_dir)

        return cls(voice_dir, ge_dir, ordinal, load)

    def __init__(self, voice_dir: Path, ge_dir: Path, ordinal: Callable[[int], str],
                 load: Callable[[], Callable[[str], bytes]]) -> None:
        self.voice_dir, self.ge_dir = voice_dir, ge_dir
        self.ordinal, self.load = ordinal, load
        self._lock = threading.Lock()
        self._startup_lock = threading.Lock()
        self._warmed = False
        self._render = None
        self._verified = self.file_status() == "verified"

    def file_status(self) -> str:
        voice = MANA.verify(self.voice_dir)
        return GE.verify(self.ge_dir) if voice == "verified" else voice

    def ready(self) -> bool:
        return self._verified

    def _ensure_loaded(self) -> Callable[[str], bytes]:
        if self._render is None:
            if self.file_status() != "verified":
                self._verified = False
                raise SenseUnavailable("INVALID_ASSETS")
            self._render = self.load()
        return self._render

    def preload(self) -> None:
        """Optional, explicit initialization before registration in a trial process."""
        if not self.ready():
            raise SenseUnavailable("NOT_READY")
        try:
            with self._lock:
                self._ensure_loaded()
        except Exception:
            raise SenseUnavailable("TRIAL_LOAD_FAILED") from None

    def normalize(self, text: str, language: str) -> str:
        if language != "fa":
            return text

        def date(match):
            day, month = int(match[1]), match[2]
            if not 1 <= day <= (31 if _MONTHS.index(month) < 6 else 30):
                raise SenseUnavailable("UNSUPPORTED_DATE")
            return self.ordinal(day) + " " + month

        # Common Persian adverbs with final tanwin are pronounced with /an/.
        # Use a phonetic spelling only in this reader's input.
        pronunciations = _PERSIAN_TANWIN.sub(r"\1ن", text)
        pronunciations = _WRITTEN_EZAFE.sub("ه‌ی", pronunciations)
        return _DATE.sub(date, pronunciations)

    def warm_up(self) -> None:
        """Run one private, synthetic probe. Never enter the user cache or call a fallback."""
        with self._startup_lock:
            if self._warmed:
                return
            self.preload()
            self.speak(["صدای من را می‌شنوی؟"], "fa")
            self._warmed = True

    def speak(self, parts: list[str], language: str) -> tuple[bytes, int]:
        if language != "fa" or not self.ready() or not parts:
            raise SenseUnavailable("NOT_READY")
        sentences = [s for part in parts for s in re.split(r"(?<=[.؟])\s+|\n+", part.strip())]
        if any(len(s) > 160 or not _SENTENCE.fullmatch(s) for s in sentences):
            raise SenseUnavailable("UNSUPPORTED_TEXT")
        if not self._lock.acquire(timeout=WAIT_S):
            raise SenseUnavailable("BUSY")
        try:
            render = self._ensure_loaded()
            frames = []
            for sentence in sentences:
                pcm = render(sentence)
                if not isinstance(pcm, bytes) or len(pcm) % 2 or not RATE <= len(pcm) <= 36 * RATE or not any(pcm):
                    raise SenseUnavailable("INVALID_PCM")
                frames.append(pcm)
            data = io.BytesIO()
            with wave.open(data, "wb") as stream:
                stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                stream.writeframes(bytes(2 * (RATE * GAP_MS // 1000)).join(frames))
            return data.getvalue(), RATE
        except SenseUnavailable:
            raise
        except Exception:
            raise SenseUnavailable("TRIAL_FAILED") from None
        finally:
            self._lock.release()
