"""Prepare the exact inference files for the offline Mana pilot image."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import BinaryIO

from backend.app.services.senses.models import ModelSpec
from backend.app.services.voice.mana_trial import GE, MANA


GE_ARCHIVE = "model-weights/homo-ge2pe.zip"
GE_ARCHIVE_SHA256 = "773051971a8ec03f030c142664621852e34293688bba9350405a7f08110941fc"
DOWNLOAD_LIMIT = 128 * 1024 * 1024


def _copy_verified(source: BinaryIO, destination: Path, expected_digest: str) -> None:
    digest = hashlib.sha256()
    size = 0
    with destination.open("xb") as output:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            size += len(chunk)
            if size > DOWNLOAD_LIMIT:
                raise ValueError(f"{destination.name}: artifact exceeded the download limit")
            digest.update(chunk)
            output.write(chunk)
    if not size or digest.hexdigest() != expected_digest:
        raise ValueError(f"{destination.name}: artifact digest mismatch")


def _download(model: ModelSpec, name: str, destination: Path, digest: str) -> None:
    if model.revision is None:
        raise ValueError("model revision is required")
    url = f"{model.source}/resolve/{model.revision}/{name}"
    with urllib.request.urlopen(url, timeout=90) as response:
        _copy_verified(response, destination, digest)


def extract_ge_inference(archive: Path, destination: Path) -> None:
    """Extract by exact member name only, ignoring every training artifact."""
    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        for artifact in GE.files:
            matching = [entry for entry in entries if entry.filename == artifact.name]
            if len(matching) != 1 or matching[0].is_dir() or matching[0].file_size > DOWNLOAD_LIMIT:
                raise ValueError(f"{artifact.name}: invalid inference archive entry")
            with source.open(matching[0]) as data:
                _copy_verified(data, destination / artifact.name, artifact.sha256)


def package(destination: Path, *, source: Path | None = None) -> None:
    """Publish a complete verified set, or leave the output path absent."""
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mana-assets-", dir=destination.parent) as temp:
        staging = Path(temp) / "assets"
        voice_dir, ge_dir = staging / "mana", staging / "ge"
        voice_dir.mkdir(parents=True)
        ge_dir.mkdir()
        if source is not None:
            for model, target in ((MANA, voice_dir), (GE, ge_dir)):
                input_dir = source / target.name
                if model.verify(input_dir) != "verified":
                    raise ValueError(f"{target.name}: unverified source assets")
                for artifact in model.files:
                    shutil.copyfile(input_dir / artifact.name, target / artifact.name)
        else:
            for artifact in MANA.files:
                _download(MANA, artifact.name, voice_dir / artifact.name, artifact.sha256)
            archive = Path(temp) / "ge-inference.zip"
            _download(GE, GE_ARCHIVE, archive, GE_ARCHIVE_SHA256)
            extract_ge_inference(archive, ge_dir)
        if MANA.verify(voice_dir) != "verified" or GE.verify(ge_dir) != "verified":
            raise ValueError("packaged model verification failed")
        # Temporary staging and the destination are siblings on the same filesystem.
        staging.rename(destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--source", type=Path, help="copy an existing verified mana/ and ge/ bundle")
    args = parser.parse_args()
    package(args.destination, source=args.source)
    print("Verified 2 Mana and 6 Homo-GE2PE inference files")


if __name__ == "__main__":
    main()
