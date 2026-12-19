# backend.app.services.senses.registry
"""R-187: Sedi's SENSES layer. Sedi's BRAIN (thinking, knowledge, search, all guards) produces content; a SENSE only carries it to or from
the world and never produces content of its own.

Kinds: ``speak`` (Sedi's finished text -> audio, live now), ``listen`` (audio -> text) and ``see`` (image -> structured facts for I7) use the
same contract later. Each kind has a list of engines; a request walks ONE ordered chain (Sedi's own engine on her server first when it is
switched on for that language, a hosted engine after it), so a failing engine falls back and the chat is never affected.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Protocol

from backend.app.services.senses.models import ModelSpec

KINDS = ("speak", "listen", "see")


class SenseUnavailable(Exception):
    """No engine of the chain could serve the request (the caller degrades: text only / no transcript / no image facts)."""


@dataclass(frozen=True)
class EngineInfo:
    kind: str
    name: str
    version: str  # part of every cache key: a new model or style never serves old output
    languages: frozenset
    on_sedi_server: bool  # True = runs on Sedi's own server (no tokens, no outside service)
    model: ModelSpec | None = None
    dependencies: tuple[ModelSpec, ...] = ()


@dataclass(frozen=True)
class ModelStatus:
    info: EngineInfo
    ready: bool  # adapter's readiness check, not a live inference or a routing decision
    integrity: str


class Engine(Protocol):
    info: EngineInfo

    def ready(self) -> bool:  # cheap check (model present, intact); never raises
        ...


_engines: dict = {k: [] for k in KINDS}
_lock = threading.Lock()


def register(engine: Engine, *, first: bool = False) -> None:
    if engine.info.kind not in KINDS:
        raise ValueError("unknown sense kind")
    with _lock:
        lst = _engines[engine.info.kind]
        others = [e for e in lst if e.info.name != engine.info.name]
        lst[:] = [engine, *others] if first else [*others, engine]


def engines(kind: str) -> list:
    with _lock:
        return list(_engines.get(kind, []))


def model_inventory(kind: str | None = None) -> tuple[ModelStatus, ...]:
    """Explicit local audit. Run probes outside the registry lock, never on a chat turn."""
    if kind is not None and kind not in KINDS:
        raise ValueError("unknown sense kind")
    with _lock:
        snapshot = [e for k in (KINDS if kind is None else (kind,)) for e in _engines[k]]
    rows = []
    for engine in snapshot:
        info = engine.info
        integrity = "unverified" if info.on_sedi_server else "provider_managed"
        try:
            audit_info = getattr(engine, "audit_info", None)
            if audit_info:
                info = audit_info()
            probe = getattr(engine, "file_status", None)
            pinned = bool(info.on_sedi_server and info.model and info.model.files)
            if pinned and probe:
                integrity = probe()
                if integrity not in {"verified", "missing_or_invalid", "hash_mismatch", "unreadable"}:
                    integrity = "unverified"
            ready = (not pinned or integrity == "verified") and bool(engine.ready())
        except Exception:  # an unavailable adapter must not hide other engines or expose error details
            ready, integrity = False, "probe_error"
        rows.append(ModelStatus(info, ready, integrity))
    return tuple(rows)


def chain(kind: str, language: str, *, own_first: Callable[[str], bool]) -> list:
    """The ordered engines for ``language``: Sedi's own engines first when ``own_first(language)`` says so, hosted ones otherwise first."""
    fit = [e for e in engines(kind) if language in e.info.languages]
    own = [e for e in fit if e.info.on_sedi_server]
    hosted = [e for e in fit if not e.info.on_sedi_server]
    return (own + hosted) if own_first(language) else hosted
