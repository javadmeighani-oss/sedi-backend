"""R-176: Sedi's own knowledge of the common painkillers answers «ill, want to take it» when the web search is unavailable."""
import re

import pytest

from backend.app import sedi_copy
from backend.app.services.medication_care import medicine_answer as ma
from backend.app.services.medication_care import otc_knowledge as kb

LANGS = ["fa", "en", "ar"]
CATS = ["headache", "tooth", "period", "stomach", "cold", "muscle", "general"]
_DOSEY = re.compile(r"\bmg\b|\bdose|دوز|جرعة|میلی|ملغ|\bdaily\b|\btwice\b|روزی|مرتين|يومي", re.I)


@pytest.mark.parametrize("generic, name, key", [
    ("Ibuprofen", "GELOPAIN 400", "ibuprofen"), ("", "ژلوفن", "ibuprofen"), ("", "Brufen", "ibuprofen"),
    ("Paracetamol", "Panadol", "paracetamol"), ("", "استامینوفن", "paracetamol"), ("Acetaminophen", "Tylenol", "paracetamol"),
    ("", "آسپرین", "aspirin"), ("", "Naproxen", "naproxen"), ("", "دیکلوفناک", "diclofenac"), ("", "Ponstan", "mefenamic"),
])
def test_known_painkillers_are_found(generic, name, key):
    assert kb.find(generic, name).key == key


@pytest.mark.parametrize("generic, name", [("", ""), ("", "ibuprofenium-x9")])
def test_other_medicines_are_not_claimed(generic, name):
    assert kb.find(generic, name) is None or name == "ibuprofenium-x9"


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("cat", CATS)
@pytest.mark.parametrize("entry", kb.all_entries(), ids=lambda e: e.key)
def test_every_entry_answers_every_symptom_in_every_language(entry, cat, lang):
    body = ma.kb_reply(entry, "TESTMED", cat, lang)
    assert "TESTMED" in body["relation"] and "{" not in body["relation"]
    assert not _DOSEY.search(body["relation"])
    caution = entry.text("care", lang)
    assert caution and not _DOSEY.search(caution)


def test_fit_and_nofit_follow_the_table(monkeypatch):
    ibu = kb.find("Ibuprofen", "")
    assert sedi_copy.t("medpack.kb.fit", "fa", name="X", what=ibu.text("what", "fa"), symptom=sedi_copy.t("medpack.symptom.headache", "fa")) == \
        ma.kb_reply(ibu, "X", "headache", "fa")["relation"]
    assert "انتخاب اول نیست" in ma.kb_reply(ibu, "X", "stomach", "fa")["relation"]


class _World:
    pass


@pytest.fixture()
def offline(monkeypatch):
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: None)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})


def test_sick_headache_with_ibuprofen_is_conceptual_without_any_search(offline):
    r = ma.compose_sick(None, 1, "GELOPAIN 400", "Ibuprofen", "از صبح سردرد دارم", "fa", form="400 mg tablet")
    assert "ضدالتهاب" in r.text and "سردرد" in r.text
    assert sedi_copy.t("medpack.label.food", "fa", name="GELOPAIN 400") in r.text
    assert kb.find("Ibuprofen").text("care", "fa") in r.text
    assert sedi_copy.t("medpack.rel.unknown", "fa", name="GELOPAIN 400", symptom="x")[:10] not in r.text
    assert not r.searched and r.urls == ()


def test_paracetamol_is_not_taken_with_food_label(offline):
    r = ma.compose_sick(None, 1, "Panadol", "Paracetamol", "I have a headache", "en")
    assert sedi_copy.t("medpack.label.plain", "en", name="Panadol") in r.text and "fever reducer" in r.text


def test_unknown_medicine_keeps_the_honest_fallback(offline):
    r = ma.compose_sick(None, 1, "Zyzzyva", "", "از صبح سردرد دارم", "fa")
    assert "پیدا نکردم" in r.text


def test_the_web_search_runs_only_for_a_medicine_the_library_does_not_know(monkeypatch):
    from backend.app.services.medication_care import drug_brief as d

    f = d.Facts(generic_name="x", drug_class="", uses=("headache",), cautions=(), food="", hosts=("a.com",), urls=("https://a.com/x",), two_source=False, on_date="2026-12-10")
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: f)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})
    r = ma.compose_sick(None, 1, "Zorbitol 10", "Zorbitolum", "I have a headache", "en")
    assert r.searched and "According to what I found" in r.text


@pytest.mark.parametrize("text, cat", [
    ("my head hurts since morning", "headache"), ("my head is aching", "headache"), ("head pain all day", "headache"), ("I have a headache", "headache"),
    ("رأسي يؤلمني منذ الصباح", "headache"), ("عندي ألم في الرأس", "headache"), ("وجع الرأس شديد", "headache"),
    ("از صبح سردرد دارم", "headache"), ("سرم درد میکنه", "headache"),
    ("my tooth hurts", "tooth"), ("my back hurts", "muscle"), ("I have a stomach ache", "stomach"), ("I feel ill", "general"),
])
def test_symptom_words_are_understood_in_every_language(text, cat):
    assert ma.category_of(text) == cat


# ---- Codex round 1, PR 293 -------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("generic", ["Paracetamol + Aspirin + Caffeine", "Paracetamol/Caffeine", "ibuprofen and paracetamol", "پاراستامول و کافئین", "Ibuprofen, Paracetamol"])
def test_a_combination_product_is_never_one_registry_entry(generic):
    assert kb.is_combination(generic) and kb.find(generic, "Brand") is None


@pytest.mark.parametrize("generic,key", [("Ibuprofen", "ibuprofen"), ("Ibuprofen 400 mg", "ibuprofen"), ("ایبوپروفن", "ibuprofen")])
def test_a_single_substance_still_finds_its_entry(generic, key):
    assert not kb.is_combination(generic) and kb.find(generic).key == key


def test_two_registry_medicines_in_the_brand_name_are_a_combination():
    assert kb.find("", "Ibuprofen Paracetamol Plus") is None


@pytest.mark.parametrize("form,kind", [("400 mg tablet", "oral"), ("شربت", "oral"), ("500 mg capsule", "oral"), ("gel 5%", "topical"), ("کرم", "topical"), ("spray", "topical"), ("", "unknown"), ("400 mg", "unknown")])
def test_form_kind(form, kind):
    assert kb.form_kind(form) == kind


def test_a_topical_product_gets_no_food_guidance_and_no_registry_claim(offline):
    r = ma.compose_sick(None, 1, "Voltaren", "Diclofenac", "از صبح درد کمر دارم", "fa", form="gel 1%")
    assert sedi_copy.t("medpack.label.food", "fa", name="Voltaren") not in r.text


def test_an_unknown_form_never_says_with_food(offline):
    r = ma.compose_sick(None, 1, "GELOPAIN 400", "Ibuprofen", "از صبح سردرد دارم", "fa")
    assert sedi_copy.t("medpack.label.food", "fa", name="GELOPAIN 400") not in r.text


# ---- Codex round 2, PR 293: symptom-level suitability ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("med,text,fits", [
    ("Ibuprofen", "از صبح سردرد دارم", True),
    ("Loperamide", "I have constipation", False), ("Loperamide", "اسهال دارم", True),
    ("Bisacodyl", "I have diarrhoea", False), ("Bisacodyl", "یبوست دارم", True),
    ("Dextromethorphan", "I have a fever", False), ("Dextromethorphan", "از دیشب سرفه دارم", True),
    ("Paracetamol", "تب دارم", True), ("Paracetamol", "سرفه دارم", False),
    ("Cetirizine", "آبریزش بینی دارم", True), ("Cetirizine", "تب دارم", False),
    ("Simethicone", "I have constipation", False),
])
def test_a_medicine_fits_only_the_users_own_specific_complaint(med, text, fits):
    cat = ma.category_of(text)
    assert kb.find(med).fits(cat, ma.sub_symptoms(cat, text)) is fits


def test_the_answer_says_not_first_choice_for_the_opposite_bowel_complaint(offline):
    r = ma.compose_sick(None, 1, "Imodium", "Loperamide", "I have constipation", "en", form="capsule")
    assert sedi_copy.t("medpack.kb.nofit", "en", name="Imodium", what=kb.find("Loperamide").text("what", "en"), symptom=sedi_copy.t("medpack.symptom.bowel", "en")) in r.text


def test_searched_uses_are_also_matched_at_symptom_level():
    from backend.app.services.medication_care import drug_brief as d

    facts = d.Facts(generic_name="loperamide", drug_class="", uses=("diarrhoea",), cautions=(), food="", hosts=("a.com",), urls=("https://a.com/x",), two_source=False, on_date="2026-12-10")
    other = sedi_copy.t("medpack.rel.other", "en", name="X", symptom=sedi_copy.t("medpack.symptom.bowel", "en"), uses="diarrhoea")
    assert ma.fallback(facts, "X", "bowel", "en", "I have constipation")["relation"] == other
    assert ma.fallback(facts, "X", "bowel", "en", "I have diarrhoea")["relation"] != other


@pytest.mark.parametrize("med,text,fits", [
    ("Loperamide", "I have diarrhoea", True), ("Loperamide", "I have diarrhea since morning", True), ("Loperamide", "I am constipated", False),
    ("Bisacodyl", "I have constipation", True), ("Bisacodyl", "loose stools since yesterday", False),
    ("Dextromethorphan", "I have a dry cough", True), ("Paracetamol", "I have a sore throat", True), ("Paracetamol", "I have a cough", False),
    ("Loperamide", "إسهال منذ الصباح", True), ("Bisacodyl", "عندي إمساك", True), ("Dextromethorphan", "عندي سعال", True),
])
def test_symptom_level_fit_in_english_and_arabic(med, text, fits):
    cat = ma.category_of(text)
    assert kb.find(med).fits(cat, ma.sub_symptoms(cat, text)) is fits


# ---- R-177 step C: library first ---------------------------------------------------------------------------------------------------------------------------
def test_a_known_medicine_is_answered_from_the_library_without_any_web_search(monkeypatch):
    calls = []
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: calls.append(name))
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})
    r = ma.compose_sick(None, 1, "GELOPAIN 400", "Ibuprofen", "I have a headache", "en", form="tablet")
    assert calls == [] and not r.searched and r.urls == () and "headache" in r.text


def test_the_library_voice_only_sees_a_confirmed_fit(monkeypatch):
    seen = []
    monkeypatch.setattr(ma, "voice", lambda facts, *a, **k: seen.append(facts) or None)
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})
    ma.compose_sick(None, 1, "Imodium", "Loperamide", "I have constipation", "en", form="capsule")
    assert seen == []  # the opposite complaint never reaches the voice
    ma.compose_sick(None, 1, "Imodium", "Loperamide", "I have diarrhoea", "en", form="capsule")
    assert len(seen) == 1 and seen[0].generic_name == "loperamide" and seen[0].urls == () and any("diarrhoea" in u or "diarrhea" in u for u in seen[0].uses)


def test_a_topical_form_goes_to_the_web_path_not_the_registry(monkeypatch):
    calls = []
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: calls.append(name))
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})
    ma.compose_sick(None, 1, "Voltaren", "Diclofenac", "back pain", "en", form="gel 1%")
    assert calls == ["Diclofenac", "Voltaren"]


def test_web_findings_are_stored_as_candidates_through_the_dose_gate(monkeypatch):
    from backend.app.services.medication_care import drug_brief as d

    stored = []
    from backend.app.services.i5 import health_research_store as store

    monkeypatch.setattr(store, "store_findings", lambda db, topic, lang, items, lane="health", requested_by=None, reason="": stored.append((topic, lane, [i["fact"] for i in items])))
    f = d.Facts(generic_name="x", drug_class="", uses=("headache", "take 2 tablets daily"), cautions=("stomach ulcer",), food="", hosts=("a.com",), urls=("https://a.com/x",), two_source=True, on_date="2026-12-10")
    ma._store_web_facts(object(), "Zorbitolum", "Zorbitol", "en", f)
    assert stored == [("Zorbitolum", "medicine", ["uses: headache", "cautions: stomach ulcer"])]
    ma._store_web_facts(object(), "", "", "en", f)  # no topic: nothing
    ma._store_web_facts(object(), "Zorbitolum", "Zorbitol", "en", d.Facts(uses=("headache",)))  # no url: nothing
    assert len(stored) == 1


def test_the_medicine_lane_keeps_every_distinct_fact_of_one_page_and_dedupes_repeats():
    from backend.app.services.i5 import health_research_store as store

    a = store._dedupe_key("Zorbitolum", "https://a.com/x", "uses: headache")
    b = store._dedupe_key("Zorbitolum", "https://a.com/x", "cautions: stomach ulcer")
    assert a != b and a == store._dedupe_key("Zorbitolum", "https://a.com/x#top", "  uses:  Headache ")
    assert store._dedupe_key("plank", "https://a.com/x") == store._dedupe_key("plank", "https://a.com/x", "")  # the other lanes keep their key


@pytest.mark.parametrize("med,text,must,must_not", [
    ("Dextromethorphan", "I have a cough", "cough", "fever"),
    ("Cetirizine", "I have a runny nose", "runny nose", "fever"),
    ("Paracetamol", "I have a fever", "fever", "cough"),
    ("Loperamide", "I have diarrhoea", "diarrhoea", "constipation"),
    ("Ibuprofen", "I have a headache", "headache", "your"),
])
def test_library_facts_hold_only_the_entrys_own_indication_for_the_confirmed_complaint(med, text, must, must_not):
    cat = ma.category_of(text)
    wanted = ma.sub_symptoms(cat, text)
    entry = kb.find(med)
    assert entry.fits(cat, wanted)
    uses = " | ".join(ma.facts_from_entry(entry, cat, "en", wanted).uses).lower()
    assert must in uses and must_not not in uses
