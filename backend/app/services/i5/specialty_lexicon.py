"""J3-a (R-094/R-089, D-405): ONE specialty lexicon for provider requests, in Persian, English and Arabic.

The user can name a kind of doctor in many words: «نورولوژی», «کاردیولوژیست», "heart doctor", "pediatrician", «طبيب قلب».
This module turns any of them into ONE canonical Persian specialty name (the names the triage layer and the booking sites use), and
reads two request qualifiers («شبانه‌روزی» = 24 h, «رضایت بالا» = high rating). Deterministic, no model, no network, never raises.

``find_specialty(text)`` -> canonical name or None;  ``governed_stem(name)`` -> the substring the legacy governed directory matched
before (kept so the old rows still match until the old list is retired, R-093 / J7);  ``has_practitioner_word(text)`` -> the text
names a practitioner by a specialty word («کاردیولوژیست», "pediatrician") even without «دکتر»;  ``qualifiers(text)``.
"""
from __future__ import annotations

import re
from typing import NamedTuple, Optional

_MARKS = re.compile("[ً-ٰٟـ‏‎]")
_FOLD = (("ي", "ی"), ("ى", "ی"), ("ك", "ک"), ("ة", "ه"), ("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ؤ", "و"), ("ئ", "ی"))


def fold(text: str) -> str:
    out = (text or "").lower().replace("‌", " ").replace("-", " ")
    for a, b in _FOLD:
        out = out.replace(a, b)
    return re.sub(r"\s+", " ", _MARKS.sub("", out)).strip()


# Arabic-script LETTERS only: punctuation such as «،» «؟» is a word boundary (Codex P2, PR 189).
_LETTERS = "ء-غف-يٮ-ۓەۮۯۺ-ۼ"


class Specialty(NamedTuple):
    canonical: str          # Persian name used everywhere (triage, requests, booking-site queries)
    stem: str               # what the legacy governed directory matched on
    aliases: tuple          # fa / en / ar words for the field
    persons: tuple = ()     # words that name the PRACTITIONER by themselves (no «دکتر» needed)


_SPECIALTIES: tuple[Specialty, ...] = (
    Specialty("قلب", "قلب", ("قلب", "قلب و عروق", "کاردیولوژی", "cardiology", "heart", "امراض القلب", "طب القلب"),
              ("کاردیولوژیست", "cardiologist", "اخصائی قلب", "طبیب قلب")),
    Specialty("مغز و اعصاب", "اعصاب", ("مغز و اعصاب", "اعصاب", "نورولوژی", "neurology", "brain", "الجهاز العصبی", "مخ و اعصاب", "امراض الاعصاب"),
              ("نورولوژیست", "neurologist", "جراح مغز")),
    Specialty("دندانپزشکی", "دندان", ("دندانپزشک", "دندان پزشک", "دندانپزشکی", "دندان", "dentist", "dental", "dentistry", "اسنان", "طب الاسنان"),
              ("dentist", "طبیب اسنان", "دندانپزشک", "دندان پزشک")),
    Specialty("اورولوژی", "اورولوژی", ("اورولوژی", "ارولوژی", "کلیه و مجاری ادرار", "مجاری ادراری", "urology", "المسالک البولیه", "جراحه المسالک"),
              ("اورولوژیست", "ارولوژیست", "urologist")),
    Specialty("اطفال", "اطفال", ("اطفال", "کودکان", "پزشک کودک", "کودک", "pediatrics", "paediatrics", "pediatric", "paediatric", "طب الاطفال", "اطفال"),
              ("pediatrician", "paediatrician", "طبیب اطفال", "متخصص کودکان")),
    Specialty("زنان", "زنان", ("زنان", "زایمان", "زنان و زایمان", "gynecology", "gynaecology", "obstetrics", "النساء", "امراض النساء", "نسائیه", "نسائی"),
              ("gynecologist", "gynaecologist", "obstetrician", "طبیب نسائی", "طبیبه نسائیه")),
    Specialty("پوست", "پوست", ("پوست", "پوست و مو", "درماتولوژی", "dermatology", "skin", "جلدیه", "امراض جلدیه", "جلد",
                "دکتر مو", "متخصص مو"),
              ("dermatologist", "درماتولوژیست", "طبیب جلدیه")),
    Specialty("ارتوپدی", "ارتوپد", ("ارتوپدی", "ارتوپد", "orthopedics", "orthopaedics", "orthopedic", "orthopaedic", "bone", "عظام", "جراحه عظام"),
              ("orthopedist", "orthopaedist", "طبیب عظام")),
    Specialty("گوارش", "گوارش", ("گوارش", "معده", "گاستروانترولوژی", "gastroenterology", "gastro", "الجهاز الهضمی", "معده"),
              ("gastroenterologist", "گاستروانترولوژیست")),
    Specialty("چشم", "چشم", ("چشم", "چشم پزشکی", "چشم پزشک", "افتالمولوژی", "ophthalmology", "eye", "عیون", "طب العیون"),
              ("ophthalmologist", "optometrist", "چشم پزشک", "طبیب عیون")),
    Specialty("گوش و حلق و بینی", "گوش و حلق و بینی", ("گوش و حلق و بینی", "گوش و حلق", "گوش حلق و بینی", "گوش حلق بینی", "ای ان تی", "ent", "otolaryngology", "انف و اذن و حنجره"),
              ("otolaryngologist", "ent doctor", "ent specialist")),
    Specialty("روانپزشکی", "روان", ("روانپزشکی", "اعصاب و روان", "روان پزشکی", "روانپزشک", "روان پزشک", "psychiatry", "الطب النفسی", "طب نفسی"),
              ("psychiatrist", "طبیب نفسی", "روانپزشک", "روان پزشک")),
    Specialty("روان‌شناسی", "روان", ("روان شناس", "روانشناسی", "روان شناسی", "مشاوره", "psychology", "counselling", "counseling", "علم النفس", "ارشاد نفسی"),
              ("psychologist", "therapist", "counselor", "counsellor", "روانشناس", "روان شناس", "اخصائی نفسی")),
    Specialty("غدد", "غدد", ("غدد", "دیابت", "تیروئید", "اندوکرینولوژی", "endocrinology", "diabetes", "thyroid", "الغدد الصماء", "غدد صماء"),
              ("endocrinologist", "اندوکرینولوژیست")),
    Specialty("ریه", "ریه", ("ریه", "تنفس", "پولمونولوژی", "pulmonology", "lung", "lungs", "الصدریه", "امراض الصدر", "الرئه"),
              ("pulmonologist", "پولمونولوژیست")),
    Specialty("کلیه", "کلیه", ("نفرولوژی", "کلیه", "nephrology", "kidney", "الکلی", "امراض الکلی"),
              ("nephrologist", "نفرولوژیست")),
    Specialty("داخلی", "داخلی", ("داخلی", "internal medicine", "الباطنیه", "باطنیه", "طب باطنی"),
              ("internist", "اخصائی باطنیه")),
    Specialty("انکولوژی", "سرطان", ("سرطان", "آنکولوژی", "انکولوژی", "oncology", "cancer", "الاورام", "اورام"),
              ("oncologist", "انکولوژیست", "آنکولوژیست")),
    Specialty("پزشک عمومی", "پزشک عمومی", ("پزشک عمومی", "دکتر عمومی", "general practitioner", "general physician", "family doctor", "طبیب عمومی", "طبیب عام", "الطبیب العام"),
              ("general practitioner", "gp", "طبیب عمومی", "طبیب عام")),
    Specialty("جراحی عمومی", "جراحی", ("جراحی عمومی", "جراح عمومی", "جراحی", "general surgery", "surgery", "الجراحه العامه", "جراحه عامه"),
              ("surgeon", "جراح", "جراح عمومی")),
    Specialty("فیزیوتراپی", "فیزیوتراپی", ("فیزیوتراپی", "طب فیزیکی", "physiotherapy", "physical therapy", "العلاج الطبیعی", "علاج طبیعی"),
              ("physiotherapist", "فیزیوتراپیست", "physical therapist")),
    Specialty("تغذیه", "تغذیه", ("تغذیه", "رژیم درمانی", "nutrition", "dietetics", "diet", "التغذیه"),
              ("nutritionist", "dietitian", "dietician", "متخصص تغذیه", "اخصائی تغذیه")),
)


def _compile(words: tuple) -> Optional[re.Pattern]:
    folded = sorted({fold(w) for w in words if w}, key=len, reverse=True)
    if not folded:
        return None
    body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in folded)
    return re.compile(r"(?<![a-z" + _LETTERS + r"])(?:" + body + r")(?![a-z" + _LETTERS + r"])")


_GENERIC = frozenset({"جراحی عمومی"})

_ALIAS_RX = [(sp, _compile(sp.aliases + sp.persons)) for sp in _SPECIALTIES]
_PERSON_RX_BY = [(sp, _compile(sp.persons)) for sp in _SPECIALTIES]
_PERSON_RX = _compile(tuple(w for sp in _SPECIALTIES for w in sp.persons))
_BY_NAME = {sp.canonical: sp for sp in _SPECIALTIES}


class Service(NamedTuple):
    """R-122 am.1: a non-medical health / wellness / beauty service, found like a provider (online search, five per introduction)."""
    canonical: str   # Persian name used in replies and in the stored introduction
    field: str       # profile key: journey.interview.{field} / journey.care.{field} (one profile table in the copy catalog)
    aliases: tuple   # fa / ar / en words
    query: str       # how such places are named in a web search («استخر و آموزش شنا در تهرانپارس»)
    intake: bool = True  # ask the field's questions before the search (a shop needs none)


_SERVICES: tuple[Service, ...] = (
    Service("استخر و آموزش شنا", "swim", ("استخر", "شنا", "مربی شنا", "کلاس شنا", "آموزش شنا", "swimming", "swim", "swimming pool", "pool",
                                          "مسبح", "سباحة", "السباحة", "مدرب سباحة"), "استخر و آموزش شنا"),
    Service("باشگاه ورزشی", "gym", ("باشگاه ورزشی", "باشگاه بدنسازی", "بدنسازی", "باشگاه", "فیتنس", "جیم", "gym", "fitness club", "fitness center",
                                    "نادي رياضي", "صالة رياضية", "صالة الألعاب الرياضية"), "باشگاه ورزشی"),
    Service("کلاس یوگا و پیلاتس", "yoga", ("یوگا", "پیلاتس", "کلاس یوگا", "مربی یوگا", "yoga", "pilates", "يوغا", "بيلاتس"), "کلاس یوگا و پیلاتس"),
    Service("مربی ورزشی", "trainer", ("مربی ورزش", "مربی ورزشی", "مربی بدنسازی", "مربی شخصی", "مربی خصوصی", "personal trainer", "fitness trainer",
                                     "sport coach", "مدرب رياضي", "مدرب شخصي"), "مربی ورزشی خصوصی"),
    Service("آب‌درمانی", "hydro", ("آب درمانی", "آبدرمانی", "هیدروتراپی", "استخر آب گرم", "جکوزی", "سونا", "اسپا", "hydrotherapy", "spa", "sauna",
                                  "العلاج المائي", "علاج مائي", "سبا", "ساونا"), "مرکز آب‌درمانی"),
    Service("ماساژ", "massage", ("ماساژ", "ماساژ درمانی", "ماساژدرمانی", "ماساژور", "massage", "masseur", "massage therapist", "تدليك", "مساج"),
            "مرکز ماساژ"),
    Service("مربی تغذیه", "nutrition_coach", ("مربی تغذیه", "مربی رژیم", "مشاور رژیم", "nutrition coach", "diet coach", "مدرب تغذية"),
            "مربی و مشاور تغذیه"),
    Service("سالن زیبایی و آرایشگاه", "beauty", ("سالن زیبایی", "آرایشگاه", "آرایشگاه زنانه", "آرایشگاه مردانه", "سالن آرایش", "آرایشگر", "میکاپ",
                                                "کاشت ناخن", "کاشت مژه", "اصلاح مو", "پیرایش", "beauty salon", "hair salon", "barber", "barbershop",
                                                "nail salon", "صالون تجميل", "صالون", "حلاق", "كوافير"), "سالن زیبایی و آرایشگاه"),
    Service("فروشگاه لوازم آرایشی و بهداشتی", "cosmetics_shop", ("لوازم آرایشی", "آرایشی بهداشتی", "آرایشی و بهداشتی", "فروشگاه آرایشی",
                                                               "محصولات آرایشی", "cosmetics", "cosmetics store", "cosmetic store", "beauty shop",
                                                               "beauty store", "مستحضرات تجميل", "مستحضرات التجميل"),
            "فروشگاه لوازم آرایشی و بهداشتی", False),
    Service("فروشگاه تجهیزات پزشکی", "health_shop", ("تجهیزات پزشکی", "لوازم پزشکی", "لوازم مراقبت سلامت", "فروشگاه سلامت", "medical supply",
                                                    "medical supplies", "medical equipment", "health store", "مستلزمات طبية", "معدات طبية"),
            "فروشگاه تجهیزات پزشکی", False),
)
SERVICE_FIELDS = frozenset(sv.field for sv in _SERVICES)
_SERVICE_RX = [(sv, _compile(sv.aliases)) for sv in _SERVICES]
_SERVICE_BY_NAME = {sv.canonical: sv for sv in _SERVICES}
_DOCTOR_WORD = re.compile(r"(?<![a-z" + _LETTERS + r"])(?:دکتر|پزشک|متخصص|doctor|physician|specialist|طبیب|دکتور)(?![a-z" + _LETTERS + r"])")
# the field profile of each specialty (one table; the copy catalog holds the interview / care / urgent line per field)
_FIELD_BY_SPECIALTY = {"قلب": "chest", "دندانپزشکی": "dental", "چشم": "eye", "پوست": "skin", "ارتوپدی": "msk", "فیزیوتراپی": "msk",
                       "روانپزشکی": "mind", "روان‌شناسی": "mind", "زنان": "women", "اطفال": "child", "گوش و حلق و بینی": "ent",
                       "تغذیه": "nutrition"}


def find_service(text: str) -> Optional[Service]:
    """The non-medical service named in ``text`` (the longest word wins), or None. A doctor request («متخصص تغذیه», «دکتر پوست») and
    physiotherapy (a clinic request, R-119) stay with the doctors. Never raises."""
    try:
        t = fold(text)
        best: tuple[int, Optional[Service], str] = (0, None, "")
        for sv, rx in _SERVICE_RX:
            if rx is None:
                continue
            for m in rx.finditer(t):
                if len(m.group(0)) > best[0]:
                    best = (len(m.group(0)), sv, m.group(0))
        if best[1] is None:
            return None
        spec = find_specialty(text)
        doctor_named = bool(_DOCTOR_WORD.search(t)) or has_practitioner_word(text)  # «دندانپزشک نزدیک استخر»: the pool is a landmark (Codex P2, PR 233)
        if spec == "فیزیوتراپی" or (spec and doctor_named and find_specialty(best[2]) != spec):
            return None
        return best[1]
    except Exception:  # noqa: BLE001
        return None


def service_named(canonical: Optional[str]) -> Optional[Service]:
    return _SERVICE_BY_NAME.get(canonical or "")


def field_of(text: str) -> str:
    """The profile key of a request: a service field, a specialty field, or "" (the caller decides chest / generic)."""
    sv = find_service(text)
    if sv is not None:
        return sv.field
    return _FIELD_BY_SPECIALTY.get(find_specialty(text) or "", "")


def is_bare_field_word(text: str) -> bool:
    """«دندانپزشک», «متخصص قلب», "a dentist": only the field's name (and filler) - not an explanation of what happened."""
    t = fold(text)
    if not t or len(t) > 40:
        return False
    named = find_specialty(text) or (find_service(text).canonical if find_service(text) else None)
    if not named:
        return False
    rest = t
    for _sp, rx in _ALIAS_RX + [(None, r) for _s, r in _SERVICE_RX]:
        if rx is not None:
            rest = rx.sub(" ", rest)
    rest = _DOCTOR_WORD.sub(" ", rest)
    words = [w for w in re.findall(r"[a-z" + _LETTERS + r"]+", rest) if w not in _BARE_FILLER]
    return not words


_BARE_FILLER = frozenset(fold(w) for w in "یه یک برای پیش رفتن بروم برم می خوام میخوام میخواهم خوب یک a an the to see go i want need for a good please لطفا".split())


def find_specialty(text: str) -> Optional[str]:
    """The canonical Persian specialty named in ``text`` (the LONGEST matching word wins), or None. Never raises."""
    try:
        t = fold(text)
        # A generic practitioner word («surgeon») never overrides an explicitly named specialty («eye surgeon» -> چشم): Codex P2.
        # An explicitly requested PRACTITIONER («dentist») beats condition words elsewhere in the message («with diabetes»): Codex P2.
        best_person: tuple[int, Optional[str]] = (0, None)
        for sp, prx in _PERSON_RX_BY:
            if prx is None or sp.canonical in _GENERIC:
                continue
            for m in prx.finditer(t):
                if len(m.group(0)) > best_person[0]:
                    best_person = (len(m.group(0)), sp.canonical)
        if best_person[1]:
            return best_person[1]
        for generic in (False, True):
            best: tuple[int, Optional[str]] = (0, None)
            for sp, rx in _ALIAS_RX:
                if rx is None or (sp.canonical in _GENERIC) != generic:
                    continue
                for m in rx.finditer(t):
                    if len(m.group(0)) > best[0]:
                        best = (len(m.group(0)), sp.canonical)
            if best[1]:
                return best[1]
        # a hair COMPLAINT («ریزش مو») names a field only when no specialty was named: «متخصص غدد برای ریزش مو» is endocrinology
        if _HAIR_COMPLAINT.search(t):
            return "پوست"
        return None
    except Exception:  # noqa: BLE001
        return None


_HAIR_COMPLAINT = re.compile(
    r"(?:ریزش|تساقط) ?(?:موی?|الشعر)|طاسی|(?<![\w])hair ?(?:loss|fall)(?![\w])|(?<![\w])alopecia(?![\w])|موهام.{0,12}(?:می ?ریزه|میریزه)"
)


_PUNCT = re.compile(r"[،,.;:/|()\-–]+")


def named_specialties(text: object) -> set:
    """Every specialty a text names, WITHOUT double counting: matches are taken longest first and a shorter word that sits inside an
    already-taken longer one is ignored («اعصاب و روان» is psychiatry, not also neurology). A generic practitioner word («جراح») counts only
    when no specialty is named. «متخصص داخلی، فوق تخصص غدد» names both internal medicine and endocrinology."""
    t = fold(str(text or ""))
    found = []
    for sp, rx in _ALIAS_RX:
        if rx is None:
            continue
        for m in rx.finditer(t):
            found.append((m.end() - m.start(), m.start(), m.end(), sp.canonical))
    found.sort(key=lambda x: (-x[0], x[1]))
    taken: list = []
    names: set = set()
    for length, start, end, canonical in found:
        if any(start < e and end > s0 for s0, e in taken):
            continue
        taken.append((start, end))
        names.add(canonical)
    if len(names) > 1 or (names and not names <= _GENERIC):
        names -= _GENERIC
    return names


def is_known(canonical: Optional[str]) -> bool:
    """True when ``canonical`` is one of the lexicon's canonical specialty / service names."""
    return (canonical or "") in _BY_NAME


def result_matches_specialty(canonical: Optional[str], *texts: object) -> bool:
    """R-114 am.1: a search RESULT is that specialty when the specialties its OWN text names include it. The texts are judged in order (the
    result's specialty field first, then its name) and the FIRST one that names any specialty decides - a neurosurgeon is not a general
    surgeon, a psychiatrist is not a neurologist, a psychologist is not a psychiatrist, «dentist» is not ENT, while a doctor who lists a base
    specialty AND a subspecialty («داخلی، فوق تخصص غدد») matches both (Codex P2, PR 213). No specialty named anywhere = no evidence = False;
    an unknown label has no vocabulary to judge by, so it never filters (True)."""
    try:
        if (canonical or "") not in _BY_NAME:
            return True
        for text in texts:
            names = named_specialties(_PUNCT.sub(" ", str(text or "")))  # «گوش، حلق و بینی» == «گوش حلق و بینی»
            if names:
                return canonical in names
        return False
    except Exception:  # noqa: BLE001
        return True


def governed_stem(name: Optional[str]) -> Optional[str]:
    """What the legacy governed directory matched on for this canonical name (unknown names pass through unchanged)."""
    if not name:
        return name
    sp = _BY_NAME.get(name)
    return sp.stem if sp else name


def has_practitioner_word(text: str) -> bool:
    """«کاردیولوژیست», "pediatrician", «طبيب قلب»: a practitioner named by the specialty word itself."""
    try:
        return bool(_PERSON_RX and _PERSON_RX.search(fold(text)))
    except Exception:  # noqa: BLE001
        return False


_HOURS_24 = re.compile(fold(r"شبانه ?روزی|۲۴ ?ساعته|24 ?ساعته|24 ?hours?|24 ?/ ?7|24h|round the clock|open all night|على مدار الساعة|علی مدار الساعه|24 ساعه"))
_HIGH_RATING = re.compile(fold(
    r"رضایت (?:بالا|زیاد|بیماران)|امتیاز بالا|خوش نام|محبوب|پر ?مراجعه|ممتاز|highly rated|best rated|top rated|well reviewed|high rating|"
    r"تقییم عالی|الاعلى تقییما|الافضل تقییما"))


_URGENT = re.compile(fold(r"فوری|هر ?چه زودتر|زودتر ممکن|urgent|as soon as possible|asap|عاجل|بأسرع وقت|باسرع وقت"))


# R-120 am.2: «فقط همین محله / فقط نزدیک خانه» - only the user's own neighbourhood, no farther doctor
_ONLY_AREA = re.compile(
    r"فقط\s*(?:در|تو|توی)?\s*(?:همین\s*|خود\s*)?(?:محله|محل|منطقه|نزدیک|اطراف)|(?:همین|خود)\s*محله\s*(?:م|ام|خودم)?\s*(?:باشه|باشد)|"
    r"\bonly\s+(?:in\s+)?(?:my\s+)?(?:own\s+)?(?:area|neighbou?rhood)\b|\bonly\s+near\s+(?:my\s+)?home\b|فقط\s*(?:في|ضمن)\s*(?:حيي|منطقتي)",
    re.I,
)


def qualifiers(text: str) -> tuple[str, ...]:
    """Request qualifiers read from the text: ``24h`` and/or ``high_rating``."""
    t = fold(text)
    out = []
    if _HOURS_24.search(t):
        out.append("24h")
    if _HIGH_RATING.search(t):
        out.append("high_rating")
    if _URGENT.search(t):
        out.append("urgent")
    if _ONLY_AREA.search(t) or _ONLY_AREA.search(text or ""):
        out.append("only_area")
    # D-572 (Codex P2, PR 237): the gender the user ASKED for survives parsing («باشگاه بانوان» stays a women's-gym request)
    if re.search(r"بانوان|زنانه|خانم|\bwomen'?s?\b|\bladies\b|نسائي|للسيدات", text or "", re.I):
        out.append("women")
    if re.search(r"آقایان|مردانه|\bmen'?s?\b|رجالي|للرجال", text or "", re.I):
        out.append("men")
    return tuple(out)


_ENGLISH = {
    "قلب": "Cardiology", "مغز و اعصاب": "Neurology", "اورولوژی": "Urology", "ارتوپدی": "Orthopedics", "پوست": "Dermatology",
    "گوارش": "Gastroenterology", "روانپزشکی": "Psychiatry", "غدد": "Endocrinology", "ریه": "Pulmonology", "کلیه": "Nephrology",
    "انکولوژی": "Oncology",
}


def governed_terms(name: Optional[str]) -> tuple:
    """Every string a legacy governed row may carry for this specialty: the Persian stem first, then the English label (Codex P2)."""
    if not name:
        return ()
    terms = [governed_stem(name)]
    if _ENGLISH.get(name):
        terms.append(_ENGLISH[name])
    return tuple(t for t in terms if t)
