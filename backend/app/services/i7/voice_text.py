# backend.app.services.i7.voice_text
"""R-185 V1a: small, deterministic helpers for the words of a transcribed voice message.

- ``stt_hint`` is a one-line prompt for the speech-to-text model: the assistant's name is «صدی» (the model otherwise writes «سدی»).
- ``fix_brand`` is the narrow post-edit glossary (R-007): «سدی» -> «صدی» (fa) and «سدي»/«سدی» -> «صدي» (ar) ONLY where the word is clearly the
  assistant being addressed (after a greeting / vocative, before «جان/عزیز», or at the start of a sentence), so real words and other names stay untouched.
"""
from __future__ import annotations

import re

_STT_HINT = {
    "fa": "نام دستیار «صدی» است.",
    "ar": "اسم المساعدة «صدي».",
    "en": "The assistant's name is Sedi.",
}

# Arabic-script LETTERS (+ vowel marks + ZWNJ) only: punctuation such as «،» (U+060C) must end a word, not continue it
_L = r"ء-غف-ٰٟپچژکگی‌"
_FA_NAME = r"سدی"
_FA_PRE = r"(?:سلام|درود|ای|هی|ببین|خب|راستی|مرسی|ممنون)"
_FA_POST = r"(?:جان|جانم|عزیز|عزیزم)"
_AR_NAME = r"سد[يی]"
_AR_PRE = r"(?:مرحبا|مرحباً|أهلا|اهلا|يا|هاي|شكرا|شكراً)"
_AR_POST = r"(?:عزيزتي|عزيزي|حبيبتي|حبيبي)"
_START = r"(?:^|[.!؟?،,;:\n]\s*)"

_FA_AFTER_PRE = re.compile(rf"(?P<pre>{_START}|(?<![{_L}]){_FA_PRE}[\s،,]+(?:و\s+)?)(?P<n>{_FA_NAME})(?![{_L}])")
_FA_BEFORE_POST = re.compile(rf"(?<![{_L}])(?P<n>{_FA_NAME})(?=[\s،,]*{_FA_POST}(?![{_L}]))")
_AR_AFTER_PRE = re.compile(rf"(?P<pre>{_START}|(?<![{_L}]){_AR_PRE}[\s،,]+)(?P<n>{_AR_NAME})(?![{_L}])")
_AR_BEFORE_POST = re.compile(rf"(?<![{_L}])(?P<n>{_AR_NAME})(?=[\s،,]*{_AR_POST}(?![{_L}]))")


def stt_hint(language: str) -> str:
    return _STT_HINT.get((language or "").lower(), "")


def fix_brand(text: str, language: str) -> str:
    lang = (language or "").lower()
    if not text:
        return text
    if lang == "fa":
        out = _FA_AFTER_PRE.sub(lambda m: m.group("pre") + "صدی", text)
        return _FA_BEFORE_POST.sub("صدی", out)
    if lang == "ar":
        out = _AR_AFTER_PRE.sub(lambda m: m.group("pre") + "صدي", text)
        return _AR_BEFORE_POST.sub("صدي", out)
    return text
