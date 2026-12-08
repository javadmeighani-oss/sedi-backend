"""R-162: a programme step is ticked ONCE however it is answered - the app, the chat sentence or the notification - and every path reaches the same owner
(card, ledger, I7). DB-less: fakes."""
from __future__ import annotations

from datetime import date

import pytest

from backend.app.services.i8 import programme_chat as pc
from backend.app.services.i8 import programmes as pg

DAY = date(2026, 12, 7)  # a Monday


def _card():
    return {"id": "p1", "domain": "exercise", "kind": "home", "title": "تمرینات صبحگاهی", "status": "active", "created_day": "2026-12-01", "skips": [],
            "created_at": "2026-12-01T00:00:00",
            "items": [{"key": "i1", "activity": "stretching", "days": [1, 3], "minutes": 5, "time": "07:00", "name": "گرم کردن"},
                      {"key": "i2", "activity": "home_workout", "days": [1, 3], "minutes": 15, "time": None, "name": "اسکات"},
                      {"key": "i3", "activity": "home_workout", "days": [2], "minutes": 15, "time": None, "name": "پلانک"}]}


def _meal_card():
    return {"id": "m1", "domain": "nutrition", "kind": "maintenance", "title": "غذای هفته", "status": "active", "created_day": "2026-12-01", "skips": [],
            "created_at": "2026-12-02T00:00:00",
            "items": [{"key": "i1", "slot": "lunch", "days": [1], "foods": [{"food": "chicken_breast", "qty": 1}], "time": None, "name": "ناهار"}]}


@pytest.fixture
def env(monkeypatch):
    store = {"cards": {"p1": _card(), "m1": _meal_card()}, "done": {}, "logged": [], "skipped": []}
    monkeypatch.setattr(pg, "find", lambda db, uid, pid: store["cards"].get(pid))
    monkeypatch.setattr(pg, "_items", lambda db, uid: list(store["cards"].values()))
    monkeypatch.setattr(pg, "_today", lambda db, uid, now: DAY)
    monkeypatch.setattr(pg, "_done_rows", lambda db, uid, p, a, b: [{"item": k, "_day": DAY} for (pid, k) in store["done"] if pid == p["id"]])

    def fake_log_activity(db, uid, activity, minutes, **kw):
        store["logged"].append(("activity", kw["extra"]["item"]))
        store["done"][(kw["extra"]["programme_id"], kw["extra"]["item"])] = True
        return {"energy_kcal": 50}

    def fake_log_meal(db, uid, foods, kcal, **kw):
        store["logged"].append(("meal", kw["extra"]["item"]))
        store["done"][(kw["extra"]["programme_id"], kw["extra"]["item"])] = True
        return {"kcal": kcal}

    monkeypatch.setattr(pg.td, "log_activity", fake_log_activity)
    monkeypatch.setattr(pg.td, "log_meal", fake_log_meal)
    monkeypatch.setattr(pg.td, "_profile", lambda db, uid, day: {"weight_kg": 70})

    def fake_skip(db, uid, pid, key, reason, **kw):
        if (pid, key) in store["done"]:
            raise pg.ProgrammeError("ITEM_ALREADY_DONE")
        store["skipped"].append((pid, key, reason))
        return {"line": ""}

    monkeypatch.setattr(pg, "record_skip", fake_skip)
    monkeypatch.setattr(pg, "_adherence", lambda db, uid, p, today, days: {"planned": 4, "done": 2, "percent": 50})
    store["db"] = type("D", (), {"rollback": lambda s: None, "commit": lambda s: None})()
    return store


def test_a_timed_session_step_ticks_its_untimed_sibling_moves_that_day(env):
    out = pg.tick(env["db"], 1, "p1", "i1", done=True, channel="notification")
    assert [it["key"] for it in out["items"]] == ["i1", "i2"]  # i3 is planned on Tuesday only
    assert {k for _t, k in env["logged"]} == {"i1", "i2"}


def test_a_second_tick_is_not_counted_again(env):
    pg.tick(env["db"], 1, "p1", "i1", done=True, channel="notification")
    again = pg.tick(env["db"], 1, "p1", "i1", done=True, channel="chat")
    assert again["items"] == [] and len(env["logged"]) == 2


def test_not_done_from_the_tray_maps_its_reason_and_skips_the_whole_session(env):
    out = pg.tick(env["db"], 1, "p1", "i1", done=False, reason="busy_now", channel="notification")
    assert [(k, r) for _p, k, r in env["skipped"]] == [("i1", "no_time"), ("i2", "no_time")]
    assert out["done"] is False


@pytest.mark.parametrize("tray,mapped", [("no_time", "no_time"), ("not_feeling_well", "tired"), ("dont_like", "other"), ("zzz", "other"), (None, "other"), ("pain", "pain")])
def test_tray_reasons_map_onto_the_five_programme_reasons(tray, mapped):
    assert pg.skip_reason_from(tray) == mapped and mapped in pg.SKIP_REASONS


def test_the_event_marker_finds_the_programme_and_the_step(env):
    assert pg.tick_from_event_notes(env["db"], 1, "programme:p1:i1", done=True)["items"]
    assert pg.tick_from_event_notes(env["db"], 1, "something else", done=True) is None
    assert pg.tick_from_event_notes(env["db"], 1, None, done=True) is None


@pytest.mark.parametrize("text", ["تمرین امروزم را انجام دادم", "I did my workout today", "أنهيت تمرين اليوم", "ورزشم رو کردم"])
def test_the_chat_ticks_todays_session_and_says_what_it_recorded(env, text):
    reply = pc.handle(env["db"], 1, text, "fa")
    assert reply and "تمرینات صبحگاهی" in reply and "50" in reply  # the week percent
    assert {k for _t, k in env["logged"]} == {"i1", "i2"}


@pytest.mark.parametrize("text,reason", [("امروز تمرین نکردم چون خسته بودم", "tired"), ("I did not train today, I had no time", "no_time"), ("تمرین امروز نشد چون درد داشتم", "pain")])
def test_the_chat_records_not_done_with_the_reason(env, text, reason):
    reply = pc.handle(env["db"], 1, text, "fa")
    assert reply and "تمرینات صبحگاهی" in reply
    assert {r for _p, _k, r in env["skipped"]} == {reason}


def test_a_planned_meal_is_ticked_by_its_slot(env):
    reply = pc.handle(env["db"], 1, "ناهار برنامه را خوردم", "fa")
    assert reply and "غذای هفته" in reply and env["logged"] == [("meal", "i1")]


@pytest.mark.parametrize("text", ["تمرین امروز را انجام بدهم؟", "فردا تمرین می‌کنم", "I will do my workout tomorrow", "سلام", "ناهار خوردم", "I had lunch"])
def test_questions_future_talk_and_unrelated_sentences_are_left_to_the_normal_chat(env, text):
    assert pc.handle(env["db"], 1, text, "fa") is None and env["logged"] == [] and env["skipped"] == []


def test_nothing_planned_today_leaves_the_chat_alone(env, monkeypatch):
    monkeypatch.setattr(pg, "_today", lambda db, uid, now: date(2026, 12, 9))  # Wednesday: only i1/i2 planned... make it Thursday instead
    monkeypatch.setattr(pg, "_today", lambda db, uid, now: date(2026, 12, 10))
    assert pc.handle(env["db"], 1, "تمرین امروزم را انجام دادم", "fa") is None


# ---------------------------------------------------------------------------------------------- the merged fitness plan + how-to (R-162)
from backend.app.services.i8 import programme_interview as pi  # noqa: E402
from backend.app.services.i8 import move_library as ml  # noqa: E402


@pytest.mark.parametrize("text", ["می‌خواهم یک برنامهٔ تناسب اندام برایم آماده کنی", "I want you to build me a fitness programme", "أريد برنامج لياقة بدنية"])
def test_the_fitness_wish_starts_the_scope_question(text):
    assert pi.start_domain(text) == "fitness"


@pytest.mark.parametrize("text", ["می‌خواهم یک برنامهٔ غذایی و ورزشی ادغامی بسازی", "I want a nutrition and exercise programme together"])
def test_a_merged_wish_goes_straight_to_the_exercise_part_of_a_bundle(text):
    assert pi.start_domain(text) == "both"


def test_plain_wishes_are_unchanged():
    assert pi.start_domain("می‌خواهم یک برنامهٔ ورزشی برایم آماده کنی") == "exercise"
    assert pi.start_domain("می‌خواهم یک برنامهٔ غذایی برایم آماده کنی") == "nutrition"


@pytest.mark.parametrize("answer,expect", [("هر دو را ادغام کن", ("exercise", True)), ("برنامه غذایی", ("nutrition", False)), ("تمرینات ورزشی روزانه", ("exercise", False)),
                                          ("both together please", ("exercise", True)), ("تغذیه و ورزش", ("exercise", True))])
def test_the_scope_answer_picks_the_programme(monkeypatch, answer, expect):
    seen = {}
    monkeypatch.setattr(pi, "_begin", lambda db, uid, domain, text, lang, bundle=None: seen.update(domain=domain, bundle=bool(bundle)) or "next")
    assert pi._answer_scope(None, 1, {"domain": "fitness", "tries": {}}, answer, "fa") == "next"
    assert (seen["domain"], seen["bundle"]) == expect


def test_an_unclear_scope_answer_asks_again_then_lets_the_chat_go(monkeypatch):
    monkeypatch.setattr(pi, "_write", lambda *a, **k: None)
    monkeypatch.setattr(pi, "_clear", lambda *a, **k: None)
    draft = {"domain": "fitness", "tries": {}}
    assert pi._answer_scope(None, 1, draft, "نمی‌دانم", "fa")
    assert pi._answer_scope(None, 1, draft, "هوم", "fa")
    assert pi._answer_scope(None, 1, draft, "چی", "fa") is None


def test_an_exercise_step_keeps_a_valid_library_move_and_drops_an_unknown_one():
    move = next(iter(ml.MOVES))
    base = {"activity": "home_workout", "days": [1], "minutes": 5}
    assert pg._clean_exercise_item({**base, "move": move}, 0)["move"] == move
    assert "move" not in pg._clean_exercise_item({**base, "move": "no_such_move"}, 0)
    assert "move" not in pg._clean_exercise_item(base, 0)


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_how_is_the_library_answer_of_the_move_and_none_without_one(lang):
    move = next(iter(ml.MOVES))
    how = pg._how({"move": move}, lang)
    assert how and len(how) > 40
    assert pg._how({}, lang) is None


def test_the_session_builder_carries_the_move_id_of_every_strength_step():
    items = pi._session_items({"minutes": 40, "days": 3, "focus": ["legs", "core"]}, "fa")
    moves = [it for it in items if it.get("move")]
    assert moves and all(it["move"] in ml.MOVES for it in moves)
    assert not items[0].get("move") and items[0].get("role") == "warm_up"  # R-164: the warm-up is the session's own step, not a library move


@pytest.mark.parametrize("slot", pg.SLOTS)
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_a_meal_step_carries_how_to_eat_it(slot, lang):
    how = pg._how({"slot": slot, "foods": []}, lang)
    assert how and len(how) > 30


# ---- Codex round 1 (PR #275): negation, past day, schedule day ----------------------------------------------------------------
def test_negated_done_word_is_a_not_done_answer():
    from backend.app.services.i8 import programme_chat as pc

    for text in ("I have not done my workout today", "I never did my workout today", "I did not do my workout, I was tired"):
        got = pc._kind(text)
        assert got is not None and got[2] is False, text
    assert pc._kind("I did my workout today")[2] is True


def test_past_day_reports_do_not_tick_today():
    from backend.app.services.i8 import programme_chat as pc

    for text in ("I did my workout yesterday", "دیروز تمرین را انجام دادم", "أنهيت التمرين أمس", "I trained two days ago"):
        assert pc._kind(text) is None, text
