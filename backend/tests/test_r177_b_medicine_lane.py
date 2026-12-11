"""R-177 step B: the medicine-information lane (dose gate, own manifest flag, invisible to the general retrieval, sources ship OFF)."""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from backend.app.services.i5 import governed_medicine_info_eligibility as lane
from backend.app.services.i5.enums import (
    ConflictState,
    EvidenceStrength,
    FreshnessState,
    KnowledgeUnitRuntimeEligibility,
    MedicalSafetyState,
    PublicationState,
    ReviewState,
)
from backend.app.services.i5.governed_low_risk_eligibility import (
    can_apply_governed_low_risk,
    domain_is_recognized_low_risk,
    finalize_governed_runtime_eligibility,
)
from backend.app.services.i5.governed_specialized_entity_eligibility import resolve_specialized_entity_from_url
from backend.app.services.i5.medical_safety_gate import domain_is_high_risk
from backend.app.services.i5.trusted_source_manifest import (
    active_source_keys,
    manifest_row_for_key,
    validate_manifest_contract,
)
from backend.app.services.i5.wave02_coverage_identity import resolve_wave02_coverage_from_url

ACTIVATED = {"nhs_uk_medicines", "medlineplus_druginfo"}
KEYS = ("nhs_uk_medicines", "medlineplus_druginfo", "nccih_herbs_supplements", "ods_nih_supplements")


def _urls(key):
    row = manifest_row_for_key(key)
    return [row["exact_url"], *row["additional_urls"]]


def _ku(statement, domain="medicine_information"):
    return SimpleNamespace(
        provenance_complete=True, evidence_strength=EvidenceStrength.UNKNOWN.value, medical_safety_state=MedicalSafetyState.PENDING_REVIEW.value,
        conflict_state=ConflictState.NONE.value, freshness_state=FreshnessState.UNKNOWN.value, review_state=ReviewState.NOT_REVIEWED.value,
        publication_state=PublicationState.DRAFT.value, runtime_eligibility=KnowledgeUnitRuntimeEligibility.NOT_ELIGIBLE.value, retraction_reason=None,
        domain=domain, topic_taxonomy="medicine_leaflet", normalized_statement=statement, manifest_entity_id=None, disease_or_health_condition=None,
    )


# ---- the dose gate ---------------------------------------------------------------------------------------------------------------------------------------
CLEAN = [
    "Ibuprofen is a nonsteroidal anti-inflammatory medicine used to relieve pain and reduce a high temperature.",
    "Some people with asthma, stomach ulcers or kidney problems should check with a pharmacist before using it.",
    "Echinacea is a plant used by some people to try to prevent or shorten colds; the research results are mixed.",
    "Vitamin D helps your body absorb calcium and keeps bones and muscles healthy.",
]
DIRTY = [
    "Take 400mg three times a day.", "The usual dose for adults is one tablet.", "Take it with food or after a meal.", "Take two tablets every 4 to 6 hours.",
    "Do not take more than the label says.", "Stop taking it and call 999.", "Call 111 if you are worried.", "Apply a thin layer twice a day.",
    "An overdose can damage the liver.", "Use 5 ml of the syrup.", "See https://www.nhs.uk/medicines/ibuprofen-for-adults/", "Take it once daily at bedtime.",
    "You can take it on an empty stomach.", "Do not mix it with alcohol.", "Increase the amount slowly.", "Skip the next dose.", "Give your child half a tablet.",
    "10% cream is available.", "Take 2 capsules.", "Start taking it with your doctor.",
]


@pytest.mark.parametrize("text", CLEAN)
def test_leaflet_level_text_passes_the_dose_gate(text):
    assert lane.statement_passes_dose_gate(text)


@pytest.mark.parametrize("text", DIRTY)
def test_an_amount_a_schedule_a_how_to_take_or_a_start_stop_instruction_never_passes(text):
    assert not lane.statement_passes_dose_gate(text)


def test_an_empty_statement_never_passes():
    assert not lane.statement_passes_dose_gate("") and not lane.statement_passes_dose_gate(None)


def test_strip_keeps_only_the_clean_sentences():
    out = lane.strip_dosing_sentences("Ibuprofen relieves pain. Take 400mg three times a day. It can irritate the stomach. Call 999 in an emergency.")
    assert out == "Ibuprofen relieves pain. It can irritate the stomach."


# ---- the manifest rows ---------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", KEYS)
def test_every_medicine_source_is_in_the_lane_and_only_the_reachable_ones_are_on(key):
    row = manifest_row_for_key(key)
    on = key in ACTIVATED  # R-177 step D (Javad 2026-12-11): NHS + MedlinePlus ON; NCCIH (timeout from the server) and ODS (HTTP 403) stay OFF (DEBT-R177-B1)
    assert row is not None and (row["activation"] in (True, "YES")) == on and (key in active_source_keys()) == on
    assert str(row["medicine_info_lane"]).upper() in ("YES", "TRUE") and row["governed_low_risk_eligibility"] in (False, "NO")
    assert row["rights_terms_state"] in ("OGL", "PUBLIC_DOMAIN") and "dose gate" in row["license_notes"].lower() or key == "ods_nih_supplements"
    assert len(_urls(key)) == len(set(_urls(key))) and f"max_{len(_urls(key))}_urls" in row["rate_limit"]
    assert set(row["knowledge_domains"]) <= lane.MEDICINE_INFO_DOMAINS


@pytest.mark.parametrize("key", KEYS)
def test_every_page_matches_its_patterns_domain_and_has_a_lane_domain_and_no_other_lane(key):
    row = manifest_row_for_key(key)
    patterns = [re.compile(p) for p in row["allowed_url_patterns"]]
    for url in _urls(key):
        assert any(p.match(url) for p in patterns), url
        assert row["allowed_domain"] in url
        cov = resolve_wave02_coverage_from_url(url)
        assert cov is not None and cov.domain in row["knowledge_domains"], url
        assert lane.is_medicine_info_domain(cov.domain) and not domain_is_high_risk(cov.domain) and not domain_is_recognized_low_risk(cov.domain), url
        assert resolve_specialized_entity_from_url(url) is None, url


def test_no_page_is_listed_by_two_sources_and_none_duplicates_an_active_source():
    mine = [u for k in KEYS for u in _urls(k)]
    assert len(mine) == len(set(mine))
    other = {u for r in __import__("backend.app.services.i5.trusted_source_manifest", fromlist=["x"]).manifest_rows() if r["source_key"] not in KEYS for u in [r["exact_url"], *(r.get("additional_urls") or [])]}
    assert not (other & set(mine))


def test_the_manifest_still_validates_and_the_active_set_is_unchanged():
    info = validate_manifest_contract()
    assert info["active_count"] == 29 and not set(KEYS) & set(info["low_risk_keys"])


def test_the_registry_medicines_are_covered_by_the_open_sources():
    urls = " ".join(_urls("nhs_uk_medicines") + _urls("medlineplus_druginfo"))
    for slug in ("ibuprofen", "paracetamol", "cetirizine", "loperamide", "metformin", "amoxicillin"):
        assert slug in urls or slug == "paracetamol"  # MedlinePlus names it acetaminophen
    assert "a681004" in urls  # acetaminophen


# ---- the lane ---------------------------------------------------------------------------------------------------------------------------------------------
def _on(monkeypatch, key="nhs_uk_medicines", **over):
    row = dict(manifest_row_for_key(key), activation=True, **over)
    monkeypatch.setattr(lane, "manifest_row_for_key", lambda k: row if k == key else None)
    return row


def test_a_clean_unit_is_eligible_only_when_the_source_is_active(monkeypatch):
    text = CLEAN[0]
    ku = _ku(text)
    row_off = dict(manifest_row_for_key("nhs_uk_medicines"), activation=False)
    monkeypatch.setattr(lane, "manifest_row_for_key", lambda k: row_off if k == "nhs_uk_medicines" else None)
    assert finalize_governed_runtime_eligibility(ku, source_key="nhs_uk_medicines", domain="medicine_information") != KnowledgeUnitRuntimeEligibility.ELIGIBLE  # a source that is OFF
    _on(monkeypatch)
    ku = _ku(text)
    out = finalize_governed_runtime_eligibility(ku, source_key="nhs_uk_medicines", domain="medicine_information")
    assert out == KnowledgeUnitRuntimeEligibility.ELIGIBLE and ku.review_state == ReviewState.APPROVED.value


@pytest.mark.parametrize("text", DIRTY)
def test_a_unit_with_a_dose_or_instruction_is_never_eligible(monkeypatch, text):
    _on(monkeypatch)
    ku = _ku(f"Ibuprofen is a painkiller. {text}")
    assert finalize_governed_runtime_eligibility(ku, source_key="nhs_uk_medicines", domain="medicine_information") != KnowledgeUnitRuntimeEligibility.ELIGIBLE


def test_the_lane_needs_its_own_flag_its_own_domain_and_a_declared_domain(monkeypatch):
    _on(monkeypatch, medicine_info_lane="NO")
    assert not lane.can_apply_medicine_info(source_key="nhs_uk_medicines", domain="medicine_information", provenance_complete=True)
    _on(monkeypatch)
    assert lane.can_apply_medicine_info(source_key="nhs_uk_medicines", domain="medicine_information", provenance_complete=True)
    assert not lane.can_apply_medicine_info(source_key="nhs_uk_medicines", domain="nutrition", provenance_complete=True)
    assert not lane.can_apply_medicine_info(source_key="nhs_uk_medicines", domain="herbal_products", provenance_complete=True)  # not declared by this row
    assert not lane.can_apply_medicine_info(source_key="nhs_uk_medicines", domain="medicine_information", provenance_complete=False)
    assert not lane.can_apply_medicine_info(source_key="pubmed_x", domain="medicine_information", provenance_complete=True)


def test_the_general_low_risk_path_stays_blind_to_the_medicine_domains():
    for d in lane.MEDICINE_INFO_DOMAINS:
        assert not domain_is_recognized_low_risk(d)
        assert not can_apply_governed_low_risk(source_key="medlineplus_wellness", domain=d, provenance_complete=True)


# ---- general retrieval never sees the lane -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("ku_domain,flt,hidden", [
    ("medicine_information", None, True), ("dietary_supplements", "nutrition", True), ("herbal_products", "", True),
    ("medicine_information", "medicine_information", False), ("herbal_products", "dietary_supplements", False),
    ("nutrition", None, False), ("sleep", "sleep", False),
])
def test_general_retrieval_exclusion(ku_domain, flt, hidden):
    assert lane.excluded_from_general_retrieval(ku_domain, flt) is hidden


# ---- Codex round 1, PR 294 ---------------------------------------------------------------------------------------------------------------------------
MORE_DIRTY = [
    "Swallow tablets whole.", "Take ibuprofen with a glass of water.", "Stop metformin if you become dehydrated.", "Chew the tablet well.",
    "You should take it at the same time each day.", "Use a spacer with the inhaler.", "Tell your doctor before you start.", "Keep it out of reach of children.",
    "Avoid alcohol while using it.", "Ask a pharmacist for advice.", "It can be taken with other painkillers.", "Stop it if a rash appears.",
]


@pytest.mark.parametrize("text", MORE_DIRTY)
def test_administration_and_advice_sentences_never_pass(text):
    assert not lane.statement_passes_dose_gate(text)


def test_descriptive_leaflet_sentences_still_pass_after_the_stronger_gate():
    for text in CLEAN + ["It can irritate the stomach lining in some people.", "Antihistamines block the effect of histamine, a chemical released during an allergic reaction.",
                         "Probiotics are live bacteria that are similar to those found naturally in the gut."]:
        assert lane.statement_passes_dose_gate(text), text


def test_the_scis_boundary_filter_drops_medicine_units_unless_the_caller_names_a_medicine_domain():
    from backend.app.services.scis import governed_runtime_adapter as gra

    ev = [SimpleNamespace(knowledge_unit_id=1, language="en"), SimpleNamespace(knowledge_unit_id=2, language="en")]
    units = {1: SimpleNamespace(id=1, domain="medicine_information", language="en"), 2: SimpleNamespace(id=2, domain="nutrition", language="en")}

    class _Q:
        def filter(self, *a, **k):
            return self

        def all(self):
            return list(units.values())

    db = SimpleNamespace(query=lambda *_a, **_k: _Q())
    assert [e.knowledge_unit_id for e in gra.filter_scis_evidence_for_governed_boundary(db, ev, language="en", authorized_ku_ids=None)] == [2]
    assert [e.knowledge_unit_id for e in gra.filter_scis_evidence_for_governed_boundary(db, ev, language="en", authorized_ku_ids=None, domain="nutrition")] == [2]
    assert [e.knowledge_unit_id for e in gra.filter_scis_evidence_for_governed_boundary(db, ev, language="en", authorized_ku_ids=None, domain="medicine_information")] == [1, 2]


def test_is_used_to_treat_is_descriptive_and_passes():
    assert lane.statement_passes_dose_gate("Ibuprofen is used to relieve pain and reduce a high temperature. The results are mixed.")
