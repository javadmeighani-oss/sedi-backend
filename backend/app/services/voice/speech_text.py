# backend.app.services.voice.speech_text
"""R-184 am.1: text prepared for SPEECH — deterministic, idempotent, never changes meaning.

- markup, links and emoji are removed (nothing is read as «star star» or a long URL);
- digits (Persian / Arabic-Indic / Latin) are normalised; clock times and whole numbers up to 9999 become words (fa / en; ar: times and 0..99);
  a few dose units are spelled out (mg, ml, mcg);
- the text is cut into short sentence chunks for the reader and a hard length cap keeps cost bounded.
"""
from __future__ import annotations

import re
from typing import List, Tuple

from backend.app import sedi_copy

MAX_CHARS = 1500
CHUNK_CHARS = 380

# Only a trailing bibliography of neutral, standalone references is eligible.
# Free-form link labels may themselves contain instructions, dates or warnings.
_SOURCE_HEADINGS = {
    "fa": {"منابع", "منابع و پیوندها"},
    "ar": {"المصادر", "المراجع"},
    "en": {"sources", "references"},
}
_CITATION = re.compile(r"(?:[-*•] |\d{1,2}[.)] )?\[([^\[\]]{1,64})\]\(https?://[^\s()]+\)")
_NEUTRAL_LABEL = re.compile(
    r"(?:(?:منبع|مرجع|المصدر|المرجع|source|reference) (?:[0-9۰-۹٠-٩]{1,2}|اول|دوم|سوم|چهارم|پنجم)"
    r"|سازمان جهانی بهداشت|منظمة الصحة العالمية|World Health Organization|WHO|NHS|CDC|Mayo Clinic"
    r"|(?:[a-z0-9-]+\.)+[a-z]{2,12})", re.I | re.ASCII
)


def brief_reading(text: str, language: str) -> str:
    """Keep the entire answer. Replace an explicit reference list only if speech is shorter."""
    headings = _SOURCE_HEADINGS.get(language)
    if not headings or "\n" not in text or len(text) > 16000:
        return text
    lines = text.splitlines(keepends=True)
    count = 0
    for index in range(len(lines)-1, -1, -1):
        line = lines[index].strip()
        if not line:
            continue
        if line.strip("#* :").casefold() in headings:
            body = "".join(lines[:index]).rstrip()
            if count < 2 or not body or body[-1] not in ".!؟?":
                return text
            result = body + "\n" + sedi_copy.t("voice.brief.sources", language)
            short_length = len(prepare(result, language))
            if short_length <= MAX_CHARS and short_length < len(prepare(text, language)):
                return result
            return text
        match = _CITATION.fullmatch(line)
        if not match or not _NEUTRAL_LABEL.fullmatch(match[1]):
            return text
        count += 1
    return text

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_FA_ONES = ["صفر", "یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "نه", "ده", "یازده", "دوازده", "سیزده", "چهارده", "پانزده", "شانزده", "هفده", "هجده", "نوزده"]
_FA_TENS = ["", "", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود"]
_FA_HUNDREDS = ["", "صد", "دویست", "سیصد", "چهارصد", "پانصد", "ششصد", "هفتصد", "هشتصد", "نهصد"]

_EN_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
            "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

_AR_ONES = ["صفر", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة", "أحد عشر", "اثنا عشر", "ثلاثة عشر", "أربعة عشر",
            "خمسة عشر", "ستة عشر", "سبعة عشر", "ثمانية عشر", "تسعة عشر"]
_AR_TENS = ["", "", "عشرون", "ثلاثون", "أربعون", "خمسون", "ستون", "سبعون", "ثمانون", "تسعون"]


def fa_words(n: int) -> str:
    if n < 20:
        return _FA_ONES[n]
    if n < 100:
        t, o = divmod(n, 10)
        return _FA_TENS[t] + (" و " + _FA_ONES[o] if o else "")
    if n < 1000:
        h, r = divmod(n, 100)
        return _FA_HUNDREDS[h] + (" و " + fa_words(r) if r else "")
    k, r = divmod(n, 1000)
    head = "هزار" if k == 1 else fa_words(k) + " هزار"
    return head + (" و " + fa_words(r) if r else "")


def en_words(n: int) -> str:
    if n < 20:
        return _EN_ONES[n]
    if n < 100:
        t, o = divmod(n, 10)
        return _EN_TENS[t] + ("-" + _EN_ONES[o] if o else "")
    if n < 1000:
        h, r = divmod(n, 100)
        return _EN_ONES[h] + " hundred" + (" and " + en_words(r) if r else "")
    k, r = divmod(n, 1000)
    return en_words(k) + " thousand" + (" " + en_words(r) if r else "")


def ar_words(n: int):
    """Only 0..99 are spelled in Arabic (a wrong long form is worse than digits the reader already handles); None otherwise."""
    if n < 20:
        return _AR_ONES[n]
    if n < 100:
        t, o = divmod(n, 10)
        return (_AR_ONES[o] + " و" + _AR_TENS[t]) if o else _AR_TENS[t]
    return None


def _words(n: int, lang: str):
    if lang == "fa":
        return fa_words(n) if n < 10000 else None
    if lang == "ar":
        return ar_words(n)
    return en_words(n) if n < 10000 else None


_UNITS = {
    "fa": {"mg/dl": "میلی‌گرم بر دسی‌لیتر", "mg": "میلی‌گرم", "ml": "میلی‌لیتر", "mcg": "میکروگرم", "µg": "میکروگرم"},
    "ar": {"mg/dl": "ملغ لكل ديسيلتر", "mg": "ملغ", "ml": "مل", "mcg": "ميكروغرام", "µg": "ميكروغرام"},
    "en": {"mg/dl": "milligrams per deciliter", "mg": "milligrams", "ml": "milliliters", "mcg": "micrograms", "µg": "micrograms"},
}

_TIME = re.compile(r"(?<![\d:.])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
_NUM = re.compile(r"(?<![\d.,:/])(\d{1,4})(?![\d.,:/]|\d)")
_UNIT = re.compile(r"(\d+(?:\s*)?)(mg/dl|mg|ml|mcg|µg)(?![A-Za-z/])", re.I)
_LINK_MD = re.compile(r"\[([^\]]*)\]\((?:https?://|www\.)[^)]*\)")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF‍️]")
# Formatting only: emphasis stars / backticks, double underscores or tildes, heading hashes and blockquote carets at the START of a line.
# Comparison signs and approximation marks (> < ~ %) are MEANING in health text and are never stripped; they are spoken (see _OPS).
_MARK = re.compile(r"[*`]+|__+|~~+|(?m:^[ \t]*#{1,6}[ \t]+)|(?m:^[ \t]*>+[ \t]?)")
_BULLET = re.compile(r"(?m)^\s*(?:[-•–]|\d+[.)])\s+")
_OPS = {
    "fa": {">=": "حداقل", "≥": "حداقل", "<=": "حداکثر", "≤": "حداکثر", ">": "بیشتر از", "<": "کمتر از", "~": "حدود", "%": " درصد"},
    "ar": {">=": "على الأقل", "≥": "على الأقل", "<=": "على الأكثر", "≤": "على الأكثر", ">": "أكثر من", "<": "أقل من", "~": "حوالي", "%": " في المئة"},
    "en": {">=": "at least", "≥": "at least", "<=": "at most", "≤": "at most", ">": "greater than", "<": "less than", "~": "about", "%": " percent"},
}
_OP_SIGNS = re.compile(r">=|<=|≥|≤|>|<|~(?!~)")
_PERCENT = re.compile(r"(?<=\d)\s*[%٪]")


# Codex P2: «1:10» may be a dilution / mixing RATIO, not a clock time. A colon pair is spoken as a time only in a clearly clock context:
# the word right before it is a time cue («ساعت»، at …), or a day-part / am-pm follows, or the hour is 13..23 or written with a leading zero.
_CUE_BEFORE = {
    "ساعت", "تا", "از", "حدود", "قبل", "بعد", "نزدیک", "around", "at", "by", "until", "till", "from", "before", "after", "to",
    "الساعة", "الساعه", "في", "عند", "حوالي", "قبل", "بعد", "إلى",
}
_CUE_AFTER = {"صبح", "ظهر", "عصر", "شب", "بامداد", "بعدازظهر", "am", "pm", "a.m.", "p.m.", "ص", "م", "صباحا", "صباحاً", "مساء", "مساءً", "ظهرا"}
_TOKEN = re.compile(r"[^\s،,.;:!؟?()]+")


def _is_clock(m: "re.Match[str]") -> bool:
    hour = m.group(1)
    if len(hour) == 2 and hour.startswith("0") or int(hour) >= 13:
        return True
    before = _TOKEN.findall(m.string[: m.start()])
    after = _TOKEN.findall(m.string[m.end(): m.end() + 24])
    return bool((before and before[-1].lower() in _CUE_BEFORE) or (after and after[0].lower() in _CUE_AFTER))


def _time_words(h: int, m: int, lang: str) -> str:
    hw = _words(h, lang)
    if hw is None:
        return f"{h}:{m:02d}"
    if m == 0:
        return hw
    mw = _words(m, lang)
    if mw is None:
        return f"{h}:{m:02d}"
    if lang == "fa":
        return f"{hw} و {mw} دقیقه"
    if lang == "ar":
        return f"{hw} و{mw} دقيقة"
    return f"{hw} {mw}" if m >= 10 else f"{hw} oh {mw}"


def clean(text: str) -> str:
    t = _LINK_MD.sub(r"\1", text or "")
    t = _URL.sub("", t)
    t = _EMOJI.sub("", t)
    t = _BULLET.sub("", t)
    t = _MARK.sub("", t)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", t)).strip()


def prepare(text: str, lang: str) -> str:
    """Clean text with digits, times and small numbers spelled for the language; idempotent."""
    lang = lang if lang in ("fa", "ar", "en") else "en"
    t = clean(text).translate(_DIGITS)
    t = _OP_SIGNS.sub(lambda m: " " + _OPS[lang][m.group(0)] + " ", t)
    t = _PERCENT.sub(_OPS[lang]["%"], t)
    t = re.sub(r"[ \t]{2,}", " ", t).strip()
    t = _UNIT.sub(lambda m: m.group(1).strip() + " " + _UNITS[lang][m.group(2).lower()], t)
    t = _TIME.sub(lambda m: _time_words(int(m.group(1)), int(m.group(2)), lang) if _is_clock(m) else m.group(0), t)

    def num(m: "re.Match[str]") -> str:
        w = _words(int(m.group(1)), lang)
        return w if w is not None else m.group(1)

    return _NUM.sub(num, t)


_SENT_END = re.compile(r"(?<=[.!?؟…])\s+|\n+")


def chunks(text: str, limit: int = CHUNK_CHARS) -> Tuple[List[str], bool]:
    """Sentence-aligned chunks of at most ``limit`` characters; the whole text is capped at MAX_CHARS (second value = it was cut)."""
    t = (text or "").strip()
    truncated = False
    if len(t) > MAX_CHARS:
        cut = t[:MAX_CHARS]
        last = max(cut.rfind(c) for c in ".!?؟…\n")
        t = (cut[: last + 1] if last > MAX_CHARS // 2 else cut).strip()
        truncated = True
    out: List[str] = []
    cur = ""
    for sent in (s.strip() for s in _SENT_END.split(t) if s and s.strip()):
        while len(sent) > limit:  # a very long sentence is cut at a space
            cutpos = sent.rfind(" ", 0, limit)
            cutpos = cutpos if cutpos > limit // 2 else limit
            piece, sent = sent[:cutpos].strip(), sent[cutpos:].strip()
            if cur:
                out.append(cur)
                cur = ""
            out.append(piece)
        if cur and len(cur) + 1 + len(sent) > limit:
            out.append(cur)
            cur = sent
        else:
            cur = (cur + " " + sent).strip()
    if cur:
        out.append(cur)
    return out, truncated
