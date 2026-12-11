# backend.app.services.voice.speech_style
"""R-184 am.1: how Sedi sounds — ONE versioned place, tunable without touching code paths (env overrides model / voice / format).

Persona (R-185): a composed, educated, warm woman of about forty, same persona in fa/ar/en, never a clone of a real person.
Bump ``STYLE_VERSION`` whenever the instruction text changes so cached audio is never served with an old style.
"""
from __future__ import annotations

import os

STYLE_VERSION = "v1"
DEFAULT_MODEL = "gpt-audio"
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
        "Speak natural standard Tehran Persian as a native Iranian woman would, with NO foreign accent: Persian vowels and consonants, "
        "correct stress and ezafe; never an Arabic, Turkish, Hindi or English accent. Say the letter ق as the Persian voiced uvular sound. "
        "The name «صدی» is pronounced Sa-di."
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
