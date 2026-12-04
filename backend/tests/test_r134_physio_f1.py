"""R-134 F1 (Javad 2026-12-05, D-648/D-651): physiotherapy foundation - the anatomy model of the musculoskeletal regions (i8/anatomy.py) and the
red-flag guard of the msk care journey (care_journey/msk_guard.py + its hook in care_journey/journey.py). Matrix: regions x languages x life
stages x sexes; red flags x languages x negatives."""
import itertools

import pytest

from backend.app import sedi_copy
from backend.app.services.care_journey import journey, msk_guard
from backend.app.services.i8 import anatomy, body_model

LANGS = ("fa", "ar", "en")


# --- the model is complete ------------------------------------------------------------------------------------------------------------------
def test_every_structure_and_region_has_a_name_in_three_languages():
    for region, kinds in anatomy.STRUCTURES.items():
        for lang in LANGS:
            assert anatomy.region_name(region, lang) != region
        for ids in kinds.values():
            for sid in ids:
                assert sedi_copy.has(f"anatomy.structure.{sid}") or sedi_copy.has(f"body.muscle.{sid}"), sid
                for lang in LANGS:
                    assert anatomy.structure_name(sid, lang) != sid


def test_every_note_key_used_exists_and_every_kind_has_a_template():
    keys = {k for ks in anatomy.STAGE_SEX_NOTES.values() for k in ks}
    for k in keys:
        assert sedi_copy.has(f"anatomy.note.{k}"), k
    for kind in anatomy.KINDS:
        assert sedi_copy.has(f"anatomy.kind.{kind}")
    for region in anatomy.REGIONS:
        assert sedi_copy.has(f"anatomy.overview.{region}")
        assert set(anatomy.STRUCTURES[region]) <= set(anatomy.KINDS)


def test_regions_cover_the_first_four_and_each_has_bones_and_muscles():
    assert anatomy.REGIONS == ("knee", "low_back", "neck", "shoulder")
    for region in anatomy.REGIONS:
        assert anatomy.STRUCTURES[region]["bones"] and anatomy.STRUCTURES[region]["muscles"]


# --- finding the region (R-065: matrix of wording x language) ----------------------------------------------------------------------------------
@pytest.mark.parametrize("text, region", [
    ("زانوم درد می‌کند", "knee"), ("درد زانو دارم", "knee"), ("my knee hurts when I climb stairs", "knee"), ("ركبتي تؤلمني", "knee"),
    ("کمر درد دارم", "low_back"), ("کمردرد شدید", "low_back"), ("I have lower back pain", "low_back"), ("ألم أسفل الظهر", "low_back"),
    ("گردنم خشک شده", "neck"), ("my neck is stiff", "neck"), ("ألم في الرقبة", "neck"),
    ("شانه‌ام درد می‌کند", "shoulder"), ("کتفم درد می‌کند", "shoulder"), ("rotator cuff injury", "shoulder"), ("ألم في الكتف", "shoulder"),
])
def test_find_region_in_three_languages(text, region):
    assert anatomy.find_region(text) == region


@pytest.mark.parametrize("text", ["", "سلام", "چطوری؟", "hello there", "کمرنگ", None])
def test_find_region_is_none_without_a_region(text):
    assert anatomy.find_region(text) is None


def test_find_region_never_raises_on_garbage():
    assert anatomy.find_region(12345) is None  # type: ignore[arg-type]


# --- life stage x sex notes -----------------------------------------------------------------------------------------------------------------------
def test_notes_for_every_stage_and_unknown_sex_has_no_duplicates():
    for stage in body_model.STAGES:
        notes = anatomy.notes_for(stage, None)
        assert notes and len(notes) == len(set(notes))


def test_notes_follow_the_life_stage_and_sex():
    assert "growth_plates" in anatomy.notes_for("child", "male") and "growth_plates" in anatomy.notes_for("teen", "female")
    assert "peak_bone" in anatomy.notes_for("adult", "male")
    assert "menopause_bone" in anatomy.notes_for("middle", "female") and "menopause_bone" not in anatomy.notes_for("middle", "male")
    assert "female_alignment" in anatomy.notes_for("adult", "female") and "female_alignment" not in anatomy.notes_for("adult", "male")
    assert "muscle_loss_balance" in anatomy.notes_for("senior", "male")
    assert anatomy.notes_for(None, "male") == () and anatomy.notes_for("alien", "female") == ()


# --- the brief ---------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("region, lang", list(itertools.product(anatomy.REGIONS, LANGS)))
def test_brief_has_overview_and_every_kind_of_structure(region, lang):
    text = anatomy.brief(region, lang)
    assert text and "{" not in text and "}" not in text
    assert anatomy.structure_name(anatomy.STRUCTURES[region]["bones"][0], lang) in text
    assert anatomy.structure_name(anatomy.STRUCTURES[region]["muscles"][0], lang) in text


@pytest.mark.parametrize("stage, sex, lang", list(itertools.product(body_model.STAGES, ("male", "female", None), LANGS)))
def test_brief_adds_the_stage_note_and_never_breaks(stage, sex, lang):
    text = anatomy.brief("knee", lang, stage, sex)
    assert text and "{" not in text
    first = anatomy.notes_for(stage, sex)[0]
    assert sedi_copy.t(f"anatomy.note.{first}", lang) in text


def test_brief_of_an_unknown_region_is_empty_and_an_unknown_language_falls_back():
    assert anatomy.brief(None, "fa") == "" and anatomy.brief("elbow", "fa") == ""
    assert anatomy.brief("knee", "de") == anatomy.brief("knee", "fa")


def test_the_brief_gives_no_diagnosis_or_drug_words():
    banned = {"fa": ("تشخیص", "دارو", "قرص"), "ar": ("تشخيص", "دواء", "حبوب", "جرعة"), "en": ("diagnos", "drug", "tablet", "medicine", "dose")}  # «قرص» = disc in Arabic
    for region, lang in itertools.product(anatomy.REGIONS, LANGS):
        text = anatomy.brief(region, lang, "senior", "female").lower()
        assert not any(b in text for b in banned[lang]), (region, lang)


# --- the red-flag guard: urgent ------------------------------------------------------------------------------------------------------------------
URGENT = [
    "کمرم درد می‌کند و کنترل ادرار ندارم",
    "کمر درد دارم و ادرارم بی‌اختیار شده",
    "بی‌حسی بین پاها دارم و کمرم درد می‌کند",
    "ناگهان پایم ضعیف شد",
    "پایم ناگهان بی‌حس شد",
    "بعد از زمین خوردن زانویم کج شده است",
    "تصادف کردم و نمی‌توانم روی پایم بایستم",
    "back pain and I can't control my bladder",
    "lower back pain with loss of bowel control",
    "saddle numbness since yesterday",
    "I suddenly can't feel my leg",
    "after a fall my arm looks deformed",
    "I had an accident and cannot put weight on my knee",
    "ألم في أسفل الظهر ولا أستطيع التحكم في البول",
    "خدر بين الساقين منذ الأمس",
    "ضعف مفاجئ في الساق",
    "بعد حادث ركبتي مشوهة ولا أستطيع الوقوف عليها",
]


@pytest.mark.parametrize("text", URGENT)
def test_urgent_red_flags(text):
    assert msk_guard.level(text) == "urgent", text


# --- soon ---------------------------------------------------------------------------------------------------------------------------------------
SOON = [
    "زانویم قرمز و داغ و متورم شده و تب دارم",
    "my knee joint is red hot and swollen and I have a fever",
    "درد کمر دارم که شب‌ها بیدارم می‌کند و بدون دلیل وزنم کم شده",
    "back pain that wakes me at night and unexplained weight loss",
    "مفصل الركبة أحمر وساخن ومتورم ومعي حمى",
]


@pytest.mark.parametrize("text", SOON)
def test_soon_red_flags(text):
    assert msk_guard.level(text) == "soon", text


def test_urgent_wins_over_soon():
    assert msk_guard.level("زانویم داغ و متورم است و تب دارم", "ادرارم بی‌اختیار شده") == "urgent"


# --- the guard stays quiet for ordinary complaints (R-014: no false alarms) -------------------------------------------------------------------------
ORDINARY = [
    "زانوم موقع پله رفتن درد می‌کند",
    "کمرم بعد از نشستن طولانی درد می‌کند",
    "گردنم از کار با لپ‌تاپ خشک شده",
    "شانه‌ام وقتی دستم را بالا می‌برم درد می‌کند",
    "ادرارم کنترل می‌شود و مشکلی ندارم",
    "پایم را روی مبل گذاشتم",
    "تب دارم و گلودرد",
    "از پله افتادم ولی راه می‌روم و فقط کبود شده",
    "my knee aches after running",
    "my lower back is sore after the gym",
    "I can control my bladder fine",
    "رکبتي تؤلمني بعد الجري",
    "",
    None,
]


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_complaints_raise_no_flag(text):
    assert msk_guard.level(text) is None, text


def test_a_word_inside_another_word_never_flags():
    assert msk_guard.flags("ناگهان پاکت سنگین را برداشتم و ضعف کردم") == ()  # «پا» inside «پاکت» is not a limb
    assert msk_guard.level("پاکت سنگین بود") is None
    assert msk_guard.flags("دستور دادند ناگهان بروم و ضعیف شدم") == ()  # «دست» inside «دستور» is not a limb
    assert msk_guard.flags("درد زانو دارم. ادرارم خوب است. تب هم ندارم") == ()  # a combination needs ONE clause (here the facts are in separate sentences)


def test_the_guard_never_raises_on_garbage():
    assert msk_guard.flags(object()) == () or isinstance(msk_guard.flags(object()), tuple)  # type: ignore[arg-type]
    assert msk_guard.level(None, None) is None


# --- the lines ----------------------------------------------------------------------------------------------------------------------------------
def test_care_text_for_each_level_and_language():
    assert msk_guard.care_text(None, "fa") is None and msk_guard.care_text("other", "fa") is None
    for lvl, lang in itertools.product(("urgent", "soon"), LANGS):
        text = msk_guard.care_text(lvl, lang)
        assert text and text != msk_guard.care_text(lvl, "en" if lang != "en" else "fa")
    assert "115" in msk_guard.care_text("urgent", "en") and "۱۱۵" in msk_guard.care_text("urgent", "fa")
    assert msk_guard.care_text("urgent", "de") == msk_guard.care_text("urgent", "fa")


def test_the_urgent_line_is_not_routine_advice():
    for lang in LANGS:
        assert msk_guard.care_text("urgent", lang) != sedi_copy.t("journey.care.msk", lang)


# --- the hook in the care journey -----------------------------------------------------------------------------------------------------------------
def test_msk_guard_text_only_for_the_msk_area():
    assert journey.msk_guard_text("msk", "fa", "کنترل ادرار ندارم") == msk_guard.care_text("urgent", "fa")
    assert journey.msk_guard_text("chest", "fa", "کنترل ادرار ندارم") is None
    assert journey.msk_guard_text("msk", "fa", "زانوم درد می‌کند") is None
    assert journey.msk_guard_text("msk", "fa") is None


@pytest.mark.parametrize("lang", LANGS)
def test_journey_text_replaces_routine_care_by_the_red_flag_line(lang):
    routine = journey.journey_text(lang, "msk", new_journey=True)
    flagged = journey.journey_text(lang, "msk", new_journey=True, request_text=URGENT[0] if lang == "fa" else
                                   ("back pain and I can't control my bladder" if lang == "en" else "ألم أسفل الظهر ولا أستطيع التحكم في البول"))
    assert sedi_copy.t("journey.care.msk", lang) in routine
    assert sedi_copy.t("journey.care.msk", lang) not in flagged
    assert msk_guard.care_text("urgent", lang) in flagged
    assert sedi_copy.t("journey.interview.msk", lang) in flagged  # the interview still follows


def test_journey_text_without_a_flag_is_unchanged():
    assert journey.journey_text("fa", "msk", new_journey=True, request_text="زانوم درد می‌کند") == journey.journey_text("fa", "msk", new_journey=True)
    assert journey.journey_text("fa", "msk", new_journey=False, request_text="کنترل ادرار ندارم") == sedi_copy.t("journey.status_only", "fa")


# --- a DENIED symptom is not a red flag (Codex P2, PR 254) ----------------------------------------------------------------------------------------
DENIED = [
    "I fell but my arm is not deformed and I can walk",
    "I have no saddle numbness",
    "My knee is swollen but I have no fever",
    "my knee is red and warm but without fever",
    "I fell and my leg is not deformed",
    "زانویم ورم کرده و داغ است ولی تب ندارم",
    "بی‌حسی بین پاها ندارم",
    "زمین خوردم ولی کج نشده و راه می‌روم",
    "پایم بی‌حس نیست و ضعف ندارم",
    "الركبة حمراء وساخنة ولكن لا يوجد حمى",
    "I have no problem controlling my bladder",
]


@pytest.mark.parametrize("text", DENIED)
def test_a_denied_symptom_raises_no_flag(text):
    assert msk_guard.level(text) is None, text


def test_a_denial_of_one_symptom_does_not_hide_another():
    assert msk_guard.level("I have no fever but after the fall my arm looks deformed") == "urgent"
    assert msk_guard.level("تب ندارم ولی کنترل ادرار ندارم") == "urgent"
    assert msk_guard.level("my knee is swollen and hot, no cough but I have a fever") == "soon"
