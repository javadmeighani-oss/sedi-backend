"""R-171 D1b: a read prescription = the printed list of medicines (strength / frequency exactly as printed), a duplicate check, a direct-name allergy check and
which medicines are already among the user's reminders. No dose advice, no model call, fail-open. DB-less: the pill registry and the stated allergies are fakes."""
from __future__ import annotations

import pytest

from backend.app import sedi_copy
from backend.app.services.i7 import attachments as att
from backend.app.services.i7 import health_documents as hd
from backend.app.services.i7 import prescription_review as rv

LANGS = ["fa", "ar", "en"]


@pytest.fixture()
def world(monkeypatch):
    from backend.app.services.i8 import plan_composer as pc
    from backend.app.services.medication_care import pill_registry as pr

    w = type("W", (), {})()
    w.pills, w.answers = [], {}
    monkeypatch.setattr(pr, "existing_pills", lambda db, uid: list(w.pills))
    monkeypatch.setattr(pc, "read_answers", lambda db, uid: (dict(w.answers), False))
    monkeypatch.setattr(hd, "_previous_docs", lambda db, uid, exclude: [])
    return w


RX = {
    "document_type": "prescription", "summary": "x", "date": "2026-11-02", "findings": [],
    "medications": ["Metformin", "Atorvastatin", "Metformin"],
    "medication_details": [
        {"name": "Metformin", "strength": "500 mg", "form": "tablet", "frequency": "twice a day", "duration": "30 days"},
        {"name": "Atorvastatin", "strength": "20 mg", "form": "", "frequency": "at night", "duration": ""},
        {"name": "Metformin", "strength": "500 mg", "form": "", "frequency": "", "duration": ""},
    ],
}


def test_the_printed_details_are_normalised_and_bounded():
    d = rv.details_of(RX)
    assert [x["name"] for x in d] == ["Metformin", "Atorvastatin", "Metformin"] and d[0]["strength"] == "500 mg"
    old = rv.details_of({"medications": ["Aspirin", "  "]})  # an older reading without details still works
    assert old == [{"name": "Aspirin", "strength": "", "form": "", "frequency": "", "duration": ""}]
    assert len(rv.details_of({"medication_details": [{"name": f"m{i}"} for i in range(40)]})) == rv.MAX_DETAILS
    assert rv.details_of({"medication_details": ["x", {"name": ""}, None]}) == []


@pytest.mark.parametrize("lang", LANGS)
def test_each_medicine_is_listed_exactly_as_printed(world, lang):
    out = hd.analyse(None, 1, RX, attachment_id=None, language=lang, confirmed=True)
    assert "• Metformin — 500 mg" in out["text"] and "twice a day" in out["text"] and "20 mg" in out["text"]
    assert "30 days" in out["text"]


@pytest.mark.parametrize("lang", LANGS)
def test_a_repeated_medicine_is_pointed_out_not_decided(world, lang):
    out = hd.analyse(None, 1, RX, attachment_id=None, language=lang, confirmed=True)
    assert sedi_copy.t("doc.analysis.rx.duplicate", lang, name="Metformin") in out["text"]
    dups = [a for a in out["alerts"] if a["kind"] == "duplicate"]
    assert [(a["kind"], a["name"]) for a in dups] == [("duplicate", "Metformin")]
    assert [m["name"] for m in out["medications"]].count("Metformin") == 2  # the card still shows what was printed


@pytest.mark.parametrize("lang", LANGS)
def test_the_name_of_a_stated_allergy_is_flagged_by_direct_match_only(world, lang):
    world.answers = {"allergies": "penicillin, nuts"}
    doc = {**RX, "medication_details": [{"name": "Penicillin V", "strength": "500 mg"}], "medications": ["Penicillin V"]}
    out = hd.analyse(None, 1, doc, attachment_id=None, language=lang, confirmed=True)
    assert sedi_copy.t("doc.analysis.rx.allergy", lang, name="Penicillin V", allergy="penicillin") in out["text"]
    # a different drug of the same class is NOT claimed to be an allergy match (no cross-reactivity claims of our own)
    other = {**RX, "medication_details": [{"name": "Amoxicillin"}], "medications": ["Amoxicillin"]}
    assert not [a for a in hd.analyse(None, 1, other, attachment_id=None, language=lang, confirmed=True)["alerts"] if a["kind"] == "allergy"]


@pytest.mark.parametrize("answer", ["ندارم", "none", "No", "هیچی", ""])
def test_no_allergy_means_no_allergy_check(world, answer):
    world.answers = {"allergies": answer}
    doc = {**RX, "medication_details": [{"name": "Penicillin V"}], "medications": ["Penicillin V"]}
    assert not [a for a in hd.analyse(None, 1, doc, attachment_id=None, language="en", confirmed=True)["alerts"] if a["kind"] == "allergy"]


@pytest.mark.parametrize("lang", LANGS)
def test_a_medicine_already_in_the_reminders_is_named_and_the_others_are_new(world, lang):
    world.pills = [{"kind": "med", "id": 1, "name": "Metformin 500 mg", "times": ["08:00"], "rule": None}]
    out = hd.analyse(None, 1, RX, attachment_id=None, language=lang, confirmed=True)
    states = {m["name"]: m["state"] for m in out["medications"]}
    assert states["Metformin"] == "tracked" and states["Atorvastatin"] == "new"
    assert sedi_copy.t("doc.analysis.rx.tracked", lang, names="Metformin") in out["text"]


def test_a_different_strength_is_not_the_same_pill(world):
    world.pills = [{"kind": "med", "id": 1, "name": "Metformin 1000 mg", "times": [], "rule": None}]
    doc = {**RX, "medications": ["Metformin 500 mg"], "medication_details": [{"name": "Metformin 500 mg"}]}
    assert hd.analyse(None, 1, doc, attachment_id=None, language="en", confirmed=True)["medications"][0]["state"] == "new"


def test_the_review_is_fail_open(monkeypatch):
    from backend.app.services.medication_care import pill_registry as pr

    monkeypatch.setattr(pr, "existing_pills", lambda db, uid: (_ for _ in ()).throw(RuntimeError("db down")))
    monkeypatch.setattr(hd, "_previous_docs", lambda db, uid, exclude: [])
    out = hd.analyse(None, 1, RX, attachment_id=None, language="en", confirmed=True)
    assert "Metformin" in out["text"]  # the plain list survives; nothing is invented


def test_a_prescription_without_details_keeps_the_old_plain_text(world):
    doc = {"document_type": "prescription", "summary": "x", "date": "", "findings": [], "medications": ["Metformin 500", "Atorvastatin"]}
    out = hd.analyse(None, 1, doc, attachment_id=None, language="en", confirmed=True)
    assert out["text"].startswith("The prescription lists 2 medicines: Metformin 500, Atorvastatin.") and "—" not in out["text"]


def test_the_reader_keeps_bounded_details_and_fills_the_names():
    ok = att.validate_document_findings('{"document_type":"prescription","summary":"s","findings":[],"medications":[],"medication_details":[{"name":"Metformin","strength":"500 mg","frequency":"twice a day","extra":"x"},{"name":""},"bad"]}')
    assert ok["medications"] == ["Metformin"] and ok["medication_details"] == [{"name": "Metformin", "strength": "500 mg", "form": "", "frequency": "twice a day", "duration": ""}]
    plain = att.validate_document_findings('{"document_type":"prescription","summary":"s","findings":[],"medications":["A"]}')
    assert plain["medication_details"] == []


class _Facts:
    written: dict = {}


def test_the_picture_keeps_strength_and_frequency_as_printed(monkeypatch):
    import backend.app.services.i6.memory_writes as mw

    f = _Facts()
    f.written = {}
    monkeypatch.setattr(mw, "write_fact", lambda db, uid, domain, key, value, **kw: f.written.__setitem__(key, value))
    monkeypatch.setattr(mw, "delete_fact", lambda db, uid, domain, key, **kw: None)
    doc = {"date": "2026-11-02", "type": "prescription", "findings": [], "medications": ["Metformin", "Atorvastatin"],
           "details": [{"name": "Metformin", "strength": "500 mg", "frequency": "twice a day"}]}
    hd._sync_picture(None, 1, [doc])
    assert f.written["prescribed_medications"].startswith("Metformin 500 mg, twice a day") and "Atorvastatin" in f.written["prescribed_medications"]


def test_the_new_texts_exist_in_three_languages():
    for key in ("doc.analysis.rx.line", "doc.analysis.rx.duplicate", "doc.analysis.rx.allergy", "doc.analysis.rx.tracked"):
        for lang in LANGS:
            assert sedi_copy.t(key, lang, name="X", detail="", allergy="y", names="Z").strip()


@pytest.mark.parametrize("lang", LANGS)
def test_the_app_gets_the_warning_sentences_and_the_saved_note(world, lang):
    out = hd.analyse(None, 1, RX, attachment_id=None, language=lang, confirmed=False)
    dup = [a for a in out["alerts"] if a["kind"] == "duplicate"][0]
    assert dup["text"] == sedi_copy.t("doc.analysis.rx.duplicate", lang, name="Metformin")
    assert out["notes"] == [sedi_copy.t("doc.analysis.rx.pending", lang)]


# ---- Codex round 1 (PR 286) ----------------------------------------------------------------------------------------------------------------------
def _rx(*rows):
    return {"document_type": "prescription", "summary": "x", "date": "2026-11-02", "findings": [], "medications": [r["name"] for r in rows], "medication_details": list(rows)}


def test_the_printed_strength_is_part_of_the_identity(world):
    world.pills = [{"kind": "med", "id": 1, "name": "Metformin 1000 mg", "times": [], "rule": None}]
    out = hd.analyse(None, 1, _rx({"name": "Metformin", "strength": "500 mg"}), attachment_id=None, language="en", confirmed=True)
    assert out["medications"][0]["state"] == "new"  # the strength came in its own field, it still counts (Codex P1)
    world.pills = [{"kind": "med", "id": 1, "name": "Metformin 500 mg", "times": [], "rule": None}]
    out = hd.analyse(None, 1, _rx({"name": "Metformin", "strength": "500 mg"}), attachment_id=None, language="en", confirmed=True)
    assert out["medications"][0]["state"] == "tracked"


def test_two_strengths_of_one_medicine_are_not_a_duplicate(world):
    out = hd.analyse(None, 1, _rx({"name": "Metformin", "strength": "500 mg"}, {"name": "Metformin", "strength": "1000 mg"}), attachment_id=None, language="en", confirmed=True)
    assert out["alerts"] == [] and [m["state"] for m in out["medications"]] == ["new", "new"]


def test_each_printed_row_has_its_own_state_even_with_the_same_name(world):
    world.pills = [{"kind": "med", "id": 1, "name": "Metformin 500 mg", "times": [], "rule": None}]
    out = hd.analyse(None, 1, _rx({"name": "Metformin", "strength": "500 mg"}, {"name": "Metformin", "strength": "1000 mg"}), attachment_id=None, language="en", confirmed=True)
    assert [m["state"] for m in out["medications"]] == ["tracked", "new"]


def test_a_multiword_allergy_needs_all_its_words_in_the_name(world):
    world.answers = {"allergies": "Vitamin C"}
    d_hit = hd.analyse(None, 1, _rx({"name": "Vitamin C 500"}), attachment_id=None, language="en", confirmed=True)
    d_miss = hd.analyse(None, 1, _rx({"name": "Vitamin D3"}), attachment_id=None, language="en", confirmed=True)
    assert [a["kind"] for a in d_hit["alerts"]] == ["allergy"] and d_miss["alerts"] == []  # Codex P2: a shared word is not an allergy match


def test_several_stated_allergies_are_separate_phrases(world):
    world.answers = {"allergies": "penicillin، sulfa and nuts"}
    out = hd.analyse(None, 1, _rx({"name": "Sulfa drug X"}), attachment_id=None, language="en", confirmed=True)
    assert [(a["kind"], a["allergy"]) for a in out["alerts"]] == [("allergy", "sulfa")]


def test_the_picture_keeps_every_distinct_printed_row_of_a_prescription(monkeypatch):
    import backend.app.services.i6.memory_writes as mw

    got = {}
    monkeypatch.setattr(mw, "write_fact", lambda db, uid, domain, key, value, **kw: got.__setitem__(key, value))
    monkeypatch.setattr(mw, "delete_fact", lambda db, uid, domain, key, **kw: None)
    doc = {"date": "2026-11-02", "type": "prescription", "findings": [], "medications": ["Metformin", "Metformin"],
           "details": [{"name": "Metformin", "strength": "500 mg", "frequency": "morning"}, {"name": "Metformin", "strength": "500 mg", "frequency": "night"}]}
    hd._sync_picture(None, 1, [doc])
    assert "morning" in got["prescribed_medications"] and "night" in got["prescribed_medications"]  # Codex P2
    older = {"date": "2026-01-01", "type": "prescription", "findings": [], "medications": ["Metformin 500 mg"], "details": []}
    hd._sync_picture(None, 1, [doc, older])
    assert got["prescribed_medications"].count("Metformin") == 2  # the older document's same medicine is not repeated
