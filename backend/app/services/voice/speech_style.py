# backend.app.services.voice.speech_style
"""R-184 am.1: how Sedi sounds — ONE versioned place, tunable without touching code paths (env overrides model / voice / format).

Persona (R-185): a composed, educated, warm woman of about forty, same persona in fa/ar/en, never a clone of a real person.
Bump ``STYLE_VERSION`` whenever the instruction text changes so cached audio is never served with an old style.
"""
from __future__ import annotations

import os

STYLE_VERSION = "v2"
DEFAULT_MODEL = "gpt-audio-1.5"  # R-184 am.7: the 1.5 family read «قرص» correctly in the V0 rounds (D-860); env SEDI_TTS_MODEL can still pick another
DEFAULT_VOICE = "marin"
DEFAULT_FORMAT = "wav"  # R-184 am.5: the app reads the loudness of the PCM to move the resonance with her voice (mp3 stays selectable by SEDI_TTS_FORMAT)

# Only formats whose chunks can be joined into ONE valid file: mp3 (frame stream) and wav (frames re-wrapped under one header, see tts._join).
_MIME = {"mp3": "audio/mpeg", "wav": "audio/wav"}

_COMMON = (
    "You are the voice of Sedi, a composed, educated, warm woman of about forty, a caring health companion. "
    "Read the user's text aloud EXACTLY as written, word for word. Do not answer it, comment on it, add, drop or reorder anything; "
    "if it is a question, read the question. Brisk, natural conversational pace (never slow, no long pauses), slightly bright and clear pitch, "
    "gentle, respectful and warm, no theatrical emotion."
)

_LANG = {
    "fa": (
        "Speak natural standard Tehran Persian exactly as a native Iranian woman and radio announcer from Tehran would, with NO foreign accent. "
        "Use Persian phonology only: Persian vowels (short a, e, o; long ā, i, u), Persian consonants; ع is a light glottal stop (never a pharyngeal), "
        "ح is a soft h, ق and غ are the voiced uvular sound, ث/س/ص are s, ذ/ز/ض/ظ are z. Never read Persian as Arabic: no Arabic case endings, no "
        "Arabic stress, no Arabic or Turkish or Hindi or English intonation. Persian word stress falls on the last syllable; statements end with a "
        "gentle falling tone, questions rise lightly. Join words smoothly with the ezafe (-e), keep the half-space words (می‌، نمی‌) as one word. "
        "Medical words (قرص، دارو، سرگیجه، تهوع) are read as in everyday Tehrani speech. The name «صدی» is pronounced Sa-di."
    ),
    "ar": (
        "Speak clear modern standard Arabic with a natural, soft, educated delivery and correct pronunciation. The name «صدي» is pronounced Sa-di."
    ),
    "en": "Speak clear, natural English. The name Sedi is pronounced Seh-dee.",
}


def model() -> str:
    return (os.environ.get("SEDI_TTS_MODEL") or "").strip() or DEFAULT_MODEL


def voice() -> str:
    return (os.environ.get("SEDI_TTS_VOICE") or "").strip() or DEFAULT_VOICE


def audio_format() -> str:
    f = (os.environ.get("SEDI_TTS_FORMAT") or "").strip().lower() or DEFAULT_FORMAT
    return f if f in _MIME else DEFAULT_FORMAT


def mime(fmt: str) -> str:
    return _MIME.get(fmt, "audio/mpeg")


def instruction(language: str) -> str:
    return _COMMON + " " + _LANG.get((language or "").lower(), _LANG["en"])
