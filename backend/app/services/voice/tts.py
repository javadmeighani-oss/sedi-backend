# backend.app.services.voice.tts
"""R-184 / R-185 V1b: the READER. Turns a reply Sedi already produced (and all her guards approved) into speech; never produces content.

R-187: the reader is one SENSE (``services/senses``): an ordered chain of speak engines. Sedi's OWN engine on her server
(``local_reader``, Persian) comes first when ``SEDI_VOICE_LOCAL_FA_ENABLED`` is on; the hosted reader (``_speak_chunk``, settings in
``speech_style``) serves Arabic / English and is the fallback. Fail-open: when no engine can read, ``SpeechUnavailable`` and the text chat is
untouched.
No text or audio is ever logged.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
import threading
import wave
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, replace
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.senses import registry
from backend.app.services.senses.models import ModelSpec
from backend.app.services.senses.registry import EngineInfo, SenseUnavailable
from backend.app.services.voice import local_reader
from backend.app.services.voice import speech_style as style
from backend.app.services.voice import speech_text

MAX_PARALLEL = 3
PUBLIC_PHRASES = ("session.hello_noname", "voice.public.greeting", "voice.public.checking", "voice.public.understood")
REQUEST_TIMEOUT_S = 60
CACHE_MAX = 32
CACHE_TTL_S = 20 * 60


class SpeechUnavailable(Exception):
    """The reader could not produce audio (provider error, empty audio, nothing to say). The caller answers 503; the chat text is unaffected."""


@dataclass
class SpeechResult:
    audio: bytes
    mime: str
    model: str
    voice: str
    fmt: str
    chunks: int
    truncated: bool
    tokens_in: int = 0
    tokens_out: int = 0
    cached: bool = False


_cache: "OrderedDict[str, tuple[float, SpeechResult]]" = OrderedDict()
_inflight: dict[str, Future[tuple[Optional[SpeechResult], bool]]] = {}
_lock = threading.Lock()


def _replay(result: SpeechResult) -> SpeechResult:
    # Only the caller that contacted the provider records token usage.
    return replace(result, tokens_in=0, tokens_out=0, cached=True)


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _default_client() -> Any:
    from backend.app.core.conversation import prompts

    return prompts.client


def _speak_chunk(client: Any, text: str, language: str, model: str, voice: str, fmt: str) -> tuple[bytes, int, int]:
    """THE provider call (chat-completions audio output). Returns (audio bytes, tokens_in, tokens_out)."""
    resp = client.with_options(timeout=REQUEST_TIMEOUT_S).chat.completions.create(
        model=model,
        modalities=["text", "audio"],
        audio={"voice": voice, "format": fmt},
        messages=[{"role": "system", "content": style.instruction(language)}, {"role": "user", "content": text}],
    )
    audio = resp.choices[0].message.audio
    data = base64.b64decode(audio.data) if audio is not None and getattr(audio, "data", None) else b""
    usage = getattr(resp, "usage", None)
    return data, int(getattr(usage, "prompt_tokens", 0) or 0), int(getattr(usage, "completion_tokens", 0) or 0)


def _join(fmt: str, parts: list) -> bytes:
    """ONE valid file from the chunk audios: mp3 is a frame stream (plain concatenation plays); wav chunks are complete files, so their frames are
    re-wrapped under a single header (Codex P2). Anything else cannot be joined safely and is refused."""
    if len(parts) == 1:
        return parts[0]
    if fmt == "mp3":
        return b"".join(parts)
    if fmt == "wav":
        out = io.BytesIO()
        params = None
        with wave.open(out, "wb") as w:
            for p in parts:
                with wave.open(io.BytesIO(p), "rb") as r:
                    cur = (r.getnchannels(), r.getsampwidth(), r.getframerate())
                    if params is None:
                        params = cur
                        w.setnchannels(cur[0])
                        w.setsampwidth(cur[1])
                        w.setframerate(cur[2])
                    elif cur != params:
                        raise ValueError("wav parameters differ")
                    w.writeframes(r.readframes(r.getnframes()))
        return out.getvalue()
    raise ValueError("format cannot be joined")


def synthesize(
    text: str, language: str, *, scope: Optional[tuple[int, int]] = None, client: Any = None,
) -> SpeechResult:
    """Scope stored replies to (authenticated user, eligible turn). Offline listening rounds have no scope."""
    lang = language if language in ("fa", "ar", "en") else "en"
    spoken = speech_text.prepare(text, lang)
    parts, truncated = speech_text.chunks(spoken)
    if not parts:
        raise SpeechUnavailable("NOTHING_TO_SPEAK")
    local_only = lang == "fa" and bool(mana_pilot_assets())
    engines = [
        e for e in registry.chain("speak", lang, own_first=_own_first)
        if (not local_only or e.info.on_sedi_server) and e.ready()
    ]
    reason = "NO_ENGINE"
    for position, engine in enumerate(engines):
        try:
            # Only exact original catalog text can reuse a prebuilt clip. No request fills this bank.
            if isinstance(engine, _OwnReader):
                clip = engine.public_clip(text, lang)
                if clip is not None:
                    return clip
                # If only the backup can read this fixed phrase, avoid repeating a failed
                # preparation. Never skip to a provider, a user cache or an unready reader.
                if engine.public_miss(text, lang) and position + 1 < len(engines):
                    backup = engines[position + 1]
                    if isinstance(backup, _OwnReader):
                        clip = backup.public_clip(text, lang)
                        if clip is not None:
                            return clip
            # Optional pronunciation cues precede numeric expansion for this engine only.
            reading, segments, cut = spoken, parts, truncated
            normalize = getattr(engine, "normalize", None)
            if normalize is not None:
                reading = speech_text.prepare(normalize(speech_text.clean(text), lang), lang)
                segments, cut = speech_text.chunks(reading)
                if not segments:
                    raise SenseUnavailable("NOTHING_TO_SPEAK")
            fields = [str(scope), engine.cache_id(), lang, reading]
            key = hashlib.sha256("\x1f".join(fields).encode("utf-8")).hexdigest()
            return _read_cached(key, engine, segments, cut, lang, client)
        except SenseUnavailable as exc:
            reason = str(exc)
    raise SpeechUnavailable(reason)


def _read_cached(key: str, engine: Any, parts: list[str], truncated: bool, lang: str, client: Any) -> SpeechResult:
    """Share one producer attempt. Each caller retains its own fallback policy."""
    # A cache miss and ownership of the work must be decided atomically.
    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            if time.monotonic() - hit[0] <= CACHE_TTL_S:
                _cache.move_to_end(key)
                return _replay(hit[1])
            del _cache[key]
        pending = _inflight.get(key)
        owner = pending is None
        if pending is None:
            pending = _inflight[key] = Future()

    if not owner:
        try:
            shared, retryable = pending.result(timeout=REQUEST_TIMEOUT_S)
        except FutureTimeout:
            # The original call still owns the work. Never start another on timeout.
            raise SpeechUnavailable("WAIT_TIMEOUT") from None
        if shared is None:
            if retryable:
                raise SenseUnavailable("SYNTHESIS_FAILED")
            raise SpeechUnavailable("SYNTHESIS_FAILED")
        return _replay(shared)

    result = None
    retryable = False
    try:
        result = engine.read(parts, truncated, lang, client)
        return result
    except (SpeechUnavailable, SenseUnavailable) as exc:
        retryable = True
        raise SenseUnavailable(str(exc) or type(exc).__name__) from None
    finally:
        # Release waiters even on failure, without sharing provider exceptions or tracebacks.
        with _lock:
            del _inflight[key]
            if result is not None:
                _cache[key] = (time.monotonic(), result)
                while len(_cache) > CACHE_MAX:
                    _cache.popitem(last=False)
        pending.set_result((result, retryable))


def local_fa_enabled() -> bool:
    return os.environ.get("SEDI_VOICE_LOCAL_FA_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def mana_pilot_assets() -> str:
    """The pilot image supplies a bundle path. The current local-voice switch still gates it."""
    return os.environ.get("SEDI_MANA_PILOT_ASSETS", "").strip() if local_fa_enabled() else ""


def _own_first(language: str) -> bool:
    return language == "fa" and local_fa_enabled()


class _HostedReader:
    """The hosted reader (gpt-audio family, settings in speech_style): all three languages, the fallback of Sedi's own engine."""

    info = EngineInfo(kind="speak", name="hosted_reader", version="hosted", languages=frozenset({"fa", "ar", "en"}), on_sedi_server=False)

    def audit_info(self) -> EngineInfo:
        return replace(
            self.info, version=style.STYLE_VERSION,
            model=ModelSpec(source=style.model(), revision=None, license_id="LicenseRef-ProviderTerms"),
        )

    def ready(self) -> bool:
        return True

    def cache_id(self) -> str:
        return "\x1f".join([self.info.name, style.STYLE_VERSION, style.model(), style.voice(), style.audio_format()])

    def read(self, parts: list[str], truncated: bool, lang: str, client: Any) -> SpeechResult:
        return _generate(parts, truncated, lang, style.model(), style.voice(), style.audio_format(), client)


class _OwnReader:
    """Sedi's own engine on her server (Persian, R-187): no tokens, deterministic, cannot answer or add words."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self.info = engine.info
        self.normalize = getattr(engine, "normalize", None)
        self._public: dict[tuple[str, str, str], SpeechResult] = {}
        self._unavailable: set[tuple[str, str, str]] = set()
        self._public_lock = threading.Lock()

    def prepare_public(self, *, missing_for: Optional["_OwnReader"] = None) -> int:
        """One process-local copy per fixed Persian phrase. Never use hosted fallback here."""
        with self._public_lock:
            if not self.info.on_sedi_server or "fa" not in self.info.languages or not self.ready():
                return 0
            for name in PUBLIC_PHRASES:
                text = sedi_copy.raw(name, "fa")
                if not isinstance(text, str) or not text or "{" in text or "}" in text:
                    continue
                if missing_for is not None and not missing_for.public_miss(text, "fa"):
                    continue
                key = (self.cache_id(), "fa", text)
                if key in self._public:
                    continue
                try:
                    reading = self.normalize(text, "fa") if self.normalize else text
                    parts, cut = speech_text.chunks(speech_text.prepare(reading, "fa"))
                    if parts and not cut:
                        self._public[key] = self.read(parts, False, "fa", None)
                        self._unavailable.discard(key)
                except Exception:  # an optional clip must never prevent other clips or ordinary playback
                    self._unavailable.add(key)
            return len(self._public)

    def public_clip(self, text: str, language: str) -> Optional[SpeechResult]:
        value = self._public.get((self.cache_id(), language, text))
        return _replay(value) if value is not None else None

    def public_miss(self, text: str, language: str) -> bool:
        return (self.cache_id(), language, text) in self._unavailable

    def ready(self) -> bool:
        return bool(self.engine.ready())

    def file_status(self) -> str:
        probe = getattr(self.engine, "file_status", None)
        return probe() if probe else "unverified"

    def cache_id(self) -> str:
        return "\x1f".join([self.info.name, self.info.version])

    def read(self, parts: list[str], truncated: bool, lang: str, client: Any) -> SpeechResult:
        audio, _rate = self.engine.speak(parts, lang)
        if not audio:
            raise SpeechUnavailable("EMPTY_AUDIO")
        return SpeechResult(
            audio=audio, mime=style.mime("wav"), model=getattr(self.engine, "model_label", self.info.name), voice=local_reader.SPEAKER,
            fmt="wav", chunks=len(parts), truncated=truncated,
        )


def use_own_engine(engine: Any) -> None:
    """Registers (or replaces) Sedi's own Persian engine in the chain. Tests pass a fake with the same contract."""
    registry.register(_OwnReader(engine))


def start_local_trial(engine: Any, *, prepare_phrases: bool = False) -> bool:
    """Explicit trial startup only. Keep the current chain usable until the probe succeeds."""
    if not local_fa_enabled() or not engine.info.on_sedi_server or engine.info.kind != "speak":
        return False
    if "fa" not in engine.info.languages or engine.info.name == local_reader.LocalFaReader.info.name:
        return False
    try:
        engine.warm_up()
        if not local_fa_enabled() or not engine.ready() or engine.file_status() != "verified":
            return False
    except Exception:  # an optional trial must not block startup or expose loader details
        return False
    reader = _OwnReader(engine)
    if prepare_phrases:
        reader.prepare_public()
        for backup in registry.engines("speak"):
            if isinstance(backup, _OwnReader) and backup.info.name != reader.info.name and backup.ready():
                backup.prepare_public(missing_for=reader)
                break
        if not local_fa_enabled() or not reader.ready():
            return False
    registry.register(reader, first=True)
    return True


registry.register(_HostedReader())
use_own_engine(local_reader.LocalFaReader())


def _generate(parts: list[str], truncated: bool, lang: str, model: str, voice: str, fmt: str, client: Any) -> SpeechResult:
    try:
        c = client if client is not None else _default_client()
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(parts))) as pool:
            done = list(pool.map(lambda p: _speak_chunk(c, p, lang, model, voice, fmt), parts))
    except Exception as exc:  # noqa: BLE001 - provider/network error; only the class name is kept (no text, no audio)
        raise SpeechUnavailable(type(exc).__name__) from None
    if any(not d[0] for d in done):
        raise SpeechUnavailable("EMPTY_AUDIO")
    try:
        audio = _join(fmt, [d[0] for d in done])
    except Exception:  # noqa: BLE001
        raise SpeechUnavailable("JOIN_FAILED") from None
    return SpeechResult(
        audio=audio, mime=style.mime(fmt), model=model, voice=voice, fmt=fmt, chunks=len(parts), truncated=truncated,
        tokens_in=sum(d[1] for d in done), tokens_out=sum(d[2] for d in done),
    )
