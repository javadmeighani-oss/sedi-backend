# backend.app.services.voice.listening_round
"""R-184 am.1: a LISTENING ROUND — the standard sentences rendered with the CURRENT style/model/voice, so Javad's ear can judge a change
before it is switched on. Dev/ops helper: writes files only into the folder it is given; never used on the request path.

    PYTHONPATH=. python -m backend.app.services.voice.listening_round <output_folder> [label]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Optional

from backend.app.services.voice import speech_style as style
from backend.app.services.voice import tts

SENTENCES = [
    ("fa-intro", "fa", "سلام، من صدی هستم، همراه و مشاور سلامت تو. هر چه امروز بر تو گذشته است، آرام برایم بگو؛ من کنارت هستم."),
    ("fa-dose", "fa", "این قرص را بعد از غذا مصرف کن و میان دو نوبت، دست‌کم شش ساعت فاصله بگذار. اگر سرگیجه یا تهوع داشتی، همان لحظه به من بگو."),
    ("fa-time", "fa", "یادآوری دارویت ساعت ۸:۳۰ صبح است و فردا ساعت ۱۴:۱۵ نوبت آزمایش خون داری. بیست و پنج دقیقه زودتر راه بیفت."),
    ("fa-unit", "fa", "برای سردرد، قرص ۴۰۰ mg را همراه غذا بخور و هر ۸ ساعت یک بار تکرار کن."),
    ("fa-long", "fa", "امروز گام اول را برداشتی و این برای من ارزشمند است. بدنت به استراحت و آب کافی نیاز دارد. "
                      "شب زودتر بخواب و فردا صبح یک پیاده‌روی کوتاه بیست دقیقه‌ای داشته باش. من فردا از تو خبر می‌گیرم."),
    ("ar-intro", "ar", "مرحباً، أنا صدي، رفيقتك ومستشارتك الصحية. أخبرني بهدوء كيف كان يومك، أنا هنا معك."),
    ("en-intro", "en", "Hello, I'm Sedi, your health companion and adviser. Tell me calmly how your day went; I'm right here with you."),
]


def run(out_dir: str, label: Optional[str] = None, client: Any = None) -> dict:
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    tag = label or f"{style.model()}-{style.voice()}-{style.STYLE_VERSION}"
    report = {"label": tag, "model": style.model(), "voice": style.voice(), "format": style.audio_format(), "style": style.STYLE_VERSION, "items": []}
    for name, lang, text in SENTENCES:
        t0 = time.time()
        row: dict = {"sample": name}
        try:
            tts.clear_cache()
            res = tts.synthesize(text, lang, client=client)
            (folder / f"{name}_{tag}.{res.fmt}").write_bytes(res.audio)
            row.update(seconds=round(time.time() - t0, 1), kb=len(res.audio) // 1024, chunks=res.chunks, tokens_in=res.tokens_in, tokens_out=res.tokens_out)
        except tts.SpeechUnavailable as exc:
            row["error"] = str(exc)
        report["items"].append(row)
    (folder / f"report_{tag}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


if __name__ == "__main__":  # pragma: no cover
    out = run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    print(json.dumps(out, ensure_ascii=False, indent=1))
