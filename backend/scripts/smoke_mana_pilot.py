"""Synthetic, offline smoke check for the packaged local voice."""
import hashlib
import io
import json
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from threading import Barrier

from backend.app.services.voice import tts
from backend.app.services.voice.mana_pilot import prepare_mana_pilot
from backend.app.services.voice.mana_trial import ManaTrial

EXPECTED_READER = "mana-ad9dd851-ge-9587f1e7-s2-r4"
CASES = (
    "سلام.",
    "سلام، خوشحالم که صحبت می‌کنیم.",
    "حتماً.",
    "ممنون.",
    "خدا را شکر، همه سالم رسیدند.",
    "همه سالم برگشتند.",
    "با همه دوستان صحبت کردم.",
    "خوشحالم که صحبت کوتاهی داشتیم.",
    "فردا به خانه می‌آیی.",
    "فردا به خانه می‌آیی؟",
    "زمان دیدار ما ۲۳ مهر است.",
    "حتماً. خوشحالم که امروز صحبت کردیم. زمان شروع را می‌دانی؟",
    "خدا را شکر، همه رسیدند.",
    "قرار ما ۲۳ مهر است.",
    "پیام را خواندی؟",
)


def main() -> None:
    if ManaTrial.model_label != EXPECTED_READER:
        raise RuntimeError("Unexpected pilot revision")
    start = time.perf_counter()
    if prepare_mana_pilot() != "ready":
        raise RuntimeError("Mana pilot failed to initialize")
    warmup_ms = elapsed_ms(start)
    sequential_ms = []
    fingerprints = {}
    for turn, text in enumerate(CASES, 1):
        start = time.perf_counter()
        first = tts.synthesize(text, "fa", scope=(1, turn))
        sequential_ms.append(elapsed_ms(start))
        repeat = tts.synthesize(text, "fa", scope=(1, turn))
        if not (first.model == repeat.model == EXPECTED_READER
                and not first.truncated and not repeat.truncated
                and first.audio == repeat.audio and repeat.cached
                and first.tokens_in == first.tokens_out == repeat.tokens_in == repeat.tokens_out == 0):
            raise RuntimeError(f"case {turn}: unexpected reader, replay or token usage")
        with wave.open(io.BytesIO(first.audio)) as stream:
            if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (22050, 1, 2):
                raise RuntimeError(f"case {turn}: unexpected audio format")
            pcm = stream.readframes(stream.getnframes())
            if len(pcm) != 2 * stream.getnframes() or not any(pcm):
                raise RuntimeError(f"case {turn}: empty or incomplete waveform")
            fingerprints[text] = hashlib.sha256(pcm).hexdigest()
    if len(set(fingerprints.values())) != len(CASES):
        raise RuntimeError("Distinct pilot phrases produced identical audio")
    gate = Barrier(3)

    def generate(turn: int, text: str) -> float:
        gate.wait(timeout=10)
        start = time.perf_counter()
        result = tts.synthesize(text, "fa", scope=(2, turn))
        duration = elapsed_ms(start)
        if result.cached or result.truncated or result.model != EXPECTED_READER or result.tokens_in or result.tokens_out:
            raise RuntimeError(f"case {turn}: expected one independent local synthesis")
        return duration

    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = [pool.submit(generate, turn, text) for turn, text in enumerate(CASES[-3:], 1)]
        concurrent_ms = [task.result(timeout=90) for task in tasks]

    stats = {
        "reader": ManaTrial.model_label,
        "cases": len(CASES),
        "synthetic_pcm_sha256": fingerprints,
        "hosted_tokens": 0,
        "warmup_ms": warmup_ms,
        "sequential_median_ms": median(sequential_ms),
        "parallel_3_ms": concurrent_ms,
    }
    peak = read_cgroup_bytes("memory.peak")
    if peak is not None:
        stats["cgroup_peak_mib"] = round(peak / 1024**2, 1)
    limit = read_cgroup_bytes("memory.max")
    if limit is not None:
        stats["cgroup_limit_mib"] = round(limit / 1024**2, 1)
    print(json.dumps(stats))


def elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def read_cgroup_bytes(name: str) -> int | None:
    try:
        return int((Path("/sys/fs/cgroup") / name).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    main()
