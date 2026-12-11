"""R-176 / R-177 step A: Sedi's OWN reviewed knowledge of common medicines and supplements - used when the web search is unavailable (the server's
egress to OpenAI is sometimes refused) so the «I am ill and want to take it» answer still connects the symptom with THIS medicine.
Leaflet-level facts only (what it is, which complaints it is commonly used for, with food or not, who must check first). NEVER a dose, a schedule or a
start / stop / change instruction - that stays with the leaflet, the doctor and the pharmacist (R-014 / R-172 am.2).
The data lives in ``registry_data`` (own quality gate); every entry is «ifda unverified» until the Food and Drug Organization check (R-177 am.1);
clinical review of the table is a standing debt (DEBT-R176-1)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from backend.app.services.i8 import answer_meaning as am
from backend.app.services.medication_care import registry_data

ZWNJ = "\u200c"


@dataclass(frozen=True)
class Entry:
    key: str
    kind: str  # "med" | "supp"
    suits: frozenset  # symptom categories (medicine_answer.category_of) the medicine is commonly used for
    with_food: bool
    aliases: tuple
    what: dict
    care: dict
    subs: dict = field(default_factory=dict)  # category -> the specific complaints the medicine is used for (Codex P1 round 2, PR 293)

    def fits(self, category: str, wanted: frozenset = frozenset()) -> bool:
        """A medicine fits only a category it is used for AND, where the category has distinctions (diarrhoea vs constipation, fever vs cough), only the
        user's own complaint. A category that is matched but whose specific complaint is not confirmed never fits."""
        if category not in self.suits:
            return False
        allowed = self.subs.get(category)
        if not allowed:
            return True
        return bool(set(allowed) & set(wanted))

    def text(self, field: str, lang: str, sex: Optional[str] = None) -> str:
        data = self.what if field == "what" else self.care
        out = data.get(lang) or data["en"]
        return without_pregnancy(out) if (field == "care" and sex == "male") else out


# DEBT-PT6-1 (R-183): a man is never told «pregnancy» in the list of cautions. Only the plain list items are removed (pregnancy / pregnancy or
# breastfeeding, in the three languages); compound wording such as «before pregnancy» is left as it is.
_ITEM = (r"(?:pregnancy(?: or breastfeeding| and breastfeeding)?|بارداری(?: یا شیردهی| و شیردهی)?|(?:ال)?حمل(?: أو (?:ال)?(?:رضاعة|إرضاع)| و(?:ال)?(?:إرضاع|رضاعة))?)"
         r"(?:\s*\([^)]*\))?")
_SEP = r"[،,;؛]"
_PREG_MID = re.compile(r"(?:(?<=^)|(?<=" + _SEP + r"\s)|(?<=" + _SEP + r"))\s*(?:(?:یا|or|أو|و|and)\s+)?" + _ITEM + r"(?=\s*" + _SEP + r")\s*" + _SEP + r"\s*", re.I)
_PREG_OR_SEMI = re.compile(r"\s*[،,]?\s*(?:یا|or|أو|و|and)\s+" + _ITEM + r"(?=\s*[;؛])", re.I)
_PREG_TAIL = re.compile(r"\s*[،,؛;]?\s*(?:یا|or|أو|و|and)?\s*" + _ITEM + r"\s*$", re.I)
_LEADING_JOINER = re.compile(r"^\s*(?:أو|یا|or|و|and)\s+", re.I)


def without_pregnancy(text: str) -> str:
    out = _PREG_OR_SEMI.sub("", text)
    out = _PREG_MID.sub(" ", out).strip()
    out = _PREG_TAIL.sub("", out).strip()
    out = _LEADING_JOINER.sub("", out)
    return re.sub(r"\s{2,}", " ", out)


def sex_of(db: Any, uid: Any) -> Optional[str]:
    """The profile sex ("male" / "female") or None (unknown never blocks an answer)."""
    try:
        from backend.app import models

        row = db.query(models.UserProfileCore).filter(models.UserProfileCore.user_id == int(uid)).first()
        value = str(getattr(row, "sex", "") or "").strip().lower()
        return value if value in ("male", "female") else None
    except Exception:  # noqa: BLE001
        return None


def _fix(text: str) -> str:
    return text.replace("~", ZWNJ)


def _build() -> tuple:
    out = []
    for d in registry_data.ENTRIES:
        out.append(Entry(
            key=d["key"], kind=d["kind"], suits=frozenset(d["suits"]), with_food=bool(d["food"]), aliases=tuple(d["aliases"]),
            what={k: _fix(v) for k, v in d["what"].items()}, care={k: _fix(v) for k, v in d["care"].items()},
            subs={c: tuple(v) for c, v in d.get("subs", {}).items()},
        ))
    return tuple(out)


_ENTRIES = _build()
_PERSIAN = re.compile(r"[\u0600-\u06ff]")


def _has(text: str, alias: str) -> bool:
    a = am.norm(alias)
    if not a:
        return False
    if _PERSIAN.search(a):
        return re.search(r"(?<![\u0600-\u06ff\u200c])" + re.escape(a) + r"(?![\u0600-\u06ff\u200c])", text) is not None
    return re.search(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z])", text) is not None


_SPLIT = re.compile(r"\s*(?:\+|&|/|،|,|;|\band\b|\bwith\b|\bplus\b|\s+و\s+)\s*", re.I)
_ORAL = re.compile(r"\b(?:tablets?|tabs?|capsules?|caps?|caplets?|softgels?|syrup|suspension|chewable)\b|قرص|کپسول|شربت|جویدنی|أقراص|قرص|كبسولة|شراب", re.I)
_TOPICAL = re.compile(r"\b(?:gel|cream|ointment|lotion|spray|patch|drops?|inhaler|suppositor(?:y|ies)|eye|ear|nasal|topical|foam|shampoo)\b|"
                      r"ژل|کرم|پماد|لوسیون|اسپری|قطره|شیاف|پچ|مرهم|كريم|جل|بخاخ|قطرة|تحميلة", re.I)


def form_kind(form: Optional[str]) -> str:
    """Codex P2, PR 293: the oral food guidance is for CONFIRMED oral forms only. «oral» / «topical» / «unknown» from the pack's printed form."""
    t = " ".join(str(form or "").split())
    if not t:
        return "unknown"
    if _TOPICAL.search(t):
        return "topical"
    return "oral" if _ORAL.search(t) else "unknown"


def _entries_in(text: str) -> list:
    return [e for e in _ENTRIES if any(_has(text, a) for a in e.aliases)]


def is_combination(generic: Optional[str]) -> bool:
    """Codex P1, PR 293: a generic field naming SEVERAL substances («Paracetamol + Aspirin + Caffeine») is a combination product - never one entry."""
    parts = [p for p in _SPLIT.split(am.norm(generic or "")) if re.search(r"[^\W\d_]", p)]
    if len(parts) < 2:
        return False
    keys = set()
    for p in parts:
        hits = _entries_in(p)
        if len(hits) != 1:
            return True  # a part that is not one registry medicine
        keys.add(hits[0].key)
    return len(keys) > 1 or len(parts) > 1 and len(keys) == 0


def find(generic: Optional[str], name: Optional[str] = "") -> Optional[Entry]:
    """The reviewed entry for the medicine (generic first, then the brand name). None = not in the registry, or a combination product."""
    if is_combination(generic):
        return None
    for raw in (generic, name):
        t = am.norm(raw or "")
        if not t:
            continue
        hits = _entries_in(t)
        if len(hits) > 1:
            return None  # two different registry medicines in one name = a combination
        if hits:
            return hits[0]
    return None


def all_entries() -> tuple:
    return _ENTRIES
