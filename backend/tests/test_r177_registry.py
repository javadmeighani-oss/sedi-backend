"""R-177 step A: the quality gate of the reviewed medicine / supplement registry (data, not catalog copy)."""
import re

import pytest

from backend.app.services.medication_care import medicine_answer as ma
from backend.app.services.medication_care import otc_knowledge as kb
from backend.app.services.medication_care import registry_data as rd

LANGS = ["fa", "ar", "en"]
ENTRIES = kb.all_entries()
_DOSE = re.compile(r"\b(?:mg|mcg|ml|iu|dose|doses|dosage|tablets?|capsules?|grams?|daily|twice|thrice|hourly|weekly)\b|"
                   r"دوز|جرعه|جرعة|میلی|میکرو(?!ب)|گرم|روزی|هر روز|دو بار|سه بار|بار در|يومي|مرتين|ثلاث مرات|كل \S+ ساعات", re.I)
_INSTRUCT = re.compile(r"\b(?:stop|start|discontinue|quit|skip|double)\s+(?:taking|using|it|the)\b|قطع کن|متوقف کن|شروع کن|أوقف|ضاعف", re.I)


def _texts(e):
    for lang in LANGS:
        yield lang, e.text("what", lang)
        yield lang, e.text("care", lang)


def test_registry_has_the_planned_size_and_unique_keys():
    keys = [e.key for e in ENTRIES]
    assert len(keys) == len(set(keys)) and len(ENTRIES) >= 38
    assert sum(1 for e in ENTRIES if e.kind == "med") >= 26 and sum(1 for e in ENTRIES if e.kind == "supp") >= 12


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda e: e.key)
def test_every_entry_has_all_three_languages_and_no_dose_or_instruction(entry):
    for lang, text in _texts(entry):
        assert text.strip() and "~" not in text and "{" not in text, (entry.key, lang)
        assert not _DOSE.search(text), (entry.key, lang, text)
        assert not _INSTRUCT.search(text), (entry.key, lang, text)
        words = text.split()
        assert not any(a == b and len(a) > 1 for a, b in zip(words, words[1:])), (entry.key, lang, "repeated word")


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda e: e.key)
def test_script_hygiene_per_language(entry):
    fa_what, fa_care = entry.text("what", "fa"), entry.text("care", "fa")
    for t in (fa_what, fa_care):
        assert "ي" not in t and "ك" not in t, (entry.key, "Arabic letter in Persian")  # Persian Yeh / Kaf only
        assert not re.search(r"\bمی (?=\S)|\bنمی (?=\S)", t), (entry.key, "missing half-space after می")
    for t in (entry.text("what", "ar"), entry.text("care", "ar")):
        assert "ی" not in t and "ک" not in t, (entry.key, "Persian letter in Arabic")  # Arabic Yeh / Kaf only


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda e: e.key)
def test_each_alias_finds_its_own_entry(entry):
    for alias in entry.aliases:
        assert kb.find(alias).key == entry.key, (entry.key, alias)


def test_names_that_are_not_registry_medicines_are_not_claimed():
    for name in ("Doctors", "Ironman", "آهنگ", "Zyzzyva", "قرص روی کمر", "orso", ""):
        assert kb.find(name) is None or name == "قرص روی کمر"


def test_suit_categories_are_known_to_the_symptom_reader():
    known = {"headache", "tooth", "period", "stomach", "cold", "muscle", "allergy", "bowel", "sleep"}
    for e in ENTRIES:
        assert e.suits <= known, e.key


@pytest.mark.parametrize("text, cat", [
    ("آلرژی دارم", "allergy"), ("عطسه می‌کنم", "allergy"), ("I have hay fever", "allergy"), ("لدي حساسية", "allergy"),
    ("اسهال دارم", "bowel"), ("یبوست دارم", "bowel"), ("I have diarrhoea", "bowel"), ("لدي إسهال", "bowel"),
    ("بی‌خوابی دارم", "sleep"), ("I can't sleep", "sleep"), ("عندي أرق", "sleep"),
])
def test_new_symptom_categories_are_understood(text, cat):
    assert ma.category_of(text) == cat


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("cat", ["allergy", "bowel", "sleep"])
def test_new_categories_have_texts_in_the_catalog(cat, lang):
    from backend.app import sedi_copy

    for key in ("symptom", "care", "q"):
        assert sedi_copy.t(f"medpack.{key}.{cat}", lang).strip()


def test_sick_flow_with_a_supplement_and_a_long_term_medicine_stays_honest(monkeypatch):
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: None)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})
    r = ma.compose_sick(None, 1, "Melatonin", "", "بی‌خوابی دارم", "fa").text
    assert "هورمون خواب" in r and "انتخاب اول نیست" not in r
    r2 = ma.compose_sick(None, 1, "Metformin", "", "از صبح سردرد دارم", "fa").text
    assert "دیابت" in r2 and "انتخاب اول نیست" in r2
    r3 = ma.compose_sick(None, 1, "Cetirizine", "", "آلرژی دارم و عطسه می‌کنم", "fa").text
    assert "آنتی‌هیستامین" in r3 and "از مواردی است" in r3
