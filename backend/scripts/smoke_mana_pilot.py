"""Synthetic, offline smoke check for the packaged local voice."""
import io
import json
import wave

from backend.app.services.voice import tts
from backend.app.services.voice.mana_pilot import prepare_mana_pilot
from backend.app.services.voice.mana_trial import ManaTrial

CASES = (
    "سلام.",
    "سلام، خوشحالم که صحبت می‌کنیم.",
    "حتماً.",
    "ممنون.",
    "خدا را شکر، همه رسیدند.",
    "قرار ما ۲۳ مهر است.",
    "پیام را خواندی؟",
)


def main() -> None:
    if prepare_mana_pilot() != "ready":
        raise RuntimeError("Mana pilot failed to initialize")
    for turn, text in enumerate(CASES, 1):
        first = tts.synthesize(text, "fa", scope=(1, turn))
        repeat = tts.synthesize(text, "fa", scope=(1, turn))
        if not (first.model == repeat.model == ManaTrial.model_label
                and first.audio == repeat.audio and repeat.cached
                and first.tokens_in == first.tokens_out == repeat.tokens_in == repeat.tokens_out == 0):
            raise RuntimeError(f"case {turn}: unexpected reader, replay or token usage")
        with wave.open(io.BytesIO(first.audio)) as stream:
            if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth()) != (22050, 1, 2):
                raise RuntimeError(f"case {turn}: unexpected audio format")
            if not any(stream.readframes(stream.getnframes())):
                raise RuntimeError(f"case {turn}: empty waveform")
    print(json.dumps({"reader": ManaTrial.model_label, "cases": len(CASES), "hosted_tokens": 0}))


if __name__ == "__main__":
    main()
