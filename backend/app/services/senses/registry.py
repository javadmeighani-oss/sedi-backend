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


class Engine(Protocol):
    info: EngineInfo

    def ready(self) -> bool:  # cheap check (model present, intact); never raises
        ...


_engines: dict = {k: [] for k in KINDS}
_lock = threading.Lock()


def register(engine: Engine) -> None:
    if engine.info.kind not in KINDS:
        raise ValueError("unknown sense kind")
    with _lock:
        lst = _engines[engine.info.kind]
        lst[:] = [e for e in lst if e.info.name != engine.info.name] + [engine]


def engines(kind: str) -> list:
    with _lock:
        return list(_engines.get(kind, []))


def chain(kind: str, language: str, *, own_first: Callable[[str], bool]) -> list:
    """The ordered engines for ``language``: Sedi's own engines first when ``own_first(language)`` says so, hosted ones otherwise first."""
    fit = [e for e in engines(kind) if language in e.info.languages]
    own = [e for e in fit if e.info.on_sedi_server]
    hosted = [e for e in fit if not e.info.on_sedi_server]
    return (own + hosted) if own_first(language) else hosted
