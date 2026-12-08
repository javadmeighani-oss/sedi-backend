"""R-162 pilot review (Javad, 2026-12-08): «میخوام یه برنامه ورزشی صبحگاهی سبک» -> «برنامه سبک روزانه» made Sedi ask the SAME «which kind» question twice (the word
«روزانه» was absorbed as days=7, which counted as progress while the kind was still unknown). Class fix (R-065): a light / simple / daily wording names no place
= the plain home session; and an answer that leaves the waited slot unfilled is a re-ask, never the identical question again. Matrix: wording x language x turn."""
from __future__ import annotations

import pytest

from backend import app as _app  # noqa: F401
from backend.app import sedi_copy
from backend.app.services.i8 import programme_interview as pi
from backend.tests.test_d731_exercise_interview import Store, store, turn  # noqa: F401  (the same fake store harness)


@pytest.mark.parametrize(
    "text",
    [
        "برنامه سبک روزانه",
        "ورزش ساده و آسان",
        "یه برنامهٔ ملایم",
        "light daily exercise",
        "something easy and simple",
        "a gentle programme",
        "تمارين خفيفة",
        "برنامج يومي بسيط",
    ],
)
def test_light_or_daily_wording_is_the_home_session(text):
    assert pi.parse_kind(text) == ("home", None), text


@pytest.mark.parametrize("text", ["برنامه باشگاه", "فیزیوتراپی روزانه", "شنا", "gym daily", "my own programme", "walk every day"])
def test_a_named_place_or_kind_still_wins_over_the_light_words(text):
    kind = pi.parse_kind(text)
    assert kind is not None and kind[0] != "home", text


def test_the_reviewed_chat_no_longer_repeats_the_kind_question(store):
    kind_q = sedi_copy.t("programme.ix.kind", "fa")
    first = turn(store, "می‌خواهم یک برنامهٔ تناسب اندام برایم آماده کنی.")
    assert first == sedi_copy.t("programme.ix.scope", "fa")
    # «a light morning exercise programme» already says what the kind is: no «which kind» question at all
    second = turn(store, "میخوام یه برنامه ورزشی صبحگاهی سبک داشته باشم")
    assert second and second != kind_q
    assert store.draft["a"].get("kind") == "home"


def test_an_answer_that_only_gives_other_facts_defaults_to_home_instead_of_repeating(store):
    store.draft = {"domain": "exercise", "a": {}, "tries": {}, "await": "kind"}
    store.prev = sedi_copy.t("programme.ix.kind", "fa")
    reply = turn(store, "هر روز صبح", prev_override=sedi_copy.t("programme.ix.kind", "fa"))
    assert reply != sedi_copy.t("programme.ix.kind", "fa")
    assert store.draft is not None and store.draft["a"].get("kind") == "home"


def test_a_slot_left_unfilled_is_never_asked_again_word_for_word(store):
    days_q = sedi_copy.t("programme.ix.days", "fa")
    store.draft = {"domain": "exercise", "a": {"kind": "home", "athlete": "regular", "goal": "fitness", "limit": False}, "tries": {}, "await": "days"}
    reply = pi._answer(object(), 1, store.draft, "هر چی تو بگی", "fa")
    assert reply != days_q  # a re-ask (with its «did not understand» frame), the next question, or the normal chat - never the identical question
