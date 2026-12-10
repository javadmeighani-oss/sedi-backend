"""R-172 package A: a photographed medicine pack is ONE medicine (brand + generic are two names of it), it gets a short introduction (drug_brief, fail-open),
it is kept in the user's picture (I6 `medical.medicines_shown`, never as a prescription), and Sedi ASKS why the pack was sent (no prescription says whether the user is ill).
DB-less: the web lookup, the previous documents and the I6 writes are fakes."""
from __future__ import annotations

import json

import pytest

from backend.app import sedi_copy
from backend.app.services.i7 import attachments as att
from backend.app.services.i7 import health_documents as hd
from backend.app.services.medication_care import drug_brief as db_

LANGS = ["fa", "ar", "en"]

RAW = json.dumps({
    "document_type": "medicine_package", "summary": "A blister pack of ibuprofen 400 mg tablets.", "date": "",
    "medications": ["GELOPAIN 400", "Ibuprofen"],  # a model may still list both names: the validator keeps ONE medicine
    "package": {"brand": "GELOPAIN 400", "generic": "Ibuprofen", "strength": "400 mg", "form": "tablet", "maker": "Jaber Ebne Hayyan"},
})


@pytest.fixture()
def world(monkeypatch):
    monkeypatch.setattr(hd, "_previous_docs", lambda db, uid, exclude: [])
    w = type("W", (), {})()
    w.brief = db_.DrugBrief(recognized=True, summary="a pain and fever reliever", generic_name="ibuprofen", hosts=("medlineplus.gov", "nhs.uk"), two_source=True)
    w.asked = []
    monkeypatch.setattr(db_, "lookup", lambda name, lang, client=None: (w.asked.append(name) or w.brief))
    return w


# ---- reading --------------------------------------------------------------------------------------------------------------------------------------
def test_a_pack_is_one_medicine_not_two():
    got = att.validate_document_findings(RAW)
    assert got["document_type"] == "medicine_package"
    assert got["medications"] == ["GELOPAIN 400"]
    assert got["medication_details"] == [{"name": "GELOPAIN 400", "strength": "400 mg", "form": "tablet", "frequency": "", "duration": ""}]
    assert got["package"]["generic"] == "Ibuprofen" and got["package"]["maker"] == "Jaber Ebne Hayyan"


def test_a_generic_only_pack_is_named_by_its_generic():
    raw = json.dumps({"document_type": "medicine_package", "summary": "x", "package": {"brand": "", "generic": "Paracetamol", "strength": "500 mg", "form": "", "maker": ""}})
    got = att.validate_document_findings(raw)
    assert got["medications"] == ["Paracetamol"]


@pytest.mark.parametrize("pack", [{}, {"brand": "", "generic": ""}, None, "x"])
def test_a_pack_without_a_name_is_just_a_photo(pack):
    got = att.validate_document_findings(json.dumps({"document_type": "medicine_package", "summary": "a box", "package": pack}))
    assert got["document_type"] == "other" and got["package"] == {} and got["medications"] == []


def test_a_package_object_on_another_document_is_ignored():
    got = att.validate_document_findings(json.dumps({"document_type": "prescription", "summary": "x", "medications": ["A"], "package": {"brand": "B"}}))
    assert got["package"] == {} and got["medications"] == ["A"]


# ---- the analysis ---------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("confirmed", [False, True])
def test_the_card_has_the_name_the_facts_the_introduction_and_the_one_question(world, lang, confirmed):
    out = hd.analyse(None, 1, att.validate_document_findings(RAW), attachment_id=None, language=lang, confirmed=confirmed)
    t = sedi_copy.t
    pack = out["pack"]
    assert pack["name"] == "GELOPAIN 400" and pack["generic"] == "Ibuprofen" and pack["strength"] == "400 mg"
    assert "Ibuprofen" in pack["facts"] and "400 mg" in pack["facts"] and "Jaber Ebne Hayyan" in pack["facts"]
    assert "a pain and fever reliever" in pack["intro"] and "medlineplus.gov" not in pack["intro"]  # R-174: the pages are kept, not shown
    assert pack["question"] == t("doc.analysis.pack.ask", lang)
    assert out["head"] == t("doc.analysis.pack.head", lang, name="GELOPAIN 400")
    assert t("doc.analysis.pack.saved" if confirmed else "doc.analysis.pack.saved_pending", lang) in out["text"]
    assert out["text"].rstrip().endswith(t("doc.analysis.pack.ask", lang))
    assert len(out["medications"]) == 1  # one medicine, not "2 medicines"
    assert sedi_copy.t("doc.analysis.rx", lang, n=2, names="x") not in out["text"]
    assert world.asked == ["Ibuprofen"]  # only the NAME leaves (the generic when printed)


@pytest.mark.parametrize("lang", LANGS)
def test_no_disclaimer_sentence_and_no_dose_advice_in_the_card(world, lang):
    out = hd.analyse(None, 1, att.validate_document_findings(RAW), attachment_id=None, language=lang, confirmed=True)
    text = out["text"].lower()
    for banned in ("تفسیر پزشکی نمی", "do not interpret", "ولا أفسّره", "mg per", "take 1", "هر ۸ ساعت"):
        assert banned.lower() not in text, banned


@pytest.mark.parametrize("breaker", ["none", "unrecognised", "error"])
def test_when_the_introduction_fails_the_card_still_works(world, monkeypatch, breaker):
    if breaker == "none":
        monkeypatch.setattr(db_, "lookup", lambda name, lang, client=None: None)
    elif breaker == "unrecognised":
        monkeypatch.setattr(db_, "lookup", lambda name, lang, client=None: db_.DrugBrief(recognized=False))
    else:
        def boom(name, lang, client=None):
            raise RuntimeError("down")
        monkeypatch.setattr(db_, "lookup", boom)
    out = hd.analyse(None, 1, att.validate_document_findings(RAW), attachment_id=None, language="fa", confirmed=True)
    assert out["pack"]["intro"] == sedi_copy.t("doc.analysis.pack.intro_none", "fa") and out["pack"]["question"]


def test_the_pack_offers_the_medication_times_suggestion_like_any_medicine(world):
    out = hd.analyse(None, 1, att.validate_document_findings(RAW), attachment_id=None, language="fa", confirmed=True)
    assert {"kind": "medication_times", "names": ["GELOPAIN 400"]} in out["suggestions"]


# ---- memory: a pack is not a prescription ------------------------------------------------------------------------------------------------------------
def test_a_pack_goes_to_medicines_shown_and_never_to_prescribed_medications(monkeypatch):
    written: dict[str, str] = {}
    forgotten: list[str] = []
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(mw, "write_fact", lambda db, uid, domain, key, value, **kw: written.__setitem__(key, value))
    monkeypatch.setattr(mw, "delete_fact", lambda db, uid, domain, key, **kw: forgotten.append(key))
    docs = [
        {"type": "medicine_package", "date": "2026-12-10", "findings": [], "medications": ["GELOPAIN 400"], "details": [{"name": "GELOPAIN 400", "strength": "400 mg", "form": "tablet"}],
         "package": {"brand": "GELOPAIN 400", "generic": "Ibuprofen", "strength": "400 mg", "form": "tablet", "maker": "x"}},
        {"type": "prescription", "date": "2026-11-02", "findings": [], "medications": ["Metformin"], "details": [{"name": "Metformin", "strength": "500 mg"}]},
    ]
    done = hd._sync_picture(None, 1, docs)
    assert done["medicines_shown"] is True and "GELOPAIN 400 (Ibuprofen), 400 mg tablet [2026-12-10]" in written["medicines_shown"]
    assert "GELOPAIN" not in written["prescribed_medications"] and "Metformin" in written["prescribed_medications"]


def test_forgetting_the_only_pack_clears_the_fact(monkeypatch):
    forgotten: list[str] = []
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(mw, "write_fact", lambda *a, **k: None)
    monkeypatch.setattr(mw, "delete_fact", lambda db, uid, domain, key, **kw: forgotten.append(key))
    hd._sync_picture(None, 1, [])
    assert "medicines_shown" in forgotten


def test_the_new_fact_key_is_in_the_memory_contract():
    from backend.app.services.memory.memory_contract import ALLOWED_KEYS, I6_USER_STATED_HEALTH_KEYS

    assert "medicines_shown" in ALLOWED_KEYS["medical"] and ("medical", "medicines_shown") in I6_USER_STATED_HEALTH_KEYS


def test_the_vision_prompt_knows_the_pack_type_and_forbids_two_medicines():
    assert "medicine_package" in att._ANALYZE_PROMPT and "never list the brand and the generic name as two medicines" in att._ANALYZE_PROMPT


# ---- Codex P2, PR 289: the confirmation path itself (not only _sync_picture with hand-made documents) ------------------------------------------------
def test_confirming_a_pack_records_it_in_medicines_shown(monkeypatch):
    written: dict[str, str] = {}
    forgotten: list[str] = []
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(mw, "write_fact", lambda db, uid, domain, key, value, **kw: written.__setitem__(key, value))
    monkeypatch.setattr(mw, "delete_fact", lambda db, uid, domain, key, **kw: forgotten.append(key))
    monkeypatch.setattr(hd, "_previous_docs", lambda db, uid, exclude: [])
    from backend.app.services.care_state import conditions

    monkeypatch.setattr(conditions, "document_support", lambda *a, **k: None)
    done = hd.record_into_picture(None, 1, att.validate_document_findings(RAW), attachment_id=5)
    assert done["medicines_shown"] is True and written["medicines_shown"].startswith("GELOPAIN 400 (Ibuprofen), 400 mg tablet [")
    assert "medicines_shown" not in forgotten and "prescribed_medications" in forgotten  # a pack is never a prescription
