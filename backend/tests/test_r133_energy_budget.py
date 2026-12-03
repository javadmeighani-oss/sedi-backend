"""R-133 P1 (Javad 2026-12-04): the DAILY ENERGY BUDGET and its safety guard. A MATRIX (life stage x sex x goal x pregnancy answer x signals x language):
a number only from known, plausible inputs; never a weight-loss number for a child / teenager / older adult / pregnant or possibly pregnant woman / anyone with
eating-disorder signs; never below the resting energy or the 1200 / 1500 kcal floor; a RANGE; the chat answers it; the goal is the user's own."""
import json
from types import SimpleNamespace

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import energy_budget as eb
from backend.app.services.i8 import today as td
from backend.app.services.i8 import today_chat as tc
from backend.app.services.memory import memory_contract

M = dict(sex="male", weight_kg=80.0, height_cm=180.0, age=30, stage="adult")
F = dict(sex="female", weight_kg=60.0, height_cm=165.0, age=30, stage="adult")


# --- the maths -----------------------------------------------------------------------------------------------------------------------------------
def test_mifflin_st_jeor_known_values():
    assert eb.bmr("male", 80, 180, 30) == 1780  # 10*80 + 6.25*180 - 5*30 + 5
    assert eb.bmr("female", 60, 165, 30) == 1320  # 600 + 1031.25 - 150 - 161


@pytest.mark.parametrize("sex, w, h, a", [(None, 80, 180, 30), ("male", None, 180, 30), ("male", 80, None, 30), ("male", 80, 180, None),
                                           ("male", 5, 180, 30), ("male", 80, 40, 30), ("male", 80, 180, 3), ("other", 80, 180, 30)])
def test_no_bmr_from_missing_or_absurd_inputs(sex, w, h, a):
    assert eb.bmr(sex, w, h, a) is None


def test_maintenance_budget_is_a_range_rounded_to_ten():
    out = eb.compute(**M)
    assert out["state"] == "ok" and out["bmr"] == 1780 and out["maintenance_kcal"] == 2140 == out["target_kcal"]
    assert out["low"] == 2030 and out["high"] == 2240 and out["goal_effective"] == "maintain" and out["guard"] == []
    assert all(v % 10 == 0 for v in (out["bmr"], out["target_kcal"], out["low"], out["high"]))


def test_reported_activity_raises_the_budget():
    base = eb.compute(**M)["maintenance_kcal"]
    more = eb.compute(**M, avg_activity_kcal=350)["maintenance_kcal"]
    assert more - base == 350


def test_gain_adds_ten_percent_lose_takes_fifteen():
    assert eb.compute(**M, goal="gain")["target_kcal"] == 2350  # 2136 * 1.10 = 2349.6
    lose = eb.compute(**M, goal="lose")
    assert lose["target_kcal"] == 1820 and lose["goal_effective"] == "lose"  # 2136 * 0.85 = 1815.6


# --- the guard -----------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("stage, age", [("teen", 15), ("senior", 70)])
@pytest.mark.parametrize("goal", ["lose", "gain"])
def test_teens_and_older_adults_get_maintenance_only(stage, age, goal):
    out = eb.compute(**{**M, "stage": stage, "age": age}, goal=goal)
    assert out["state"] == "ok" and out["goal_effective"] == "maintain" and out["guard"] == [stage]
    assert out["target_kcal"] == out["maintenance_kcal"]


@pytest.mark.parametrize("age", [5, 8, 12])
def test_no_number_at_all_for_a_child(age):
    out = eb.compute(**{**M, "stage": "child", "age": age}, goal="lose")
    assert out["state"] == "withheld" and out["guard"] == ["child"] and out["target_kcal"] is None


@pytest.mark.parametrize("goal", ["maintain", "lose", "gain"])
def test_eating_disorder_signal_withholds_every_number(goal):
    out = eb.compute(**M, goal=goal, ed_signal=True)
    assert out["state"] == "withheld" and out["guard"] == ["ed"] and out["target_kcal"] is None and out["low"] is None


@pytest.mark.parametrize("pregnant, expect_goal, reason", [(None, "maintain", "pregnancy_unknown"), (True, "maintain", "pregnancy"), (False, "lose", None)])
def test_a_woman_needs_an_explicit_no_before_a_weight_loss_number(pregnant, expect_goal, reason):
    out = eb.compute(**F, goal="lose", pregnant=pregnant)
    assert out["goal_effective"] == expect_goal
    assert (reason in out["guard"]) if reason else ("pregnancy" not in " ".join(out["guard"]))


def test_a_man_may_lose_without_the_pregnancy_question():
    assert eb.compute(**M, goal="lose")["goal_effective"] == "lose"


def test_a_pregnant_woman_never_gains_by_the_formula_either():
    out = eb.compute(**F, goal="gain", pregnant=True)
    assert out["goal_effective"] == "maintain" and out["guard"] == ["pregnancy"]


def test_a_reduced_target_never_goes_below_the_floor():
    small = dict(sex="female", weight_kg=45.0, height_cm=150.0, age=55, stage="middle")
    out = eb.compute(**small, goal="lose", pregnant=False)
    assert out["target_kcal"] == 1200 and "floor" in out["guard"]
    assert out["low"] >= 1200 and out["high"] >= out["low"]  # Codex P1: the lower end is clamped too
    heavy_floor = eb.compute(**{**M, "weight_kg": 50.0, "height_cm": 150.0, "age": 60, "stage": "middle"}, goal="lose")
    assert heavy_floor["target_kcal"] >= 1500  # men: 1500


@pytest.mark.parametrize("missing, needs", [({"age": None}, ["age"]), ({"sex": None}, ["sex"]), ({"height_cm": None}, ["height"]), ({"weight_kg": None}, ["weight"]),
                                            ({"height_cm": None, "weight_kg": None}, ["height", "weight"])])
def test_missing_inputs_are_named_never_guessed(missing, needs):
    out = eb.compute(**{**M, **missing})
    assert out["state"] == "needs" and out["needs"] == needs and out["target_kcal"] is None


def test_implausible_profile_values_ask_for_a_check():
    out = eb.compute(**{**M, "weight_kg": 900.0})
    assert out["state"] == "needs" and out["needs"] == ["check"]


def test_an_unknown_stage_wish_to_change_weight_falls_back_to_maintenance():
    assert eb.effective_goal("lose", None, "male", None) == ("maintain", ["stage"])


# --- the words: three languages ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_every_state_has_a_sentence_in_every_language(lang):
    ok = eb.line(eb.compute(**M), lang)
    assert "2030" in ok and "2240" in ok
    assert "1820" not in ok
    lose = eb.line(eb.compute(**F, goal="lose", pregnant=None), lang)
    assert sedi_copy.t("today.energy.guard.pregnancy_unknown", lang) in lose
    assert eb.line(eb.compute(**{**M, "weight_kg": None}), lang)
    assert eb.line(eb.compute(**M, ed_signal=True), lang) == sedi_copy.t("today.energy.withheld.ed", lang)
    assert eb.line(eb.compute(**{**M, "age": 9, "stage": "child"}), lang) == sedi_copy.t("today.energy.withheld.child", lang)
    for reason in ("teen", "senior", "pregnancy", "restriction", "stage", "floor"):
        assert sedi_copy.t(f"today.energy.guard.{reason}", lang).strip()


def test_the_line_names_what_is_missing():
    assert "وزن" in eb.line(eb.compute(**{**M, "weight_kg": None}), "fa")
    assert "weight" in eb.line(eb.compute(**{**M, "weight_kg": None}), "en")


# --- the stored choices (one I6 fact) -----------------------------------------------------------------------------------------------------------
class _Store:
    def __init__(self):
        self.data = None
        self.writes = 0

    def install(self, monkeypatch):
        from backend.app.services.i6 import memory_writes as mw

        monkeypatch.setattr(mw, "list_facts_readonly_or_empty",
                            lambda db, uid, domain=None: [SimpleNamespace(key=eb.FACT_KEY, value_json=json.dumps(self.data))] if self.data is not None else [])

        def write(db, uid, domain, key, value, **kw):
            assert (domain, key) == (eb.FACT_DOMAIN, eb.FACT_KEY)
            self.data, self.writes = value, self.writes + 1

        monkeypatch.setattr(mw, "write_fact", write)


@pytest.fixture()
def store(monkeypatch):
    s = _Store()
    s.install(monkeypatch)
    return s


def test_defaults_when_nothing_is_stored(store):
    assert eb.get_profile(object(), 1) == {"goal": "maintain", "goal_set": False, "pregnant": None, "ed_signal": False, "day": None, "burn_share": 0.4}


def test_goal_and_pregnancy_are_saved_and_validated(store):
    assert eb.save_profile(object(), 1, {"goal": "gain", "pregnant": False}) == {"goal": "gain", "goal_set": True, "pregnant": False, "ed_signal": False, "day": None, "burn_share": 0.4}
    assert eb.get_profile(object(), 1)["goal"] == "gain"
    with pytest.raises(ValueError):
        eb.save_profile(object(), 1, {"goal": "starve"})
    with pytest.raises(ValueError):
        eb.save_profile(object(), 1, {"pregnant": "yes"})


def test_the_eating_disorder_signal_can_only_be_set_never_cleared_by_a_patch(store):
    eb.save_profile(object(), 1, {"ed_signal": True})
    assert eb.get_profile(object(), 1)["ed_signal"] is True
    eb.save_profile(object(), 1, {"ed_signal": False, "goal": "maintain"})
    assert eb.get_profile(object(), 1)["ed_signal"] is True


@pytest.mark.parametrize("text", ["I think I have anorexia", "I am afraid of eating", "بعد غذا استفراغ می‌کنم", "من از خوردن می‌ترسم"])
def test_signs_in_the_users_words_are_remembered_once(store, text):
    assert eb.note_eating_disorder_signal(object(), 1, text) is True
    assert eb.get_profile(object(), 1)["ed_signal"] is True
    writes = store.writes
    assert eb.note_eating_disorder_signal(object(), 1, text) is False and store.writes == writes  # not written again


@pytest.mark.parametrize("text", ["چقدر کالری باید بخورم؟", "how many calories should I eat", "امروز ورزش کردم", ""])
def test_ordinary_words_record_nothing(store, text):
    assert eb.note_eating_disorder_signal(object(), 1, text) is False and store.writes == 0


def test_a_failing_store_is_fail_open(monkeypatch):
    from backend.app.services.i6 import memory_writes as mw

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(mw, "list_facts_readonly_or_empty", boom)
    assert eb.get_profile(object(), 1)["goal"] == "maintain"
    assert eb.note_eating_disorder_signal(SimpleNamespace(rollback=lambda: None), 1, "anorexia") is False


def test_the_vocabulary_knows_the_key_and_keeps_it_out_of_the_model_context():
    assert ("preferences", "energy_profile") in memory_contract.I6_CONTEXT_EXCLUDED_KEYS
    assert "energy_profile" in memory_contract.CANONICAL_MEMORY_VOCABULARY["preferences"] if hasattr(memory_contract, "CANONICAL_MEMORY_VOCABULARY") else True


# --- the chat -----------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def chat(monkeypatch):
    seen = {"state": 0}

    def state(db, uid, lang="fa", **kw):
        seen["state"] += 1
        return {"coach": "COACH", "energy_line": "ENERGY-LINE"}

    monkeypatch.setattr(td, "today_state", state)
    monkeypatch.setattr(eb, "note_eating_disorder_signal", lambda db, uid, text: False)
    return seen


@pytest.mark.parametrize("lang, text", [
    ("fa", "امروز چقدر کالری باید بخورم؟"), ("fa", "کالری روزانه من چقدر است"), ("fa", "نیاز کالری من چیه"),
    ("en", "how many calories should I eat today?"), ("en", "what is my daily calorie target"), ("en", "how much kcal do I need"),
    ("ar", "كم سعرة حرارية يجب أن آكل اليوم؟"), ("ar", "ما هو هدف السعرات اليومي"),
])
def test_a_calorie_question_gets_the_budget_line(chat, lang, text):
    assert tc.handle(object(), 7, text, lang) == "ENERGY-LINE"


@pytest.mark.parametrize("text", ["این غذا چند کالری دارد", "یادم بنداز کالری شمردن", "remind me to count calories", "سلام", "I burned 300 calories playing football for an hour"])
def test_other_chat_is_left_alone(chat, text):
    assert tc.handle(object(), 7, text, "fa") != "ENERGY-LINE"


def test_the_ed_signal_is_checked_on_every_message(monkeypatch):
    calls = []
    monkeypatch.setattr(eb, "note_eating_disorder_signal", lambda db, uid, text: calls.append(text) or False)
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: {"coach": "", "energy_line": ""})
    tc.handle(object(), 7, "سلام حالت چطوره", "fa")
    assert calls == ["سلام حالت چطوره"]


# --- Codex round 1 (PR 249) ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("w, h, a", [(45.0, 150.0, 55), (50.0, 155.0, 60), (40.0, 145.0, 62)])
def test_the_whole_reduced_range_stays_at_or_above_the_floor(w, h, a):
    out = eb.compute(sex="female", weight_kg=w, height_cm=h, age=a, stage="middle", goal="lose", pregnant=False)
    assert out["low"] >= 1200 and out["low"] >= out["bmr"] and out["target_kcal"] >= out["low"] and out["high"] >= out["target_kcal"]


@pytest.mark.parametrize("text", ["what is anorexia?", "I do not have anorexia", "my sister has anorexia", "anorexia چیست", "من بی‌اشتهایی عصبی ندارم",
                                  "دوستم بی اشتهایی عصبی دارد"])
def test_questions_negations_and_other_people_are_not_recorded(store, text):
    assert eb.is_self_disclosure(text) is False
    assert eb.note_eating_disorder_signal(object(), 1, text) is False and store.writes == 0


def test_the_current_messages_signal_withholds_the_number_even_when_it_cannot_be_stored(monkeypatch):
    monkeypatch.setattr(eb, "note_eating_disorder_signal", lambda db, uid, text: False)  # e.g. no memory consent: nothing is stored
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: {"coach": "", "energy_line": "A-NUMBER"})
    for lang, text in (("en", "I am afraid of eating; how many calories should I eat?"), ("fa", "من از خوردن می‌ترسم؛ چقدر کالری باید بخورم؟")):
        assert tc.handle(object(), 7, text, lang) == sedi_copy.t("today.energy.withheld.ed", lang)
