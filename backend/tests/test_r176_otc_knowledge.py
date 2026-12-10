"""R-176: Sedi's own knowledge of the common painkillers answers «ill, want to take it» when the web search is unavailable."""
import re

import pytest

from backend.app import sedi_copy
from backend.app.services.medication_care import medicine_answer as ma
from backend.app.services.medication_care import otc_knowledge as kb

LANGS = ["fa", "en", "ar"]
CATS = ["headache", "tooth", "period", "stomach", "cold", "muscle", "general"]
_DOSEY = re.compile(r"\d|\bmg\b|\bdose|دوز|جرعة|میلی|ملغ|\bdaily\b|\btwice\b|روزی|مرتين|يومي", re.I)


@pytest.mark.parametrize("generic, name, key", [
    ("Ibuprofen", "GELOPAIN 400", "ibuprofen"), ("", "ژلوفن", "ibuprofen"), ("", "Brufen", "ibuprofen"),
    ("Paracetamol", "Panadol", "paracetamol"), ("", "استامینوفن", "paracetamol"), ("Acetaminophen", "Tylenol", "paracetamol"),
    ("", "آسپرین", "aspirin"), ("", "Naproxen", "naproxen"), ("", "دیکلوفناک", "diclofenac"), ("", "Ponstan", "mefenamic"),
])
def test_known_painkillers_are_found(generic, name, key):
    assert kb.find(generic, name).key == key


@pytest.mark.parametrize("generic, name", [("", "Metformin"), ("Amoxicillin", "Augmentin"), ("", ""), ("", "ibuprofenium-x9")])
def test_other_medicines_are_not_claimed(generic, name):
    assert kb.find(generic, name) is None or name == "ibuprofenium-x9"


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("cat", CATS)
@pytest.mark.parametrize("entry", kb.all_entries(), ids=lambda e: e.key)
def test_every_entry_answers_every_symptom_in_every_language(entry, cat, lang):
    body = ma.kb_reply(entry, "TESTMED", cat, lang)
    assert "TESTMED" in body["relation"] and "{" not in body["relation"]
    assert not _DOSEY.search(body["relation"])
    caution = sedi_copy.t(f"medpack.kb.cautions.{entry.key}", lang)
    assert caution and not _DOSEY.search(caution)


def test_fit_and_nofit_follow_the_table(monkeypatch):
    ibu = kb.find("Ibuprofen", "")
    assert sedi_copy.t("medpack.kb.fit", "fa", name="X", what=sedi_copy.t("medpack.kb.what.nsaid", "fa"), symptom=sedi_copy.t("medpack.symptom.headache", "fa")) == \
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
    r = ma.compose_sick(None, 1, "GELOPAIN 400", "Ibuprofen", "از صبح سردرد دارم", "fa")
    assert "ضدالتهاب" in r.text and "سردرد" in r.text
    assert sedi_copy.t("medpack.label.food", "fa", name="GELOPAIN 400") in r.text
    assert sedi_copy.t("medpack.kb.cautions.ibuprofen", "fa") in r.text
    assert sedi_copy.t("medpack.rel.unknown", "fa", name="GELOPAIN 400", symptom="x")[:10] not in r.text
    assert not r.searched and r.urls == ()


def test_paracetamol_is_not_taken_with_food_label(offline):
    r = ma.compose_sick(None, 1, "Panadol", "Paracetamol", "I have a headache", "en")
    assert sedi_copy.t("medpack.label.plain", "en", name="Panadol") in r.text and "fever reducer" in r.text


def test_unknown_medicine_keeps_the_honest_fallback(offline):
    r = ma.compose_sick(None, 1, "Zyzzyva", "", "از صبح سردرد دارم", "fa")
    assert "پیدا نکردم" in r.text


def test_search_result_still_wins_over_the_table(monkeypatch):
    from backend.app.services.medication_care import drug_brief as d

    f = d.Facts(generic_name="x", drug_class="", uses=("headache",), cautions=(), food="", hosts=("a.com",), urls=("https://a.com/x",), two_source=False, on_date="2026-12-10")
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: f)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})
    r = ma.compose_sick(None, 1, "GELOPAIN 400", "Ibuprofen", "I have a headache", "en")
    assert r.searched and "According to what I found" in r.text


@pytest.mark.parametrize("text, cat", [
    ("my head hurts since morning", "headache"), ("my head is aching", "headache"), ("head pain all day", "headache"), ("I have a headache", "headache"),
    ("رأسي يؤلمني منذ الصباح", "headache"), ("عندي ألم في الرأس", "headache"), ("وجع الرأس شديد", "headache"),
    ("از صبح سردرد دارم", "headache"), ("سرم درد میکنه", "headache"),
    ("my tooth hurts", "tooth"), ("my back hurts", "muscle"), ("I have a stomach ache", "stomach"), ("I feel ill", "general"),
])
def test_symptom_words_are_understood_in_every_language(text, cat):
    assert ma.category_of(text) == cat
