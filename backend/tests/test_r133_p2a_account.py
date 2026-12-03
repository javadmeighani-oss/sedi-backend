"""R-133 P2a + am.6 (Javad 2026-12-04): the daily energy ACCOUNT, the REAL «how» options behind every burn number, the shared reduction (exercise part, changeable in
chat), the weight history kept for life and the chart series. A MATRIX over languages x guard cases; time is pinned (no «today» dependence)."""
from datetime import date, datetime, timedelta

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import body_model as bm
from backend.app.services.i8 import burn_options as bo
from backend.app.services.i8 import energy_account as ea
from backend.app.services.i8 import energy_budget as eb
from backend.app.services.i8 import energy_intake as ei
from backend.app.services.i8 import progress as pg
from backend.app.services.i8 import today as td

TODAY = date(2026, 12, 4)


def _lose(**kw):
    base = dict(sex="male", weight_kg=90.0, height_cm=178.0, age=35, stage="adult", goal="lose", pregnant=None, ed_signal=False, avg_activity_kcal=0.0, day="sit")
    base.update(kw)
    return eb.compute(**base)


# --- the options: real minutes from the MET table ---------------------------------------------------------------------------------------------------
def test_minutes_follow_the_met_formula():
    # 200 kcal at 70 kg: brisk walking MET 4.5 -> 200*60/(4.5*70) = 38.1 -> 40 min; jump rope MET 11 -> 15.6 -> 15 min
    assert bo.minutes_for("brisk_walking", 200, 70) == 40
    assert bo.minutes_for("jump_rope", 200, 70) == 15
    assert bo.minutes_for("brisk_walking", 5, 70) is None  # too little to be a session
    assert bo.minutes_for("walking", 1500, 60) is None  # more than 90 minutes is not an option
    assert bo.minutes_for("nonsense", 200, 70) is None


def test_options_always_carry_a_gentle_choice_and_a_sensible_length():
    out = bo.options(70, 200, "adult")
    assert 1 <= len(out) <= bo.COUNT
    assert all(bo.MIN_MINUTES <= o["minutes"] <= bo.MAX_MINUTES for o in out)
    assert any(o["activity"] in bo.GENTLE for o in out)
    only_hard = bo.options(70, 200, "adult", preferred=["running", "martial_arts"], count=2)
    assert any(o["activity"] in bo.GENTLE for o in only_hard)  # a gentle one replaces the last when none is present


def test_the_users_own_activities_come_first():
    out = bo.options(70, 200, "adult", preferred=["swimming", "yoga"])
    assert [o["activity"] for o in out[:2]] == ["swimming", "yoga"]


def test_an_older_adult_never_gets_impact_or_contact_options():
    out = bo.options(70, 300, "senior", preferred=["running", "jump_rope"])
    assert out and not ({o["activity"] for o in out} & bo.SENIOR_AVOID)


@pytest.mark.parametrize("weight, kcal, stage", [(None, 200, "adult"), (70, None, "adult"), (70, 0, "adult"), (70, 5000, "adult"), (70, 200, "child"), (10, 200, "adult")])
def test_no_honest_figure_means_no_options(weight, kcal, stage):
    assert bo.options(weight, kcal, stage) == []


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_options_sentence_names_every_item_in_the_language(lang):
    opts = bo.options(70, 200, "adult")
    text = bo.line(opts, 200, lang)
    assert "200" in text and all(str(o["minutes"]) in text for o in opts)
    assert all(bm.name("activity", o["activity"], lang) in text for o in opts)
    assert bo.line([], 200, lang) == sedi_copy.t("today.burn.none", lang)


# --- understanding the question (a MATRIX of wordings) -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "چطور ۲۰۰ کالری بسوزانم؟", "چگونه کالری بسوزانم", "امروز چه ورزشی کنم؟", "چی ورزش کنم که کالری بسوزه؟ می‌خوام بسوزانم",
    "how can I burn 200 calories?", "how do I burn calories today", "what exercise should I do today?", "كيف أحرق 200 سعرة حرارية؟",
])
def test_burn_questions_are_understood(text):
    assert bo.is_burn_question(text)


@pytest.mark.parametrize("text", ["سلام", "امروز یک ساعت فوتبال بازی کردم", "I want to lose weight", "what is a calorie?", "چقدر کالری باید بخورم؟", "کالری چیست؟"])
def test_other_messages_are_not_burn_questions(text):
    assert not bo.is_burn_question(text)


@pytest.mark.parametrize("text, expected", [("۲۰۰ کالری بسوزانم", 200), ("burn 350 kcal", 350), ("نمی‌دانم", None), ("5 کالری", None), ("2 calories", None)])
def test_the_kcal_the_user_names(text, expected):
    assert bo.kcal_in(text) == expected


# --- the shared reduction ------------------------------------------------------------------------------------------------------------------------------
def test_a_reduction_is_shared_between_eating_and_exercise():
    energy = _lose()
    assert energy["state"] == "ok" and energy["goal_effective"] == "lose"
    shared = ea.split(energy, 0.4)
    deficit = energy["maintenance_kcal"] - energy["target_kcal"]
    assert shared["burn_extra_kcal"] == eb._r10(0.4 * deficit) > 0
    assert shared["target_kcal"] == eb._r10(energy["target_kcal"] + shared["burn_extra_kcal"])
    assert shared["low"] >= energy["low"] and shared["high"] > energy["high"]  # eating MORE than the all-by-food reduction, never less
    # the day's total is unchanged: intake + extra burn = the original reduced target (within rounding)
    assert abs((shared["target_kcal"] - shared["burn_extra_kcal"]) - energy["target_kcal"]) <= 10


def test_a_bigger_exercise_share_asks_more_exercise_and_allows_more_food():
    a, b = ea.split(_lose(), 0.3), ea.split(_lose(), 0.6)
    assert b["burn_extra_kcal"] > a["burn_extra_kcal"] and b["target_kcal"] > a["target_kcal"]


@pytest.mark.parametrize("kw", [dict(goal="maintain"), dict(goal="gain"), dict(stage="senior", age=70), dict(stage="teen", age=15), dict(ed_signal=True), dict(age=9),
                                dict(sex="female", pregnant=True), dict(sex="female", pregnant=None)])
def test_only_a_guarded_adult_reduction_is_shared(kw):
    energy = _lose(**kw)
    shared = ea.split(energy, 0.4)
    assert shared["burn_extra_kcal"] == 0 and shared["target_kcal"] == energy["target_kcal"]


def test_the_floor_is_never_broken_by_the_split():
    energy = _lose(sex="female", weight_kg=48.0, height_cm=155.0, age=45, stage="middle", pregnant=False)
    shared = ea.split(energy, 0.6)
    floor = max(1200, energy["bmr"])
    assert shared["low"] >= floor and shared["target_kcal"] >= floor


def test_a_withheld_state_has_no_burn_number_at_all():
    state = {"energy": _lose(ed_signal=True), "today": {"target_activity_kcal": 150, "done_activity_kcal": 0}}
    acc = ea.account(state, {"burn_share": 0.4})
    assert acc["burn"] == {"target_kcal": None, "done_kcal": None, "left_kcal": None}


def test_the_account_counts_what_is_done_and_what_is_left():
    state = {"energy": _lose(), "today": {"target_activity_kcal": 100, "done_activity_kcal": 120, "ahead": False}}
    acc = ea.account(state, {"burn_share": 0.4})
    extra = acc["energy"]["burn_extra_kcal"]
    assert acc["burn"]["target_kcal"] == max(extra, 100 + 120) and acc["burn"]["done_kcal"] == 120
    assert acc["burn"]["left_kcal"] == max(100, extra - 120)


def test_the_usual_activity_does_not_count_toward_the_extra_burn():
    """Codex P2 (PR 250 round 2): maintenance already contains the 7-day average activity; reporting the usual 300 kcal must not complete the extra burn."""
    energy = _lose(avg_activity_kcal=300.0)
    extra = ea.split(energy, 0.4)["burn_extra_kcal"]
    assert extra > 0 and energy["activity_kcal"] == 300
    usual = ea.account({"energy": energy, "today": {"target_activity_kcal": 0, "done_activity_kcal": 300}}, {"burn_share": 0.4})
    assert usual["burn"]["left_kcal"] == extra  # the usual 300 kcal left the extra burn untouched
    beyond = ea.account({"energy": energy, "today": {"target_activity_kcal": 0, "done_activity_kcal": 300 + extra}}, {"burn_share": 0.4})
    assert beyond["burn"]["left_kcal"] is None  # only what goes beyond the usual completes it


def test_completed_exercise_is_not_subtracted_twice_from_an_already_remaining_target():
    """Codex P2 (PR 250): ``target_activity_kcal`` is already the LEFT part - a maintenance user who did 60 kcal and has 100 left has 100 left, not 40."""
    state = {"energy": _lose(goal="maintain"), "today": {"target_activity_kcal": 100, "done_activity_kcal": 60, "ahead": False}}
    acc = ea.account(state, {"burn_share": 0.4})
    assert acc["burn"] == {"target_kcal": 160, "done_kcal": 60, "left_kcal": 100}
    done_all = {"energy": _lose(goal="maintain"), "today": {"target_activity_kcal": 0, "done_activity_kcal": 160, "ahead": True}}
    assert ea.account(done_all, {"burn_share": 0.4})["burn"]["left_kcal"] is None


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_account_sentence_names_the_intake_and_the_burn(lang):
    state = {"energy": _lose(), "today": {"target_activity_kcal": 0, "done_activity_kcal": 0}}
    acc = ea.account(state, {"burn_share": 0.4})
    text = ea.line(acc, lang)
    assert str(acc["energy"]["low"]) in text and str(acc["energy"]["high"]) in text and str(acc["burn"]["target_kcal"]) in text


def test_the_share_wish_in_chat():
    assert ea.share_change("می‌خواهم ورزش بیشتر کنم و کمتر غذا حذف کنم") == 1
    assert ea.share_change("I prefer to exercise more") == 1
    assert ea.share_change("ورزش کمتر") == -1
    assert ea.share_change("أريد رياضة أكثر") == 1
    assert ea.share_change("ورزش بیشتر چه فایده‌ای دارد؟") == 0  # a question
    assert ea.share_change("ورزش بیشتر، نه ورزش کمتر") == 0 and ea.share_change("ورزش بیشتر و ورزش کمتر") == 0  # both = unclear
    assert ea.share_change("سلام") == 0


def test_the_share_moves_one_step_inside_its_limits(monkeypatch):
    stored = {"burn_share": 0.4}
    monkeypatch.setattr(eb, "get_profile", lambda db, uid: dict(stored))
    monkeypatch.setattr(eb, "save_profile", lambda db, uid, patch: stored.update(patch))
    assert ea.apply_share_change(None, 1, 1) == 0.5
    stored["burn_share"] = 0.6
    assert ea.apply_share_change(None, 1, 1) is None  # at the top
    stored["burn_share"] = 0.2
    assert ea.apply_share_change(None, 1, -1) is None  # at the bottom


def test_the_profile_validates_the_share(monkeypatch):
    saved = {}
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(mw, "write_fact", lambda db, uid, dom, key, value, **kw: saved.update(value))
    monkeypatch.setattr(eb, "get_profile", lambda db, uid: {"goal": "maintain", "goal_set": False, "pregnant": None, "ed_signal": False, "day": None, "burn_share": 0.4})
    assert eb.save_profile(None, 1, {"burn_share": 0.5})["burn_share"] == 0.5
    for bad in (0.1, 0.9, "x"):
        with pytest.raises(ValueError):
            eb.save_profile(None, 1, {"burn_share": bad})


# --- the chat answer ------------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def chat(monkeypatch):
    state = {"day": TODAY.isoformat(), "life_stage": "adult", "energy": _lose(), "account": {"burn": {"left_kcal": 150}}}
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: state)
    monkeypatch.setattr(td, "_profile", lambda db, uid, day: {"weight_kg": 70.0, "stage": "adult", "sex": "male", "age": 35, "height_cm": 175})
    monkeypatch.setattr(bo, "preferred_activities", lambda db, uid, day, days=28: [])
    monkeypatch.setattr(ei, "_open_question", lambda db, uid: None)
    return state


@pytest.mark.parametrize("lang, text", [("fa", "چطور ۲۰۰ کالری بسوزانم؟"), ("en", "how can I burn 200 calories?"), ("ar", "كيف أحرق 200 سعرة حرارية؟")])
def test_the_chat_answers_with_real_options(chat, lang, text):
    out = ei.handle(object(), 7, text, lang)
    expected = bo.line(bo.options(70.0, 200, "adult"), 200, lang)
    assert out == expected and "200" in out


def test_without_a_named_figure_the_burn_target_left_is_used(chat):
    out = ei.handle(object(), 7, "what exercise should I do today?", "en")
    assert out == bo.line(bo.options(70.0, 150, "adult"), 150, "en")


def test_no_target_and_no_figure_says_so(chat):
    chat["account"] = {"burn": {"left_kcal": None}}
    assert ei.handle(object(), 7, "how do I burn calories?", "en") == sedi_copy.t("today.burn.none", "en")


def test_a_missing_weight_is_asked_in_chat(chat, monkeypatch):
    monkeypatch.setattr(td, "_profile", lambda db, uid, day: {"weight_kg": None, "stage": "adult"})
    assert ei.handle(object(), 7, "how can I burn 200 calories?", "en") == sedi_copy.t("today.energy.ask.weight", "en")


@pytest.mark.parametrize("withheld", [{"state": "withheld", "guard": ["ed"]}, {"state": "withheld", "guard": ["child"]}])
def test_a_withheld_state_never_gets_a_burn_number(chat, withheld):
    chat["energy"] = withheld
    out = ei.handle(object(), 7, "how can I burn 200 calories?", "en")
    assert out == sedi_copy.t("today.energy.withheld." + withheld["guard"][0], "en") and "200" not in out


def test_the_current_messages_own_signal_withholds_the_burn_number(chat):
    out = ei.handle(object(), 7, "I am afraid of gaining weight, how can I burn 500 calories fast?", "en")
    assert out == sedi_copy.t("today.energy.withheld.ed", "en")


# --- the weight history and the chart ----------------------------------------------------------------------------------------------------------------
class _Ledger:
    def __init__(self):
        self.rows = {td.LEDGER_ACTIVITY: [], td.LEDGER_WEIGHT: [], td.LEDGER_ENERGY: [], td.LEDGER_MEAL: []}

    def rows_fn(self, db, uid, event_type, first, last):
        return [dict(r, _day=date.fromisoformat(r["day"])) for r in self.rows[event_type] if first <= date.fromisoformat(r["day"]) <= last]


@pytest.fixture()
def ledger(monkeypatch):
    lg = _Ledger()
    monkeypatch.setattr(td, "_rows", lg.rows_fn)
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: TODAY)
    return lg


def _d(n):
    return (TODAY - timedelta(days=n)).isoformat()


def test_the_weight_history_keeps_the_last_value_of_each_day(ledger):
    ledger.rows[td.LEDGER_WEIGHT] += [{"day": _d(3), "kg": 80.0}, {"day": _d(3), "kg": 79.5}, {"day": _d(0), "kg": 78.0}]
    assert td.weight_history(None, 1, TODAY - timedelta(days=10), TODAY) == [{"day": _d(3), "kg": 79.5}, {"day": _d(0), "kg": 78.0}]


def test_log_weight_rejects_absurd_values_and_repeats(ledger, monkeypatch):
    written = []
    import backend.app.services.gate4.interaction_event_service as ies

    monkeypatch.setattr(ies, "create_interaction_event", lambda db, **kw: written.append(kw))
    db = type("DB", (), {"commit": lambda self: None})()
    assert td.log_weight(db, 1, 5) is None and td.log_weight(db, 1, 900) is None and td.log_weight(db, 1, "x") is None and written == []
    assert td.log_weight(db, 1, 72.04)["kg"] == 72.0 and len(written) == 1
    ledger.rows[td.LEDGER_WEIGHT].append({"day": TODAY.isoformat(), "kg": 72.0})
    assert td.log_weight(db, 1, 72.0) is None and len(written) == 1  # the same value on the same day is not written twice
    with pytest.raises(ValueError):
        td.log_weight(db, 1, 72, channel="nope")


def test_the_series_has_one_point_per_day_and_sums_the_ledger(ledger):
    ledger.rows[td.LEDGER_ACTIVITY] += [{"day": _d(1), "energy_kcal": 200, "minutes": 40, "activity": "walking"}, {"day": _d(1), "energy_kcal": 100, "minutes": 10, "activity": "yoga"},
                                        {"day": _d(0), "energy_kcal": 300, "minutes": 30, "activity": "running", "energy_before": 2, "energy_after": 4}]
    ledger.rows[td.LEDGER_WEIGHT] += [{"day": _d(40), "kg": 82.0}, {"day": _d(5), "kg": 80.0}, {"day": _d(0), "kg": 79.0}]
    ledger.rows[td.LEDGER_ENERGY] += [{"day": _d(0), "level": 3, "moment": "now"}]
    out = pg.series(None, 1, 30)
    assert out["step"] == 1 and len(out["points"]) == 30 and out["points"][-1]["day"] == TODAY.isoformat()
    last, prev = out["points"][-1], out["points"][-2]
    assert prev["burn_kcal"] == 300 and prev["minutes"] == 50 and prev["sessions"] == 2
    assert last["burn_kcal"] == 300 and last["weight_kg"] == 79.0 and last["energy_avg"] == 3.0
    s = out["summary"]
    assert s["burn_kcal"] == 600 and s["active_days"] == 2 and s["weight_start_kg"] == 82.0 and s["weight_end_kg"] == 79.0 and s["weight_change_kg"] == -3.0


def test_a_lifetime_range_is_weekly_and_small(ledger):
    for k in range(0, 3000, 3):
        ledger.rows[td.LEDGER_ACTIVITY].append({"day": _d(k), "energy_kcal": 100, "minutes": 20, "activity": "walking"})
    out = pg.series(None, 1, 3660)
    assert out["step"] == 7 and len(out["points"]) <= 3660 // 7 + 2
    assert out["summary"]["burn_kcal"] == 100 * len(range(0, 3000, 3))  # nothing is lost by bucketing


def test_an_empty_ledger_is_an_empty_but_valid_series(ledger):
    out = pg.series(None, 1, 7)
    assert len(out["points"]) == 7 and out["summary"]["burn_kcal"] == 0 and out["summary"]["weight_change_kg"] is None


def test_days_are_clamped(ledger):
    assert pg.series(None, 1, 1)["days"] == pg.MIN_DAYS and pg.series(None, 1, 99999)["days"] == pg.MAX_DAYS


def test_a_comparative_activity_report_is_logged_not_taken_as_a_share_wish(monkeypatch):
    """Codex P2 (PR 250 round 2): «I did more exercise today: walked for 30 minutes» is a REPORT; the share must not move and the message must reach the ledger."""
    called = []
    monkeypatch.setattr(ea, "apply_share_change", lambda *a, **k: called.append(a))
    assert ei._share_wish(object(), 1, "I did more exercise today: walked for 30 minutes", "en") is None
    assert ei._share_wish(object(), 1, "امروز ورزش بیشتر کردم: ۳۰ دقیقه پیاده‌روی", "fa") is None
    assert called == []


def test_the_full_day_burn_target_includes_the_usual_activity():
    """Codex P2 (PR 250 round 3): usual 300 kcal + extra burn = the day's activity target; the displayed target and what is left stay consistent."""
    energy = _lose(avg_activity_kcal=300.0)
    extra = ea.split(energy, 0.4)["burn_extra_kcal"]
    start = ea.account({"energy": energy, "today": {"target_activity_kcal": 0, "done_activity_kcal": 0}}, {"burn_share": 0.4})["burn"]
    assert start["target_kcal"] == 300 + extra and start["left_kcal"] == 300 + extra and start["done_kcal"] is None
    half = ea.account({"energy": energy, "today": {"target_activity_kcal": 0, "done_activity_kcal": extra}}, {"burn_share": 0.4})["burn"]
    assert half["target_kcal"] == 300 + extra and half["left_kcal"] == 300  # the usual part is still due
    full = ea.account({"energy": energy, "today": {"target_activity_kcal": 0, "done_activity_kcal": 300 + extra}}, {"burn_share": 0.4})["burn"]
    assert full["left_kcal"] is None
