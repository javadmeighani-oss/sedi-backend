"""Build and rehearse a local Linux candidate. No registry writes or deployment.

From a clean checkout: python scripts/build_mana_candidate.py NEW_OUTPUT_DIRECTORY
Only the two JSON reports are CI artifacts. Keep the image archive private.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def run(*args, stdin=None):
    return subprocess.run(args, stdin=stdin, check=True, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8").stdout.strip()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def inspect(image, field):
    return run("docker", "image", "inspect", "--format", field, image)


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(output):
    sha = run("git", "rev-parse", "HEAD")
    require(not run("git", "status", "--porcelain"), "Use a clean checkout")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    base = f"sedi-mana-base:{sha}"
    image = f"sedi-backend:mana-r4-{sha}"
    # Export tracked inputs only. Never copy a local environment or working models.
    with tempfile.TemporaryDirectory(dir=output) as temp:
        source = Path(temp) / "source.tar"
        run("git", "archive", "--format=tar", "-o", str(source), sha,
            "Dockerfile", "Dockerfile.mana-pilot", ".dockerignore", "backend")
        for tag, options in (
            (base, []),
            (image, ["--file", "Dockerfile.mana-pilot", "--build-arg",
                     f"SEDI_BASE_IMAGE={base}", "--label", f"org.opencontainers.image.revision={sha}"]),
        ):
            with source.open("rb") as stream:
                run("docker", "build", "--tag", tag, *options, "-", stdin=stream)
    base_id = inspect(base, "{{.Id}}")
    before = inspect(image, "{{.Id}}")
    require(before != base_id, "Pilot and base must differ")
    archive = output / "candidate.tar.partial"
    run("docker", "image", "save", "--output", str(archive), image)
    digest = checksum(archive)
    run("docker", "image", "rm", image)
    require(not run("docker", "image", "ls", "--quiet", image), "Image tag still present")
    require(checksum(archive) == digest, "Transfer checksum mismatch")
    run("docker", "image", "load", "--input", str(archive))
    require(inspect(image, "{{.Id}}") == before and inspect(base, "{{.Id}}") == base_id,
            "Image identity changed")
    require(inspect(image, '{{index .Config.Labels "org.opencontainers.image.revision"}}') == sha,
            "Wrong source revision")
    offline = ["docker", "run", "--rm", "--network", "none", "--cpus", "2",
               "--memory", "1g", "--memory-swap", "1g"]
    enabled = ["--env", "SEDI_VOICE_LOCAL_FA_ENABLED=1"]
    smoke = json.loads(run(*offline, *enabled, before, "python", "-m", "backend.scripts.smoke_mana_pilot"))
    require(smoke["reader"] == "mana-ad9dd851-ge-9587f1e7-s2-r4"
            and smoke["cases"] == len(smoke["synthetic_pcm_sha256"]) == 15
            and smoke["hosted_tokens"] == 0, "Unexpected acceptance evidence")
    run(*offline, "--env", "SEDI_VOICE_LOCAL_FA_ENABLED=0", base_id, "python", "-c",
        'from backend.app.services.voice.mana_pilot import prepare_mana_pilot; '
        'assert prepare_mana_pilot() == "disabled"')
    run(*offline, *enabled, "--env", "SEDI_MANA_PILOT_ASSETS=/opt/sedi/missing-pilot-bundle",
        before, "python", "-c",
        'from backend.app.services.voice import local_reader, tts; '
        'from backend.app.services.voice.mana_pilot import prepare_mana_pilot; '
        'assert prepare_mana_pilot() == "unavailable"; '
        'r = tts.synthesize("سلام.", "fa", scope=(1, 1)); '
        'assert r.model == local_reader.LocalFaReader.model_label and not r.tokens_in and not r.tokens_out')
    report = dict(checkout_sha=sha, pilot_image_id=before, base_image_id=base_id,
                  archive_sha256=digest, archive_bytes=archive.stat().st_size,
                  reload_verified=True, local_tag=image)
    for name, data in (("transfer", report), ("smoke", smoke)):
        (output / f"mana-{name}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(json.dumps(data))
    archive.rename(output / "candidate.tar")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
