"""R-158: the home-exercise move library - names in fa/ar/en, how-to answers, care for a known sore area, the swim / push-up question, and the session
builder drawing from the library (filtered by the user's limit)."""
from __future__ import annotations

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import move_library as ml
from backend.app.services.i8 import programme_interview as pi


@pytest.mark.parametrize(
    "text,move",
    [
        ("پلانک رو چطور انجام بدم؟", "plank"),
        ("چگونه شنای سوئدی بزنم", "push_up"),
        ("شنا سوئدی درست انجام دادنش چطوره", "push_up"),
        ("دراز و نشست را درست یاد بده", "sit_up"),
        ("طرز اجرای کرانچ چیه", "crunch"),
        ("آموزش پلانک جانبی", "side_plank"),
        ("how do I do a push-up?", "push_up"),
        ("how to do a side plank", "side_plank"),
        ("how should I do a squat", "squat"),
        ("how to do lunges", "lunge"),
        ("كيف أؤدي تمرين البلانك", "plank"),
        ("كيف أعمل تمرين الضغط", "push_up"),
        ("آموزش کشش پشت ران", "hamstring_stretch"),
        ("چطور اسکات بزنم", "squat"),
    ],
)
def test_find_move_and_how_intent(text, move):
    assert ml.find_move(text) == move
    assert ml._HOW.search(ml._fold(text))


def test_longest_name_wins():
    assert ml.find_move("how to do a knee push up") == "knee_push_up"
    assert ml.find_move("پلانک جانبی") == "side_plank"


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_every_move_has_a_full_text_and_a_short_note(lang):
    for mid in ml.MOVES:
        for part in ("name", "how", "mistake", "easier"):
            assert sedi_copy.t(f"move.{mid}.{part}", lang).strip(), (mid, part, lang)
        assert len(ml.note(mid, lang, 2, 8)) <= 300, (mid, lang)
        assert ml.answer(mid, lang)
    for area in ("knee", "back", "neck", "shoulder", "wrist", "ankle", "hip", "elbow", "foot"):
        assert sedi_copy.t(f"move.area.{area}", lang).strip()


def test_answer_has_steps_mistake_easier_and_start_and_care_only_for_a_loaded_area():
    plain = ml.answer("plank", "fa")
    assert "خطای رایج" in plain and "اگر سخت بود" in plain and "شروع پیشنهادی" in plain and "حساس" not in plain
    careful = ml.answer("sit_up", "fa", {"back"})
    assert "کمر" in careful and "حساس" in careful
    assert "حساس" not in ml.answer("sit_up", "fa", {"knee"})  # a sore knee does not load a sit-up


def test_how_to_handle_uses_memory_pain_and_the_users_own_words(monkeypatch):
    from backend.app.services.i8 import interview_engine as eng

    monkeypatch.setattr(eng, "memory_texts", lambda db, u, keys: {("medical", "health_concerns"): "دیسک کمر", ("function", "mobility"): "بدون درد زانو"})
    reply = ml.handle(object(), 1, "دراز و نشست را چطور انجام بدهم", "fa")
    assert reply and "کمر" in reply and "حساس" in reply
    knee = ml.handle(object(), 1, "اسکات را چطور انجام بدهم", "fa")
    assert knee and "حساس" not in knee  # «بدون درد زانو» is no pain


def test_not_a_how_to_question_is_left_alone():
    assert ml.handle(None, 1, "امروز پلانک زدم", "fa") is None
    assert ml.handle(None, 1, "سلام چطوری", "fa") is None


def test_swim_alone_is_asked_once_and_a_clear_word_is_not():
    q = ml.handle(None, 1, "شنا رو چطور انجام بدم", "fa")
    assert q == sedi_copy.t("move.ask.swim", "fa")
    assert ml.handle(None, 1, "چطور در استخر شنا کنم", "fa") is None
    assert ml.handle(None, 1, "how do I swim", "en") is None  # the English word is unambiguous


def test_suitability_follows_the_known_sore_area():
    assert ml.suitable("sit_up", False, set()) is True
    assert ml.suitable("sit_up", True, {"back"}) is False
    assert ml.suitable("sit_up", True, {"knee"}) is True
    assert ml.suitable("plank", True, set()) is False  # an unknown limit keeps only the gentle moves
    assert ml.suitable("cat_cow", True, set()) is True
    assert ml.suitable("bird_dog", True, {"back"}) is True  # the older gentle moves stay


def test_session_draws_library_moves_and_respects_a_back_limit():
    a = {"kind": "home", "focus": ["core", "chest", "legs"], "minutes": 40, "days": 3, "time": "07:00"}
    _k, items, gentle = pi.build_exercise(a, "fa")
    notes = " ".join(i["note"] for i in items)
    assert gentle is False and ("پلانک" in notes or "کرانچ" in notes or "شنا" in notes)
    assert all(len(i["note"]) <= 300 for i in items)
    b = dict(a, limit=True, limit_text="دیسک کمر")
    _k2, items2, gentle2 = pi.build_exercise(b, "fa")
    joined = " ".join(i["note"] for i in items2)
    assert gentle2 is True and "کرانچ" not in joined and "دراز و نشست" not in joined  # nothing that loads the back
    for lang in ("ar", "en"):
        assert pi.build_exercise(a, lang)[1]


def test_session_items_are_valid_for_the_programme_store():
    from backend.app.services.i8 import programmes as pg

    _k, items, _g = pi.build_exercise({"kind": "home", "focus": ["core", "chest", "arms", "legs", "back"], "minutes": 60, "days": 3, "time": "07:00"}, "fa")
    for idx, it in enumerate(items):
        pg._clean_exercise_item(it, idx)
