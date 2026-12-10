"""R-176: Sedi's OWN knowledge of the common over-the-counter painkillers / fever reducers - used when the web search is unavailable (the server's
egress to OpenAI is sometimes refused) so the «I am ill and want to take it» answer still connects the symptom with THIS medicine.
Leaflet-level facts only (what the medicine is, which complaints it is commonly used for, with food or not, who must check first). NEVER a dose,
a schedule, a start / stop / change instruction - that stays with the leaflet, the doctor and the pharmacist (R-014 / R-172 am.2).
All texts live in the catalog (R-043): ``medpack.kb.*``. Clinical review of this table is a standing debt (DEBT-R176-1)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from backend.app.services.i8 import answer_meaning as am


@dataclass(frozen=True)
class Entry:
    key: str  # catalog key part: medpack.kb.<key>.cautions
    kind: str  # catalog key part: medpack.kb.what.<kind>
    suits: frozenset  # symptom categories (medicine_answer.category_of) the medicine is commonly used for
    with_food: bool
    aliases: tuple


_ENTRIES = (
    Entry("ibuprofen", "nsaid", frozenset({"headache", "tooth", "period", "muscle", "cold"}), True,
          ("ibuprofen", "ایبوپروفن", "ایبو پروفن", "ژلوفن", "ژلوپین", "بروفن", "brufen", "advil", "gelofen", "gelopain", "إيبوبروفين", "ايبوبروفين")),
    Entry("paracetamol", "apap", frozenset({"headache", "tooth", "period", "muscle", "cold"}), False,
          ("paracetamol", "acetaminophen", "پاراستامول", "استامینوفن", "استامینوفن", "تایلنول", "پانادول", "panadol", "tylenol", "باراسيتامول", "أسيتامينوفين")),
    Entry("aspirin", "aspirin", frozenset({"headache", "tooth", "muscle", "cold"}), True,
          ("aspirin", "آسپرین", "اسپرین", "asa", "أسبرين", "اسبرين")),
    Entry("naproxen", "nsaid", frozenset({"headache", "tooth", "period", "muscle"}), True,
          ("naproxen", "ناپروکسن", "ناپروکسین", "نابروکسن", "نابروكسين", "نابروكسن")),
    Entry("diclofenac", "nsaid", frozenset({"tooth", "period", "muscle"}), True,
          ("diclofenac", "دیکلوفناک", "دیکلوفنک", "ولتارن", "voltaren", "ديكلوفيناك")),
    Entry("mefenamic", "nsaid", frozenset({"headache", "tooth", "period", "muscle"}), True,
          ("mefenamic", "مفنامیک", "مفنامیک اسید", "پونستان", "ponstan", "ميفيناميك")),
)


def _has(text: str, alias: str) -> bool:
    a = am.norm(alias)
    if not a:
        return False
    if re.search(r"[\u0600-\u06ff]", a):
        return a in text
    return re.search(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z])", text) is not None


def find(*names: Optional[str]) -> Optional[Entry]:
    """The curated entry for a medicine named by any of ``names`` (generic first). None = not one of the common painkillers."""
    for raw in names:
        t = am.norm(raw or "")
        if not t:
            continue
        for e in _ENTRIES:
            if any(_has(t, a) for a in e.aliases):
                return e
    return None


def all_entries() -> tuple:
    return _ENTRIES
