"""R-177 step B (Javad, 2026-12-10): the MEDICINE-INFORMATION lane of the I5 library - a separate, fail-closed path for leaflet-level knowledge about common
medicines, dietary supplements and herbal products (open sources only: NHS medicines, MedlinePlus drug information, NCCIH, ODS).

Why a lane of its own: the general low-risk path deliberately has no medication check, so medicine text is rejected there (R-014, ``reject_medicine_talk``).
This lane is the only way medicine text reaches the library, and it is stricter than the general path in three ways:
  1. the source row must carry ``medicine_info_lane: YES`` AND be activated (activation is a Tier-2 step; every row ships ``activation: NO``);
  2. a unit becomes ELIGIBLE only when its text passes the DOSE GATE - no amount, schedule, how-to-take instruction, start / stop / change instruction,
     emergency number or link (those stay with the leaflet, the doctor and the pharmacist - R-014 / R-172 am.2); a unit that fails is NOT rewritten, it is
     simply not eligible (fail-closed, provenance stays intact);
  3. its domain (``medicine_information`` / ``dietary_supplements`` / ``herbal_products``) is invisible to the general retrieval - only a caller that names
     such a domain (the medicine answer path, step C) can read it.
Nothing here touches the general low-risk path: these domains are not in ``RECOGNIZED_LOW_RISK_DOMAINS``."""
from __future__ import annotations

import re
from typing import Any, Optional

from backend.app.services.i5.enums import EvidenceStrength
from backend.app.services.i5.medical_safety_gate import domain_is_high_risk
from backend.app.services.i5.trusted_source_manifest import manifest_row_for_key

MEDICINE_INFO_DOMAINS = frozenset({"medicine_information", "dietary_supplements", "herbal_products"})

_HIGH_RISK_CONNECTOR_PREFIXES = ("pubmed", "clinicaltrials", "who_guideline", "catalog12", "know01:")

_UNITS = r"(?:mg|mcg|µg|μg|g|kg|ml|l|iu|units?|tablets?|capsules?|caplets?|puffs?|drops?|sprays?|sachets?|teaspoons?|tablespoons?|doses?|pills?|%|percent)"
_DOSE_GATE = re.compile(
    r"("
    # an amount: «400mg», «2 tablets», «5 ml», «10%»
    rf"\b\d+(?:[.,]\d+)?\s?-?\s?{_UNITS}(?![a-z])|\b(?:one|two|three|four|five|six|half|a)\s+(?:tablets?|capsules?|caplets?|puffs?|drops?|teaspoons?|tablespoons?|sachets?)\b|"
    # dose words
    r"\bdos(?:e|es|ing|age)\b|\boverdos\w*|\bmissed\s+(?:a\s+)?dose\b|\bforgot(?:ten)?\s+to\s+take\b|"
    # a schedule
    r"\b(?:once|twice|thrice)\b|\b(?:two|three|four|five|six|several|few)\s+times\b|\bdaily\b|\bnightly\b|\bhourly\b|\bweekly\b|"
    r"\bevery\s+(?:\d+|\w+)\s*(?:to\s+\d+\s*)?(?:hours?|days?|weeks?|months?|minutes?)\b|\bevery\s+(?:day|night|morning|evening|week)\b|\b(?:per|a)\s+(?:day|night|week)\b|"
    r"\bat\s+bed\s?time\b|\bbefore\s+bed\b|\bin\s+the\s+(?:morning|evening)\b|\bwith\s+(?:a\s+)?(?:meal|meals|breakfast|dinner)\b|"
    # how to take / use: any instruction verb at the start of a sentence, after a modal, or followed by a medicine object (Codex P2, PR 294)
    r"(?:^|[.!?;:]\s+)(?:please\s+|always\s+|also\s+|then\s+)?(?:take|swallow|chew|dissolve|apply|inhale|inject|insert|give|use|stop|start|skip|increase|reduce|double|switch|drink|rinse|spray|put|wash|measure|shake|crush|cut|break|try|avoid|make\s+sure|check|ask|tell|speak|talk|call|contact|see|keep|store|read|follow|carry|finish|continue|wait|remove|take\s+out)\b|"
    r"\b(?:should|must|need\s+to|needs\s+to|have\s+to|ought\s+to|can|could|may|might|will|shall|would)\s+(?:also\s+|usually\s+|normally\s+|then\s+)?(?:take|swallow|chew|dissolve|apply|inhale|inject|insert|give|use|stop|start|skip|increase|reduce|double|switch|drink|rinse|spray|crush|break)\b|"
    r"\b(?:take|taking|takes|swallow|swallowing|chew|dissolve|apply|applying|inhale|inject|insert|give|giving)\b[^.?!;]{0,60}\b(?:whole|tablets?|capsules?|pills?|syrup|cream|gel|ointment|patch|inhaler|water|food|meal|milk|juice|medicine|medicines|medication)\b|"
    r"\b(?:with|after|before)\s+(?:food|water|milk)\b|\bon\s+an\s+empty\s+stomach\b|"
    r"\b(?:be|is|are|been|being|get|gets)\s+(?:taken|swallowed|chewed|given|applied|inhaled|injected|dissolved|inserted|stopped|started|crushed)\b|"
    # start / stop / change / combine
    r"\b(?:stop|stopping|start|starting|increase|increasing|reduce|reducing|double|doubling|skip|skipping|switch|switching)\b[^.?!;]{0,40}\b(?:taking|it|your|the|using|this|medicine|medicines|medication|treatment|dose|doses|tablets?|capsules?|[a-z]+(?:ine|ol|in|en|ide|ate|one|pril|sartan|statin|azole|mycin|cillin))\b|"
    r"\b(?:do\s+not|don't|never)\s+(?:take|use|stop|give|drink|mix)\b|"
    # emergency numbers, links, contact routes
    r"\b(?:999|111|911|112|115)\b|https?://|www\.|"
    # persian / arabic digits are an amount too
    r"[۰-۹٠-٩]+\s?(?:میلی|ملغ|قرص|کپسول|مرتین)"
    r")",
    re.I,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_MIN_STRIPPED = 80


def is_medicine_info_domain(domain: Optional[str]) -> bool:
    return str(domain or "").strip().casefold() in MEDICINE_INFO_DOMAINS


def statement_passes_dose_gate(statement: Optional[str]) -> bool:
    """True when the text contains no amount, schedule, how-to-take, start / stop / change instruction, emergency number or link."""
    text = " ".join(str(statement or "").split())
    return bool(text) and _DOSE_GATE.search(text) is None


def strip_dosing_sentences(text: Optional[str]) -> str:
    """Keeps only the sentences that pass the dose gate (used by the medicine answer path, step C, when it quotes a longer passage)."""
    sentences = [s.strip() for s in _SENTENCE.split(" ".join(str(text or "").split())) if s.strip()]
    return " ".join(s for s in sentences if statement_passes_dose_gate(s))


def excluded_from_general_retrieval(ku_domain: Optional[str], domain_filter: Optional[str]) -> bool:
    """The general chat retrieval never sees medicine-lane units: only a caller that names a medicine-information domain reads them."""
    return is_medicine_info_domain(ku_domain) and not is_medicine_info_domain(domain_filter)


def _yes(value: Any) -> bool:
    return str(value).strip().lower() in {"true", "yes", "1"}


def can_apply_medicine_info(*, source_key: str, domain: Optional[str], connector_key: Optional[str] = None, provenance_complete: bool) -> bool:
    if not provenance_complete or not is_medicine_info_domain(domain):
        return False
    key = str(connector_key or source_key or "").casefold()
    if not key or any(key.startswith(p) for p in _HIGH_RISK_CONNECTOR_PREFIXES):
        return False
    row = manifest_row_for_key(source_key)
    if row is None or not _yes(row.get("activation")) or not _yes(row.get("medicine_info_lane")):
        return False
    declared = {str(d).strip().casefold() for d in (row.get("knowledge_domains") or [])}
    norm = str(domain).strip().casefold()
    return norm in declared and not domain_is_high_risk(norm)


def apply_medicine_info_fields(ku: Any, *, source_key: str, domain: Optional[str]) -> bool:
    """Marks the unit reviewed / cleared when the lane applies AND the text passes the dose gate. Returns True only then."""
    if not can_apply_medicine_info(source_key=source_key, domain=domain, provenance_complete=bool(getattr(ku, "provenance_complete", False))):
        return False
    if not statement_passes_dose_gate(getattr(ku, "normalized_statement", "")):
        return False
    row = manifest_row_for_key(source_key) or {}
    evidence = str(row.get("eligibility_evidence_strength") or EvidenceStrength.LOW.value).upper()
    if evidence not in {e.value for e in EvidenceStrength if e != EvidenceStrength.UNKNOWN}:
        evidence = EvidenceStrength.LOW.value
    from backend.app.services.i5.governed_low_risk_eligibility import mark_reviewed_and_cleared  # the single authorised writer of the governance fields

    mark_reviewed_and_cleared(ku, evidence)
    return True
