"""R-126 P1a (Javad 2026-11-29, D-579..D-581): the body model - life stages x sex, activity -> muscles + approximate MET, free-report activity
understanding in three languages, approximate energy for ACTIVITY only, and the safety rules (no restriction for a child, a teenager, an
older adult, a pregnant woman or when eating-disorder signs appear)."""
import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import body_model as bm


# --- life stages --------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("age, stage", [(0, "child"), (5, "child"), (12, "child"), (13, "teen"), (17, "teen"), (18, "adult"), (39, "adult"),
                                        (40, "middle"), (64, "middle"), (65, "senior"), (95, "senior")])
def test_life_stage_boundaries(age, stage):
    assert bm.life_stage(age) == stage


@pytest.mark.parametrize("age", [None, -1, 121, "40", 3.5])
def test_an_unknown_or_impossible_age_has_no_stage(age):
    assert bm.life_stage(age) is None


def test_age_from_birth_year():
    assert bm.age_from_birth_year(1985, 2026) == 41
    assert bm.age_from_birth_year(2030, 2026) is None and bm.age_from_birth_year(None, 2026) is None


def test_every_stage_has_targets_focus_and_names_in_three_languages():
    for stage in bm.STAGES:
        assert stage in bm.TARGETS and stage in bm.STAGE_FOCUS
        assert sedi_copy.has(f"body.focus.{bm.STAGE_FOCUS[stage]}")
        for lang in ("fa", "ar", "en"):
            assert bm.name("stage", stage, lang) != stage


def test_who_targets_by_stage():
    assert bm.TARGETS["child"]["daily_min"] == 60 and bm.TARGETS["teen"]["strength_days"] == 3
    assert bm.TARGETS["adult"]["moderate_week"] == (150, 300) and bm.TARGETS["adult"]["strength_days"] == 2
    assert bm.TARGETS["senior"]["balance_days"] == 3 and bm.TARGETS["middle"]["balance_days"] == 0


@pytest.mark.parametrize("stage, sex, must", [("senior", "female", {"bone_density", "fall_prevention", "start_slow_clear_with_doctor"}),
                                              ("senior", "male", {"muscle_loss", "fall_prevention"}),
                                              ("adult", "female", {"pregnancy_ask_doctor"}), ("middle", "male", {"heart_check_start"}),
                                              ("teen", "female", {"energy_availability"}), ("child", "male", {"no_heavy_max_loads"})])
def test_care_notes_by_stage_and_sex(stage, sex, must):
    assert must <= set(bm.care_notes(stage, sex))


def test_unknown_sex_gets_both_without_duplicates_and_unknown_stage_none():
    both = bm.care_notes("senior", None)
    assert len(both) == len(set(both)) and {"bone_density", "muscle_loss"} <= set(both)
    assert bm.care_notes(None, "male") == () and bm.care_notes("alien", "male") == ()


def test_every_care_note_has_a_catalog_text_in_three_languages():
    notes = {n for v in bm.SEX_STAGE_NOTES.values() for n in v}
    for n in notes:
        for lang in ("fa", "ar", "en"):
            assert sedi_copy.t(f"body.note.{n}", lang).strip(), n


# --- activities, muscles, MET, energy ---------------------------------------------------------------------------------------------------------------
def test_every_activity_has_valid_muscles_aliases_and_names():
    for act, (met_value, groups) in bm.ACTIVITIES.items():
        assert 1.0 < met_value < 16.0 and groups and set(groups) <= set(bm.MUSCLES), act
        assert act in bm._ALIASES, act
        for lang in ("fa", "ar", "en"):
            assert bm.name("activity", act, lang) != act, (act, lang)
    for m in bm.MUSCLES:
        for lang in ("fa", "ar", "en"):
            assert bm.name("muscle", m, lang) != m


@pytest.mark.parametrize("text, activity", [
    ("یک ساعت فوتبال بازی کردم", "football"), ("امروز پیاده‌روی کردم", "walking"), ("پیاده روی تند ۳۰ دقیقه", "brisk_walking"),
    ("رفتم باشگاه", "weights"), ("کلاس یوگا داشتم", "yoga"), ("تمرین کاراته", "martial_arts"), ("طناب‌زنی کردم", "jump_rope"),
    ("رفتم کوه", "hiking"), ("از پله‌ها بالا رفتم", "stairs"), ("شنا کردم", "swimming"), ("خونه‌تکانی کردم", "housework"),
    ("I played football for an hour", "football"), ("went for a brisk walk", "brisk_walking"), ("did yoga this morning", "yoga"),
    ("I ran 5k", "running"), ("martial arts class", "martial_arts"), ("went to the gym", "weights"),
    ("لعبت كرة القدم ساعة", "football"), ("مشيت اليوم", "walking"), ("حضرت صف يوغا", "yoga"), ("تمرنت في نادي رياضي", "weights"),
])
def test_a_free_report_names_its_activity_in_three_languages(text, activity):
    assert bm.find_activity(text) == activity, text


@pytest.mark.parametrize("text", ["امروز حالم خوب نیست", "I feel tired", "سلام", "", None])
def test_no_activity_without_an_activity_word(text):
    assert bm.find_activity(text) is None


def test_energy_is_met_times_weight_times_hours_rounded_and_never_a_guess():
    assert bm.energy_kcal("football", 60, 70) == 490          # 7.0 x 70 kg x 1 h
    assert bm.energy_kcal("walking", 30, 80) == 140           # 3.5 x 80 x 0.5
    assert bm.energy_kcal("football", 60, None) is None        # no weight - no invented number
    assert bm.energy_kcal("football", None, 70) is None and bm.energy_kcal("nothing", 60, 70) is None
    assert bm.energy_kcal("football", 0, 70) is None and bm.energy_kcal("football", 60, 5) is None and bm.energy_kcal("football", 99999, 70) is None


@pytest.mark.parametrize("value, level", [(2.3, "light"), (3.0, "moderate"), (5.9, "moderate"), (6.0, "vigorous"), (10.3, "vigorous"), (None, None)])
def test_intensity_bands(value, level):
    assert bm.intensity_level(value) == level


def test_coverage_and_what_is_left_to_move():
    cov = bm.coverage(["football", "walking"])
    assert cov["quads"] == 2 and cov["chest"] == 0
    left = bm.uncovered(["football", "walking"])
    assert "chest" in left and "upper_back" in left and "quads" not in left
    assert bm.uncovered([]) == bm.MUSCLES


# --- the energy boundary (safety) ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("stage, pregnant, ed, allowed", [("adult", False, False, True), ("middle", False, False, True),
                                                          ("child", False, False, False), ("teen", False, False, False), ("senior", False, False, False),
                                                          ("adult", True, False, False), ("middle", False, True, False), (None, False, False, False)])
def test_restriction_is_allowed_only_for_a_healthy_adult(stage, pregnant, ed, allowed):
    assert bm.restriction_allowed(stage, pregnant=pregnant, eating_disorder=ed) is allowed


@pytest.mark.parametrize("text", ["بعد از غذا استفراغ می‌کنم", "از خوردن می‌ترسم", "نمی‌خوام غذا بخورم", "I think I have anorexia",
                                  "I make myself throw up after eating", "I'm afraid of gaining weight", "أتقيأ بعد الأكل", "لا أريد أن آكل"])
def test_eating_disorder_signs_are_detected_in_three_languages(text):
    assert bm.eating_disorder_signs(text)


@pytest.mark.parametrize("text", ["امروز غذای سبک خوردم", "I want to eat healthier", "أريد غذاء صحياً", "", None])
def test_an_ordinary_food_remark_is_not_an_eating_disorder_sign(text):
    assert not bm.eating_disorder_signs(text)


# --- Codex round 1 (PR 238) ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["لا اريد ان اكل", "اخاف من الاكل", "اتقيأ بعد الاكل", "از خوردن ميترسم", "بعد غذا استفراغ ميكنم", "نميخوام غذا بخورم",
                                  "فقدان الشهية العصبي", "I FEEL like I have ANOREXIA"])
def test_p2_script_variants_of_the_eating_disorder_cues_are_caught(text):
    assert bm.eating_disorder_signs(text), text


def test_p2_the_persian_jogging_label_is_jogging_not_running():
    assert bm.find_activity("یک ساعت دویدن آهسته کردم") == "jogging"
    assert bm.energy_kcal("jogging", 60, 70) == 490
    assert bm.find_activity("دویدن") == "running"

