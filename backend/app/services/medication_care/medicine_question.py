"""R-172 am.2 / package B2: the answer to the USER'S OWN question about a medicine pack she holds - how it is used, its precautions / harms, similar medicines.
Only on an explicit question (never unprompted), always with the doctor stressed (R-172 am.2, amends R-014 for explicit questions only).

Rules decide, the catalog speaks (R-043); no model call, no invented fact:
  how      = the reviewed OTC use times for the pack (``otc_usage``, adult, strength-matched) or the leaflet label sentence, then the doctor line
  harms    = the reviewed registry cautions («who must check first») for a registry medicine; for any other medicine the web facts (``drug_brief.lookup_facts``,
             already filtered, kept in the library as a CANDIDATE and their pages remembered for «how do you know?»); then the leaflet pointer
  similar  = the active ingredient (same ingredient = same effect, the pharmacist can swap brands) + other REGISTRY medicines for the same complaints, never
             a switch instruction
Nothing found = an honest «I did not find reliable information» (no guess). Fail-open: any error returns None and the normal conversation answers."""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8 import answer_meaning as am
from backend.app.services.medication_care import medicine_answer as ma
from backend.app.services.medication_care import otc_knowledge, otc_usage

logger = logging.getLogger(__name__)

_f = am._f
_HARM = re.compile(_f(r"مضرات|مضر|عوارض|اضرار|نکات احتیاطی|احتیاط|side effects?|harms?|risks?|precautions?|warnings?|أضرار|اضرار|اعراض جانبية|احتياطات"), re.I)
_HOW = re.compile(_f(r"نحوه مصرف|نحوهٔ مصرف|چطور (?:باید )?مصرف|چگونه مصرف|چطوری مصرف|چند بار|کی (?:باید )?(?:بخورم|مصرف)|how (?:do i|to|should i) take|how often|when (?:do i|should i) take|كيف (?:اتناول|أتناول|استعمل)|متى (?:اتناول|أتناول)"), re.I)
_GROUPS = frozenset({"antacid", "ors"})  # entries that group products by purpose, not one active ingredient
_ARABIC_ONLY = re.compile(r"[؀-ۿ]")
_ARABIC_MARKS = re.compile(r"[ةيكأإءى]")


def wants(text: str) -> tuple[bool, bool]:
    """(asks the usage, asks the harms / precautions) - both false for a bare «ask more»."""
    t = am.norm(text)
    return bool(_HOW.search(t)), bool(_HARM.search(t))


def display(entry: Any, lang: str) -> str:
    """The medicine's name in the user's language, from the registry aliases (never invented)."""
    aliases = list(entry.aliases)
    if lang == "fa":
        for a in aliases:
            if _ARABIC_ONLY.search(a) and not _ARABIC_MARKS.search(a):
                return a
    if lang == "ar":
        for a in reversed(aliases):
            if _ARABIC_ONLY.search(a) and _ARABIC_MARKS.search(a):
                return a
    latin = [a for a in aliases if not _ARABIC_ONLY.search(a)]
    return (latin[0] if latin else entry.key).title()


def _age(db: Any, uid: int) -> Optional[int]:
    try:
        from backend.app.services.medication_care import symptom_dialogue as sd

        return sd._age(db, uid)
    except Exception:  # noqa: BLE001
        return None


def _web_facts(db: Any, pack: dict, lang: str, reason: str = "medicine_question") -> Any:
    """The guarded web search by the medicine name only; kept in the library as a candidate; its pages remembered (not shown)."""
    from backend.app.services.medication_care import drug_brief as db_

    name, generic = pack["name"], pack.get("generic") or ""
    try:
        facts = db_.lookup_facts(generic or name, lang) or (db_.lookup_facts(name, lang) if generic else None)
    except Exception:  # noqa: BLE001
        logger.info("medicine_question_facts_skipped")
        return None
    facts = ma.safe_facts(facts)
    if facts is not None:
        ma._store_web_facts(db, generic, name, lang, facts, pack.get("uid"), reason)
        if pack.get("uid"):
            ma.remember_sources(db, int(pack["uid"]), name, facts.urls)
    return facts


def _how(db: Any, uid: int, pack: dict, entry: Any, kind: str, lang: str) -> str:
    name = pack["name"]
    use = otc_usage.line(entry.key, pack.get("form"), name, lang, _age(db, uid)) if entry is not None and kind != "topical" else None
    if use:
        return use
    if entry is not None:
        with_food = entry.with_food and kind == "oral"
        return sedi_copy.t("medpack.label.food" if with_food else "medpack.label.plain", lang, name=name)
    facts = _web_facts(db, {**pack, "uid": uid}, lang, "medicine_usage_question")
    if facts is None:
        return sedi_copy.t("medq.none", lang, name=name)
    return sedi_copy.t("medpack.label.food" if facts.food == "with_food" and kind == "oral" else "medpack.label.plain", lang, name=name)


def _harm(db: Any, uid: int, pack: dict, entry: Any, lang: str) -> str:
    name = pack["name"]
    if entry is not None:
        cautions = sedi_copy.t("medpack.cautions", lang, cautions=entry.text("care", lang, otc_knowledge.sex_of(db, uid)))
        return f"{cautions}\n\n{sedi_copy.t('medq.harm.leaflet', lang, name=name)}"
    facts = _web_facts(db, {**pack, "uid": uid}, lang, "medicine_harms_question")
    if facts is None or not facts.cautions:
        return sedi_copy.t("medq.none", lang, name=name)
    cautions = ma._join(list(facts.cautions[:4]), lang)
    return f"{sedi_copy.t('medpack.cautions', lang, cautions=cautions)}\n\n{sedi_copy.t('medq.harm.leaflet', lang, name=name)}"


def _same_complaint(a: Any, b: Any) -> bool:
    """Codex P1, PR 301: two medicines share a complaint only when the category matches AND, where the registry distinguishes complaints inside the category
    (diarrhoea vs constipation, fever vs cough), the specific complaints overlap - treatments of opposite problems are never «similar»."""
    for category in set(a.suits) & set(b.suits):
        sa, sb = a.subs.get(category), b.subs.get(category)
        if not sa and not sb:
            return True
        if sa and sb and set(sa) & set(sb):
            return True
    return False


def _similar(pack: dict, entry: Any, lang: str) -> str:
    name = pack["name"]
    if entry is None or entry.kind != "med" or entry.key in _GROUPS:  # Codex P2, PR 301: a registry GROUP (antacids, oral rehydration salts) names no single ingredient
        return sedi_copy.t("medq.similar.none", lang, name=name)
    generic = display(entry, lang)
    others = [e for e in otc_knowledge.all_entries() if e.kind == "med" and e.key != entry.key and _same_complaint(entry, e)]
    # the same family first (anti-inflammatories among themselves are NOT offered to an ibuprofen user as a «new» choice); ranked by the shared complaints
    others.sort(key=lambda e: (-len(set(e.suits) & set(entry.suits)), e.key))
    shown = [display(e, lang) for e in others[:3]]
    if not shown:
        return sedi_copy.t("medq.similar.same", lang, name=name, generic=generic)
    return sedi_copy.t("medq.similar", lang, name=name, generic=generic, others=ma._join(shown, lang))


def answer(db: Any, user_id: int, pack: dict, text: str, purpose: str, lang: str) -> Optional[str]:
    """The answer for a pack the user asked about, or None (fail-open: the normal conversation answers)."""
    try:
        uid = int(user_id)
        kind = otc_knowledge.form_kind(pack.get("form"))
        entry = otc_knowledge.find(pack.get("generic"), pack["name"]) if kind != "topical" else None
        if purpose == "similar":
            return f"{_similar(pack, entry, lang)}\n\n{sedi_copy.t('medq.doctor', lang)}"
        how, harm = wants(text)
        parts = []
        if how or not harm:
            parts.append(_how(db, uid, pack, entry, kind, lang))
        if harm or not how:
            parts.append(_harm(db, uid, pack, entry, lang))
        parts.append(sedi_copy.t("medq.doctor", lang))
        return "\n\n".join(p for p in parts if p)
    except Exception:  # noqa: BLE001
        logger.info("medicine_question_failed")
        return None
