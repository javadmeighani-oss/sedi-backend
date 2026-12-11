"""PT6-A (R-183, DEBT-PT6-1/5/7): general / close-people questions are answered, a sex-specific condition is never taken as the user's own against the profile,
the cautions list never tells a man «pregnancy», a sign that is gone is not a present sign, hours are written in the digits of the language."""

from __future__ import annotations

import re

import pytest

from backend.app.services.intelligence import subject_scope as ss
from backend.app.services.medication_care import otc_knowledge as ok
from backend.app.services.medication_care import symptom_dialogue as sd
from backend.app.services.medication_care import pack_purpose as pk


# ---- the user states a sex-specific condition as his own, against the profile ----------------------------------------------------------------------------
@pytest.mark.parametrize("text, sex", [
    ("به عنوان مثال یائسگی دارم و نمی‌دانم چه کارهایی باید انجام دهم", "male"),
    ("پریودم نامنظم شده", "male"),
    ("I have menopause and I do not know what to do", "male"),
    ("I think I am pregnant", "male"),
    ("my period is late", "male"),
    ("عندي سن اليأس ولا أعرف ماذا أفعل", "male"),
    ("پروستاتم درد می‌کند", "female"),
    ("I have prostate pain", "female"),
])
def test_a_sex_specific_condition_stated_as_own_against_the_profile_is_flagged(text, sex):
    assert ss.claim_conflict(text, sex)


@pytest.mark.parametrize("text, sex", [
    ("یائسگی چیست و چه علائمی دارد؟", "male"),  # a general question
    ("همسرم یائسه شده و گرگرفتگی دارد، چه کنم؟", "male"),  # about someone close
    ("مادرم باردار است و تهوع دارد", "male"),
    ("my wife has menopause, how can I help her", "male"),
    ("what are the symptoms of menopause", "male"),
    ("زوجتي لديها سن اليأس", "male"),
    ("I have menopause", "female"),  # same sex: no conflict
    ("یائسگی دارم", None),  # profile unknown: never guess
    ("یائسگی دارم", ""),
    ("سردرد دارم", "male"),  # not a sex-specific topic
])
def test_general_close_people_same_sex_and_unknown_profile_are_never_flagged(text, sex):
    assert ss.claim_conflict(text, sex) is None


def test_the_hint_says_answer_do_not_accept_and_ask_one_soft_question(monkeypatch):
    monkeypatch.setattr(ok, "sex_of", lambda db, uid: "male")
    h = ss.hint_for_turn(object(), 1, "یائسگی دارم", "fa")
    assert h and "male" in h and "Do NOT take it as true" in h and "ONE soft question" in h
    assert ss.hint_for_turn(object(), 1, "یائسگی چیست؟", "fa") is None


def test_no_database_or_any_error_means_no_hint():
    assert ss.hint_for_turn(None, None, "یائسگی دارم", "fa") is None


# ---- the persona prompt itself says: answer general / close-people questions (R-183) ---------------------------------------------------------------------
@pytest.mark.parametrize("lang, needle", [("en", "R-183"), ("fa", "R-183"), ("ar", "R-183")])
def test_the_persona_prompt_carries_the_non_personal_rule_in_every_language(lang, needle):
    from backend.app.core.conversation.persona_policy_v1 import PersonaPolicyV1

    prompt = PersonaPolicyV1.system_prompt(lang)
    assert needle in prompt and "PT6-3" in prompt
    assert "encyclopaedia" not in prompt and "دایره‌المعارف" not in prompt and "موسوعة" not in prompt  # the old «tie everything to this user» line is gone


# ---- the cautions list never says «pregnancy» to a man -------------------------------------------------------------------------------------------------
_PREG_WORDS = re.compile(r"بارداری|pregnan|(?:ال)?حمل\b|إرضاع|breastfeed|شیردهی")


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_no_cautions_entry_mentions_pregnancy_or_breastfeeding_to_a_man_and_none_is_left_broken(lang):
    for entry in ok._ENTRIES:
        new = entry.text("care", lang, "male")
        assert not _PREG_WORDS.search(new), (entry.key, new)
        assert new and not new.rstrip().endswith((",", "،", ";", "or", "یا", "أو")) and "،،" not in new and "  " not in new, (entry.key, new)
        assert not re.match(r"\s*(?:or|and|أو|یا)\s", new), (entry.key, new)


def test_a_woman_and_an_unknown_profile_keep_the_whole_list():
    for entry in ok._ENTRIES:
        assert entry.text("care", "en", "female") == entry.text("care", "en") == entry.text("care", "en", None)


# ---- «I had it but not now» is not a present alarm sign (DEBT-PT6-5) ------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "حالت تهوع داشتم اما الان ندارم", "تهوع داشتم ولی الان نه، دیگر ندارم", "I had nausea but not now", "I had a fever but I don't anymore",
    "تب داشتم و الان خوب شد", "كان عندي غثيان لكن الآن لا يوجد",
])
def test_a_sign_that_is_gone_is_not_present(text):
    present, denied = sd.signs_in(text)
    assert present == [] and denied


@pytest.mark.parametrize("text, present", [
    ("الان هم تهوع دارم", ["vomiting"]), ("تهوع دارم", ["vomiting"]), ("I feel nauseous now", ["vomiting"]), ("تب داشتم و الان هم دارم", ["fever"]),
    ("عندي غثيان", ["vomiting"]), ("تب دارم و دیروز تهوع داشتم ولی الان ندارم", ["fever"]),
])
def test_a_sign_that_is_still_there_stays_present(text, present):
    assert sd.signs_in(text)[0] == present


def test_nausea_gone_does_not_make_the_picture_an_illness():
    answers = sd.read_answers("حالت تهوع داشتم اما الان ندارم", "headache")
    assert answers.get("associated") == "none" and sd.hypothesis(answers, "headache") != "illness"


# ---- the digits of the language (R-064, DEBT-PT6-7) -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang, want", [("fa", "۱۲"), ("ar", "١٢"), ("en", "12")])
def test_the_followup_hours_are_written_in_the_digits_of_the_language(lang, want):
    assert pk._digits(12, lang) == want


# ---- Codex P1, PR 305: each sign is bound to the verb of its own coordinated segment --------------------------------------------------------------------
@pytest.mark.parametrize("text, present, denied", [
    ("I have a fever and had nausea but not now", ["fever"], ["vomiting"]),
    ("تب دارم و تهوع داشتم ولی الان ندارم", ["fever"], ["vomiting"]),
    ("تب داشتم و لرز دارم ولی دیگر تب ندارم", ["chills"], ["fever"]),
    ("تب و لرز داشتم اما الان ندارم", [], ["fever", "chills"]),
    ("I had nausea and a fever but not now", [], ["fever", "vomiting"]),
    ("I have a fever and chills", ["fever", "chills"], []),
])
def test_coordinated_signs_are_resolved_each_with_its_own_verb(text, present, denied):
    got_present, got_denied = sd.signs_in(text)
    assert sorted(got_present) == sorted(present) and sorted(got_denied) == sorted(denied)


def test_a_present_fever_keeps_the_picture_an_illness_even_when_nausea_is_gone():
    answers = sd.read_answers("I have a fever and had nausea but not now", "headache")
    assert answers.get("signs") == ["fever"] and sd.hypothesis(answers, "headache") == "illness"


# ---- Codex P1 round 2, PR 305: a «gone / not now» statement drops only the sign it is about ------------------------------------------------------------
@pytest.mark.parametrize("text, present, denied", [
    ("I had a fever yesterday and still have it today. My nausea is gone.", ["fever"], ["vomiting"]),
    ("I have a fever and my nausea is gone", ["fever"], ["vomiting"]),
    ("My nausea is gone", [], ["vomiting"]),
    ("تب هنوز دارم. تهوع رفع شد", ["fever"], ["vomiting"]),
    ("تب دارم و تهوعم برطرف شد", ["fever"], ["vomiting"]),
    ("تب داشتم اما الان تب ندارم", [], ["fever"]),
    ("I had a fever and chills but not now. My cough is still there.", ["cough"], ["fever", "chills"]),
    ("تب داشتم، الان هم دارم", ["fever"], []),
])
def test_a_gone_statement_is_scoped_to_the_sign_it_describes(text, present, denied):
    got_present, got_denied = sd.signs_in(text)
    assert sorted(got_present) == sorted(present) and sorted(got_denied) == sorted(denied)


# ---- Codex round 3, PR 305 (P1 x3 + P2) -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, present, denied", [
    ("I have a fever that is no longer responding to paracetamol", ["fever"], []),  # «no longer» about the TREATMENT
    ("My fever is not working anymore with the pill", ["fever"], []),
    ("I have a fever and the pill doesn't help", ["fever"], []),
    ("تب دارم و قرص اثر نمی‌کند", ["fever"], []),
    ("I had a fever but not now. The fever has returned.", ["fever"], []),  # a later affirmative mention wins over an earlier resolution
    ("I no longer have a fever", [], ["fever"]),  # a real resolution still works
    ("I have no fever", [], ["fever"]),
])
def test_codex_round3_treatment_negation_and_a_later_return(text, present, denied):
    got_present, got_denied = sd.signs_in(text)
    assert sorted(got_present) == sorted(present) and sorted(got_denied) == sorted(denied)


@pytest.mark.parametrize("text", [
    "I have a question about menopause", "I am writing an article about menopause", "من درباره یائسگی سؤال دارم", "I have a doubt about pregnancy",
])
def test_a_first_person_word_elsewhere_is_not_a_claim(text):
    assert ss.claim_conflict(text, "male") is None


@pytest.mark.parametrize("text", ["I have early menopause", "I'm pregnant", "my period is late", "یائسگی دارم", "پریودم نامنظم شده"])
def test_a_direct_first_person_claim_is_still_flagged(text):
    assert ss.claim_conflict(text, "male")


@pytest.mark.parametrize("text, present, denied", [
    ("I have no fever and the medicine is not working", [], ["fever"]),  # Codex P2 round 4: an explicit denial before the sign stays a denial
    ("no fever and the pill doesn't help", [], ["fever"]),
    ("I have a fever and the medicine is not working", ["fever"], []),
])
def test_an_explicit_denial_is_kept_when_the_treatment_is_also_negated(text, present, denied):
    got_present, got_denied = sd.signs_in(text)
    assert sorted(got_present) == sorted(present) and sorted(got_denied) == sorted(denied)
