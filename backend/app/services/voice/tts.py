# backend.app.services.voice.tts
"""R-184 / R-185 V1b: the READER. Turns a reply Sedi already produced (and all her guards approved) into speech; never produces content.

Adapter seam: ``synthesize`` talks to ONE function, ``_speak_chunk``; another provider (or model) only replaces that function / the env
settings in ``speech_style``. Fail-open: any provider error becomes ``SpeechUnavailable`` and the text chat is untouched.
No text or audio is ever logged.
"""
from __future__ import annotations

import base64
import hashlib
import io
import threading
import wave
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, replace
from typing import Any, Optional

from backend.app.services.voice import speech_style as style
from backend.app.services.voice import speech_text

MAX_PARALLEL = 3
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
_inflight: dict[str, Future[Optional[SpeechResult]]] = {}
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
    model, voice, fmt = style.model(), style.voice(), style.audio_format()
    fields = [str(scope), style.STYLE_VERSION, model, voice, fmt, lang, spoken]
    key = hashlib.sha256("\x1f".join(fields).encode("utf-8")).hexdigest()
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
            shared = pending.result(timeout=REQUEST_TIMEOUT_S)
        except FutureTimeout:
            # The original call still owns the work. Never start another on timeout.
            raise SpeechUnavailable("WAIT_TIMEOUT") from None
        if shared is None:
            raise SpeechUnavailable("SYNTHESIS_FAILED")
        return _replay(shared)

    result = None
    try:
        result = _generate(parts, truncated, lang, model, voice, fmt, client)
        return result
    finally:
        # Release waiters even on failure, without sharing provider exceptions or tracebacks.
        with _lock:
            del _inflight[key]
            if result is not None:
                _cache[key] = (time.monotonic(), result)
                while len(_cache) > CACHE_MAX:
                    _cache.popitem(last=False)
        pending.set_result(result)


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
