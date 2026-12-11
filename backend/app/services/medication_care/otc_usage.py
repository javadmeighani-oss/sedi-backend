"""R-179: the usual adult USE TIMES of a few common over-the-counter medicines, as a doctor would normally order them (leaflet level, Javad 2026-12-11:
a user who asks Sedi, and has not seen a doctor, is told WHEN to take it, not only «ask a doctor»).

Scope is deliberately small: medicines whose package leaflet states one adult schedule (ibuprofen, paracetamol, cetirizine, loratadine) and only for the package
strengths that schedule is written for. Anything else (other medicines, other strengths, a prescription strength) returns None and the caller keeps the leaflet
sentence. The numbers were cross-checked on 2026-12-11 against the public NHS pages of the four medicines (ibuprofen 200 mg: 1-2 tablets, at most 6 in 24 h; 400 mg: 1 tablet, at most 3; paracetamol 500 mg: 1-2, at least 4 h apart, at most 8; cetirizine and loratadine 10 mg once a day); that is a source check, NOT a clinician review (DEBT-R179-1 stays open for that). Age: a user under 18 or 65 and over gets no numbers (DEBT-R179-2). Rules decide,
the catalog (``medpack.use.*``) speaks."""
from __future__ import annotations

import re
from typing import Optional

from backend.app import sedi_copy
from backend.app.services.i8 import answer_meaning as am

ADULT_FROM, SENIOR_FROM = 18, 65
_MG = re.compile(r"(\d{2,4})\s*(?:mg|میلی ?گرم|ملی ?گرم|ملغ)", re.I)

_LIQUID = re.compile(r"/\s*\d*\s*(?:ml|میلی ?لیتر|مل)\b|\b(?:syrup|suspension|solution|drops?|liquid|elixir|spray|sachet|powder|injection|ampoule|vial)\b|شربت|قطره|محلول|سوسپانسیون|پودر|آمپول|ساشه|شراب|محلول|معلق|قطرة|حقنة", re.I)
_SOLID = re.compile(r"\b(?:tablets?|tabs?|caplets?|capsules?|caps?|film[- ]?coated|softgels?)\b|قرص|کپسول|کپسول|أقراص|قرص|كبسولة", re.I)

# key -> strength (mg) -> (tablets per dose, max tablets per 24 h). One adult schedule per medicine; the leaflet interval/frequency sentence lives in the catalog.
_SCHEDULE = {
    "ibuprofen": {200: ("1-2", 6), 400: ("1", 3)},
    "paracetamol": {500: ("1-2", 8)},
    "cetirizine": {10: ("1", 1)},
    "loratadine": {10: ("1", 1)},
}


_COUNT = re.compile(r"\b(?:pack|packs|box|count|ct|tablets?|tabs?|capsules?|caps?|pcs|pieces|x)\b|عدد|عددی|بسته|تایی|قرص|کپسول|حبة|علبة", re.I)


def strength_mg(form: Optional[str], name: Optional[str] = "") -> Optional[int]:
    """The strength printed on the pack: an explicit «400 mg» in the form / name; failing that, the brand-name number of a name like «GELOPAIN 400». A number
    that sits next to a package count («pack of 200», «۲۰ عدد») is never a strength (Codex P2, PR 298)."""
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    text = am.norm(f"{form or ''} {name or ''}").translate(digits)
    hits = {int(m.group(1)) for m in _MG.finditer(text)}
    if len(hits) == 1:
        return hits.pop()
    if hits:
        return None
    label = am.norm(name or "").translate(digits)
    if _COUNT.search(label):
        return None
    nums = {int(x) for x in re.findall(r"(?<![\d.])(\d{2,3})(?![\d.])", label)}
    known = {mg for table in _SCHEDULE.values() for mg in table}
    nums &= known
    return nums.pop() if len(nums) == 1 else None


def line(key: str, form: Optional[str], name: str, lang: str, age: Optional[int] = None) -> Optional[str]:
    """The use-times sentence for this medicine and pack, or None (the medicine has no leaflet schedule here)."""
    table = _SCHEDULE.get(key)
    if table and isinstance(age, int) and (age < ADULT_FROM or age >= SENIOR_FROM) and not _LIQUID.search(am.norm(form or "")):
        # DEBT-R179-2: the schedule is the leaflet's ADULT one - a child / teenager (weight-based) or an older adult (kidney / stomach) gets no number from Sedi
        return sedi_copy.t("medpack.use.young" if age < ADULT_FROM else "medpack.use.senior", lang, name=name)
    if not table or _LIQUID.search(am.norm(form or "")):  # Codex P1, PR 298: a syrup / suspension / solution / drops is dosed per ml, never by tablet counts
        return None
    mg = strength_mg(form, name)
    if mg in table and _SOLID.search(am.norm(form or "")):  # tablet counts only for a CONFIRMED solid-dose pack (a printed «tablet / capsule»)
        n, maximum = table[mg]
        return sedi_copy.t(f"medpack.use.{key}.tab", lang, name=name, mg=_num(mg, lang), n=_num(n, lang), max=_num(maximum, lang))
    return sedi_copy.t(f"medpack.use.{key}.any", lang, name=name)


def _num(value, lang: str) -> str:
    text = str(value).replace("-", " تا " if lang == "fa" else (" إلى " if lang == "ar" else " to "))
    if lang in ("fa", "ar"):
        return text.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹" if lang == "fa" else "٠١٢٣٤٥٦٧٨٩"))
    return text
