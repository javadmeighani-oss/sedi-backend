"""R-164: understanding an answer by its MEANING, not by one keyword (fa / ar / en).

One small owner for the questions every I8 interview asks again and again - «yes or no?», «nothing / none?», «what is the aim?» - so that a natural
sentence («ذخیره کن», «همین خوبه», «مشکل خاصی ندارم», «نیازی نیست», «سرحال بشم») is read the way a person reads it. The words are matched as WHOLE words
(a substring such as «نه» inside «صبحانه» is never a «no»); a negation anywhere in the clause turns an affirmative verb into a refusal («ذخیره نکن»).
Pure functions, no I/O: callers decide what to do with an unknown answer (they ask again, once)."""
from __future__ import annotations

import re
from typing import Optional

_ZW = "‌"
_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "أ": "ا", "إ": "ا", "آ": "ا", "ؤ": "و", "ئ": "ی", _ZW: " ", "ـ": "", "؟": "?", "،": ",", "؛": ";",
                       "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4", "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
                       "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4", "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9"})
_DIAC = re.compile("[ً-ٰٟ]")
_TOKEN = re.compile(r"[\w']+", re.UNICODE)


def norm(text: object) -> str:
    """Lower-case, Persian / Arabic letters unified, half-spaces to spaces, diacritics dropped, apostrophes kept («don't»)."""
    t = str(text or "").lower().translate(_FOLD)
    t = _DIAC.sub("", t).replace("’", "'")
    return " ".join(t.split())


def tokens(text: object) -> list:
    return _TOKEN.findall(norm(text))


def _f(p: str) -> str:
    """The word lists / patterns below are written the way people write; they are compared in the folded spelling (آ -> ا, ي -> ی, ...)."""
    return p.translate(_FOLD)


def _fs(words) -> frozenset:
    return frozenset(_f(w) for w in words)


# A refusal: whole words only. «نمیخوام» / «نمی خواهم» are normalised to the same tokens by `_glue`.
_NO_WORDS = _fs({"نه", "نخیر", "خیر", "نمیخواهم", "نمیخوام", "نخواهم", "نمیخواد", "نمیخوایم", "لازم نیست", "ولش", "بیخیال", "نکن", "نکنم", "نکنید", "نشه", "نباشه",
                       "no", "nope", "nah", "never", "dont", "don't", "cancel", "لا", "كلا", "ابدا", "مش", "مو"})
_NO_PHRASES = tuple(_f(x) for x in (r"\bلازم نیست\b", r"\bنیازی نیست\b", r"\bنمی ?خواهم\b", r"\bنمی ?خوام\b", r"\bنمی ?خواد\b", r"\bنه ممنون\b", r"\bفعلا نه\b", r"\bnot now\b", r"\bno thanks\b",
               r"\bno need\b", r"\bdon'?t (?:want|need|save|do)\b", r"\bnot (?:really|interested)\b", r"\bلا (?:اريد|أريد|اود|أود|داعي)\b", r"\bلا حاجه\b", r"\bلا داعي\b",
               r"\bنمی ?کنم\b", r"\bنمی ?شه\b", r"\bنمی ?تونم\b", r"\bنمی ?توانم\b"))
# An agreement: whole words / phrases, including the imperatives people use to say «yes, do it».
_YES_WORDS = _fs({"بله", "بلی", "اره", "ارع", "آره", "باشه", "باش", "اوکی", "اکی", "okay", "ok", "okey", "موافقم", "موافق", "درسته", "صحیحه", "حتما", "قبوله", "عالیه", "تایید", "تاییده",
                        "ایول", "دمت", "مرسی", "yes", "yeah", "yep", "yup", "sure", "agreed", "confirm", "fine", "great", "perfect", "please", "نعم", "اجل", "طيب", "تمام", "موافقه", "حسنا", "بالتاكيد",
                        "ذخیره", "ثبت", "ثبتش", "بساز", "بده", "بذار", "بزن", "بنویس", "بگذار", "بگذارش", "انجام", "شروع", "بفرست", "save", "do", "go", "proceed", "continue", "add"})
_YES_PHRASES = tuple(_f(x) for x in (r"\bهمین خوبه\b", r"\bهمین باشه\b", r"\bهمین درسته\b", r"\bهمین کافیه\b", r"\bهمینو\b", r"\bخوبه\b", r"\bخوب میشه\b", r"\bاشکالی نداره\b", r"\bمشکلی نیست\b", r"\bدوست دارم\b",
                r"\bمیخوام\b", r"\bمی ?خواهم\b", r"\bاره دیگه\b", r"\bsounds good\b", r"\bgo ahead\b", r"\bi (?:do|want|would|will)\b", r"\bplease do\b", r"\bthat'?s fine\b", r"\bلطفا\b",
                r"\bاريد\b", r"\bاود\b", r"\bيعجبني\b", r"\bاكيد\b"))
_NEG_OF_YES = re.compile(r"(?:نکن|نکنم|نکنید|نمی ?خواهم|نمی ?خوام|نخواهم|\bdon'?t\b|\bdo not\b|\bnot\b|\bno\b|\blater\b|بعدا)")


def _glue(t: str) -> str:
    """«نمی خواهم» -> «نمی ‌خواهم» spelled either way becomes one token form."""
    return re.sub(r"\bنمی ", "نمی", t)


def yes_no(text: object, *, topic: Optional[re.Pattern] = None) -> Optional[bool]:
    """True = agreement, False = refusal, None = not an answer to a yes/no question. ``topic`` (a compiled regex over the normalised text) names the thing that was
    offered: saying the thing itself («صبحانه خوب و مقوی», «a good breakfast») without a refusal is an agreement."""
    t = _glue(norm(text))
    if not t:
        return None
    # a very long message is a statement, not an answer: the caller keeps reading it for facts
    if len(t) > 90 and not topic:
        return None
    toks = set(tokens(t))
    refused = bool(toks & _NO_WORDS) or any(re.search(p, t) for p in _NO_PHRASES)
    agreed = bool(toks & _YES_WORDS) or any(re.search(p, t) for p in _YES_PHRASES)
    if refused:
        # «نه، بله» is a refusal only when the refusal comes first; «بله، نمی‌خواهم دیگه» also refuses. A refusal word with an affirmative verb = still a refusal.
        return False
    if agreed:
        return False if _NEG_OF_YES.search(t) else True
    if topic is not None and topic.search(t) and not _NEG_OF_YES.search(t):
        return True
    return None


# «nothing / none»: no problem, no limit, no pain, nothing special - the answer to «anything I should know?».
_NOTHING_WORDS = _fs({"ندارم", "ندارد", "نداریم", "نیست", "نبود", "نیستم", "هیچی", "هیچ", "هیچکدام", "هیچوقت", "بدون", "نه", "خیر", "none", "nothing", "nope", "no", "without", "nil",
                            "لا", "لايوجد", "بلا", "ماعندي", "ما", "مافي"})
_FINE_PHRASES = tuple(_f(x) for x in (r"\bخوبم\b", r"\bسالمم\b", r"\bسالم هستم\b", r"\bعالیم\b", r"\bمشکلی ندارم\b", r"\bاوکیم\b", r"\bi'?m fine\b", r"\bi am fine\b", r"\ball good\b", r"\bnothing special\b",
                 r"\bno problem\b", r"\bnone\b", r"\bnothing\b", r"\bلا شيء\b", r"\bلا يوجد\b", r"\bما عندي\b", r"\bبخير\b", r"\bسليم\b", r"\bلا مشاكل\b", r"\bنیازی نیست\b", r"\bلازم نیست\b",
                 r"\bچیزی نیست\b", r"\bمورد خاصی ندارم\b", r"\bخاصی ندارم\b", r"\bمحدودیتی ندارم\b", r"\bهیچ مشکلی\b"))
_PROBLEM_NOUNS = _f(r"(?:مشکل|محدودیت|درد|اسیب|بیماری|عارضه|چیز|مورد|سابقه|حساسیت|problem|issue|limit|restriction|pain|injur|condition|ألم|مشكله|اصابه|مرض)")


def nothing(text: object) -> bool:
    """True when the answer means «none / no problem / nothing special» («مشکل خاصی ندارم», «نیازی نیست», «هیچی», «I'm fine», «لا يوجد»)."""
    t = norm(text)
    if not t:
        return False
    if any(re.search(p, t) for p in _FINE_PHRASES):
        return True
    toks = tokens(t)
    if not (set(toks) & _NOTHING_WORDS):
        return False
    # a negation next to a problem noun («مشکل خاصی ندارم», «no restrictions», «درد ندارم») or a bare short refusal («ندارم», «نه»)
    if re.search(_PROBLEM_NOUNS + r"[^,.;?]{0,25}(?:ندارم|نداره|ندارد|نیست|نبود|no\b|none\b)", t):
        return True
    if re.search(r"(?:ندارم|نداره|ندارد|نیست|هیچ|بدون|\bno\b|\bnot any\b|\bwithout\b|\bnone\b)[^,.;?]{0,25}" + _PROBLEM_NOUNS, t):
        return True
    return len(toks) <= 3


# the aim of an exercise programme, read by meaning: well-being / energy / feeling better = fitness; the explicit aims keep priority in the caller.
_WELLBEING = re.compile(_f(r"(?:سرحال|شاداب|پر ?انرژی|انرژی|نشاط|سر ?زنده|حال(?: خوب| بهتر| و هوا)|خستگی|خسته نباشم|کمتر خسته|خوش ?اندام|خوش ?فرم|فرم بگیرم|فرم خوب|اماده ?گی|تحرک|"
                        r"فعال (?:باشم|بشم|بمانم|بمونم)|بی ?حرکت|تنبل|سلامت|سالم (?:بمانم|بمونم|باشم|بشم)|استرس|اضطراب|ارامش|اروم|خوب ?خوابیدن|خواب خوب|کمردرد نگیرم|گرفتگی|"
                        r"\benerg|\bfeel (?:better|good|great|fresh|alive)|\bfresh\b|\bactive\b|\bmood\b|\bstress|\bhealthy\b|\bwell-?being\b|\bstay fit\b|\bshape\b|\btone\b|"
                        r"نشاط|نشيط|طاقه|طاقة|حيويه|حيوية|مزاج|راحه|صحه|لياقه)"))


def wellbeing_aim(text: object) -> bool:
    return bool(_WELLBEING.search(norm(text)))


def looks_like_command(text: object) -> bool:
    """«ذخیره کن», «باشه», «همین خوبه»: an answer to a yes/no question, never a name the user chose."""
    return yes_no(text) is not None


# R-171 P3a/W1 (Codex P2, PR 288): a sentence about ANOTHER person («my father's knee is 9/10», «مادرم …») is not a fact about the user. One owner, every relative.
OTHER_PERSON = re.compile(_f(
    r"(?<!\w)(?:مادرم|مادر من|مادربزرگ\w*|پدرم|پدر من|پدربزرگ\w*|پسرم|دخترم|برادرم|خواهرم|شوهرم|همسرم|زنم|دوستم|همکارم|عمه ?ام|عموی\w*|خاله ?ام|دایی ?ام|نوه ?ام|"
    r"(?:مادر|پدر|همسر|برادر|خواهر|دوست|همکار)ش|بیمارم|"
    r"my (?:mother|mom|mum|father|dad|sister|brother|wife|husband|friend|daughter|son|aunt|uncle|grandmother|grandfather|grandma|grandpa|colleague|partner|patient|neighbou?r)|"
    r"(?:his|her) (?:\w+ ){0,2}(?:pain|knee|back|neck|shoulder)|"
    r"امی|اختی|اخی|ابنی|زوجی|زوجتی|صدیقتی|ابنتی|جدتی|والدی|والدتی)(?!\w)"), re.I)


# Arabic relatives are tested on the RAW text (Arabic yeh): folded they would collide with Persian words («أبي» -> «ابی» = «آبی», blue; «جدي» -> «جدی», serious).
_ARABIC_RELATIVES = re.compile(r"(?<!\w)(?:أبي|والدي|والدتي|أخي|أختي|ابني|ابنتي|زوجي|زوجتي|جدي|جدتي|عمي|خالي|أمي|صديقي|صديقتي)(?!\w)")


def mentions_other_person(text: object) -> bool:
    return bool(OTHER_PERSON.search(norm(text)) or _ARABIC_RELATIVES.search(str(text or "")))
