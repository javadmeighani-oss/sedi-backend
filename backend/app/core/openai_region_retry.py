"""R-174 / DEBT-R174-1: the server's outbound address sometimes lands in a region OpenAI refuses («403 Country, region, or territory not supported»);
about one call in three failed (2026-12-10 probe). A refused call has done nothing, so asking again is safe: every OpenAI create() call retries
that ONE error up to ``ATTEMPTS`` times with a short pause, everywhere (chat, searches, voice, document reading) from one place.
Fail-open: any other error passes through unchanged; kill switch ``SEDI_OPENAI_REGION_RETRY_DISABLED``. No request content is ever logged."""
from __future__ import annotations

import functools
import logging
import os
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

ATTEMPTS = 5  # R-176: the first try rides the pooled connection; every retry asks on a FRESH one (a kept-alive connection can stay tied to a refused address)
PAUSE_SECONDS = 0.3
DISABLED_ENV = "SEDI_OPENAI_REGION_RETRY_DISABLED"
_MARK = "_sedi_region_retry"


def is_region_refusal(exc: BaseException) -> bool:
    try:
        import openai

        if not isinstance(exc, openai.PermissionDeniedError):
            return False
    except Exception:  # noqa: BLE001
        return False
    text = str(exc).lower()
    return "country" in text or "region" in text or "territory" in text


def wrap(fn: Callable[..., Any], *, sleep: Callable[[float], None] = time.sleep, fresh: bool = False) -> Callable[..., Any]:
    if getattr(fn, _MARK, False):
        return fn

    @functools.wraps(fn)
    def inner(*args: Any, **kwargs: Any) -> Any:
        if os.getenv(DISABLED_ENV, "").strip().lower() in {"1", "true", "yes", "on"}:
            return fn(*args, **kwargs)
        for attempt in range(1, ATTEMPTS + 1):
            try:
                if fresh and attempt > 1:
                    headers = dict(kwargs.get("extra_headers") or {})
                    headers.setdefault("Connection", "close")  # the refused connection is closed after this try, the next one is new
                    kwargs["extra_headers"] = headers
                return fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                if attempt >= ATTEMPTS or not is_region_refusal(exc):
                    raise
                logger.warning("openai_region_refusal_retry attempt=%s", attempt)
                sleep(PAUSE_SECONDS * attempt)
        raise RuntimeError("unreachable")  # pragma: no cover

    setattr(inner, _MARK, True)
    return inner


def install() -> bool:
    """Wrap the synchronous ``create`` of the Responses and Chat Completions resources once (idempotent). True when installed."""
    try:
        from openai.resources.audio.transcriptions import Transcriptions
        from openai.resources.chat.completions import Completions
        from openai.resources.responses import Responses

        for cls in (Responses, Completions, Transcriptions):  # Codex P2, PR 292: the voice-message transcription is an OpenAI call too
            cls.create = wrap(cls.create, fresh=True)  # type: ignore[method-assign]
        return True
    except Exception:  # noqa: BLE001
        logger.warning("openai_region_retry_not_installed")
        return False
