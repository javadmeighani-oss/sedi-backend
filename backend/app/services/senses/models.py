"""Model provenance and offline integrity checks shared by speak, listen and see."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelFile:
    name: str
    sha256: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", self.name):
            raise ValueError("expected a model filename")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("expected a lowercase SHA-256 digest")


@dataclass(frozen=True)
class ModelSpec:
    """Source declaration only. A license label does not grant deployment approval."""

    source: str
    revision: str | None
    license_id: str
    files: tuple[ModelFile, ...] = ()

    def __post_init__(self) -> None:
        if not self.source.strip() or not self.license_id.strip():
            raise ValueError("missing model provenance")
        if self.files and not (self.revision or "").strip():
            raise ValueError("local model revision required")
        if len({f.name.casefold() for f in self.files}) != len(self.files):
            raise ValueError("duplicate model filename")

    def verify(self, directory: Path) -> str:
        """Check all declared local assets, returning only a bounded status."""
        if not self.files:
            return "unverified"
        try:
            for item in self.files:
                path = directory / item.name
                if path.is_symlink() or not path.is_file():
                    return "missing_or_invalid"
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1 << 20), b""):
                        digest.update(block)
                if digest.hexdigest() != item.sha256:
                    return "hash_mismatch"
        except (OSError, ValueError):
            return "unreadable"
        return "verified"
