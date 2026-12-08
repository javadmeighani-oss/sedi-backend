"""R-159 / R-160: «not done» + reason on a programme item (card, ledger, I7, feedback) and the nutrition that goes with an exercise programme. DB-less: fakes."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import programme_nutrition as pn
from backend.app.services.i8 import programmes as pg

DAY = date(2026, 12, 7)  # a Monday (isoweekday 1)


def _card(kind="home", days=(1, 3)):
    return {"id": "p1", "domain": "exercise", "kind": kind, "title": "تمرینات صبحگاهی", "status": "active", "created_day": "2026-12-01", "skips": [],
            "items": [{"key": "a1", "activity": "home_workout", "days": list(days), "minutes": 10}]}


@pytest.fixture
def env(monkeypatch):
    store = {"card": _card(), "events": [], "i7": [], "feedback": []}
    monkeypatch.setattr(pg, "find", lambda db, uid, pid: store["card"] if pid == "p1" else None)
    monkeypatch.setattr(pg, "_replace", lambda db, uid, p: store.update(card=p))
    monkeypatch.setattr(pg, "_today", lambda db, uid, now: DAY)
    monkeypatch.setattr(pg, "_done_rows", lambda db, uid, p, a, b: store.get("done", []))
    monkeypatch.setattr(pg, "_event", lambda db, uid, et, sid, meta, ch: store["events"].append((et, meta)))

    class _U:
        @staticmethod
        def record_not_done(db, uid, **kw):
            store["i7"].append(kw)

    import backend.app.services.i7 as i7pkg
    monkeypatch.setattr(i7pkg, "user_done", _U, raising=False)
    import sys
    monkeypatch.setitem(sys.modules, "backend.app.services.i7.user_done", _U)

    class _DB:
        def commit(self): pass
        def rollback(self): pass

    store["db"] = _DB()
    monkeypatch.setattr(pg, "add_feedback", lambda db, uid, pid, rating, **kw: store["feedback"].append(rating) or {"programme": store["card"], "line": ""})
    return store


@pytest.mark.parametrize("reason", pg.SKIP_REASONS)
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_a_skip_is_kept_on_the_card_the_ledger_and_i7(env, reason, lang):
    out = pg.record_skip(env["db"], 1, "p1", "a1", reason, lang=lang)
    assert out["programme"]["skips"] == [{"day": "2026-12-07", "item": "a1", "reason": reason}]
    assert out["line"] == sedi_copy.t(f"programme.skip.{reason}", lang)
    assert env["events"][0][0] == pg.LEDGER_SKIP and env["events"][0][1]["reason"] == reason
    assert env["i7"][0]["reason"] == reason and env["i7"][0]["domain"] == "plan" and env["i7"][0]["kind"] == "plan"


def test_pain_and_too_hard_also_become_the_programme_feedback(env):
    pg.record_skip(env["db"], 1, "p1", "a1", "pain")
    pg.record_skip(env["db"], 1, "p1", "a1", "too_hard")
    pg.record_skip(env["db"], 1, "p1", "a1", "tired")
    assert env["feedback"] == ["pain", "hard"]


def test_one_skip_per_item_and_day_and_the_last_reason_wins(env):
    pg.record_skip(env["db"], 1, "p1", "a1", "tired")
    out = pg.record_skip(env["db"], 1, "p1", "a1", "no_time")
    assert out["programme"]["skips"] == [{"day": "2026-12-07", "item": "a1", "reason": "no_time"}]


@pytest.mark.parametrize("args,code", [(("p1", "a1", "bored"), "REASON_INVALID"), (("zz", "a1", "tired"), "PROGRAMME_NOT_FOUND"), (("p1", "zz", "tired"), "ITEM_NOT_FOUND")])
def test_bad_input_is_refused_and_leaves_nothing(env, args, code):
    with pytest.raises(pg.ProgrammeError) as e:
        pg.record_skip(env["db"], 1, *args)
    assert e.value.code == code and not env["events"] and not env["i7"]


def test_a_done_item_is_never_turned_into_not_done(env):
    env["done"] = [{"item": "a1", "_day": DAY}]
    with pytest.raises(pg.ProgrammeError) as e:
        pg.record_skip(env["db"], 1, "p1", "a1", "tired")
    assert e.value.code == "ITEM_ALREADY_DONE"


def test_a_paused_programme_takes_no_skip(env):
    env["card"]["status"] = "paused"
    with pytest.raises(pg.ProgrammeError):
        pg.record_skip(env["db"], 1, "p1", "a1", "tired")


def test_the_week_log_shows_done_skipped_missed_and_today_on_planned_days_only(env, monkeypatch):
    card = _card(days=(1, 3, 5))  # Mon, Wed, Fri
    card["skips"] = [{"day": "2026-12-04", "item": "a1", "reason": "pain"}]  # Friday
    monkeypatch.setattr(pg, "_done_rows", lambda db, uid, p, a, b: [{"item": "a1", "_day": date(2026, 12, 2)}])  # Wednesday done
    log = pg._item_logs(None, 1, card, DAY)["a1"]
    assert [(r["day"], r["state"], r["reason"]) for r in log] == [("2026-12-02", "done", None), ("2026-12-04", "skipped", "pain"), ("2026-12-07", "today", None)]


def test_the_summary_tells_chat_the_last_skip_reason(env, monkeypatch):
    card = {"id": "p1", "status": "active", "title": "تمرینات صبحگاهی", "week": {"percent": 50},
            "items": [{"log": [{"day": "2026-12-04", "state": "skipped", "reason": "tired"}]}]}
    monkeypatch.setattr(pg, "list_programmes", lambda db, uid: [card])
    lines = pg.summary_lines(None, 1, "fa")
    assert len(lines) == 2 and sedi_copy.t("programme.skip.reason.tired", "fa") in lines[1]


# ---------------------------------------------------------------- nutrition that goes with the exercise
def _state(withheld=False, goal="maintain"):
    return {"day": "2026-12-07", "energy": {"goal_effective": goal, "guard": ["ed"] if withheld else []}}


@pytest.fixture
def food(monkeypatch):
    from backend.app.services.i8 import food_chat as fc

    cfg = {"state": _state(), "allergy": (True, set())}
    monkeypatch.setattr(fc, "_state", lambda db, uid, lang: cfg["state"])
    monkeypatch.setattr(fc, "_withheld", lambda state: bool(state["energy"]["guard"]))
    monkeypatch.setattr(fc, "_allergens", lambda db, uid: cfg["allergy"])
    monkeypatch.setattr(fc, "_eaten_foods", lambda db, uid, day: [])
    return cfg


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_a_fitness_programme_gets_a_bite_before_and_after_with_real_foods(food, lang):
    out = pn.pairing(None, 1, _card("gym"), lang)
    assert out["status"] == "ok"
    for part, tip in (("before", "programme.nutrition.before.tip"), ("after", "programme.nutrition.after.tip")):
        assert out[part]["tip"] == sedi_copy.t(tip, lang) and out[part]["items"]
        assert all(i["name"] and i["kcal"] > 0 and i["qty"] > 0 for i in out[part]["items"])


def test_a_reduction_goal_is_served_light_and_never_sweets(food):
    food["state"] = _state(goal="lose")
    out = pn.pairing(None, 1, _card("home"), "en")
    from backend.app.services.i8 import food_energy as fe

    assert out["before"]["kcal"] < pn._DEFAULT[0] and out["after"]["kcal"] < pn._DEFAULT[1]
    for i in out["before"]["items"] + out["after"]["items"]:
        assert fe.FOODS[i["food"]]["kind"] not in fe.TREATS


def test_an_allergen_is_never_suggested(food):
    food["allergy"] = (True, {"nuts", "dairy", "egg", "gluten"})
    from backend.app.services.i8 import food_energy as fe

    out = pn.pairing(None, 1, _card("gym"), "en")
    for i in out["before"]["items"] + out["after"]["items"]:
        assert not (fe.FOODS[i["food"]]["allergens"] & {"nuts", "dairy", "egg", "gluten"})


def test_no_allergy_answer_asks_first_and_a_guard_withholds_everything(food):
    food["allergy"] = (False, set())
    out = pn.pairing(None, 1, _card("gym"), "fa")
    assert out["status"] == "ask_allergy" and out["message"] == sedi_copy.t("programme.nutrition.ask_allergy", "fa") and not out["before"]
    food["allergy"], food["state"] = (True, set()), _state(withheld=True)
    assert pn.pairing(None, 1, _card("gym"), "fa")["status"] == "withheld"


def test_physio_and_nutrition_programmes_get_nothing_and_errors_are_silent(food, monkeypatch):
    assert pn.pairing(None, 1, _card("physio"), "fa")["status"] == "none"
    assert pn.pairing(None, 1, {**_card(), "domain": "nutrition"}, "fa")["status"] == "none"
    from backend.app.services.i8 import food_chat as fc

    monkeypatch.setattr(fc, "_state", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    assert pn.pairing(None, 1, _card("gym"), "fa")["status"] == "none"


def test_recovery_pool_is_protein_only_for_every_goal():
    """Codex P2: the after-session bite is a PROTEIN bite - never baklava / honey / jam, whatever the goal or the user's own foods."""
    from backend.app.services.i8 import food_energy as fe
    from backend.app.services.i8 import programme_nutrition as pn

    for goal in ("lose", "maintain", "gain"):
        opts = fe.options(280, allergens=set(), prefer=["honey", "jam", "baklava"], goal=goal, count=3, only=pn._RECOVERY)
        assert opts, goal
        assert all(o["food"] in pn._RECOVERY for o in opts), (goal, opts)
        assert all(fe.FOODS[o["food"]]["kind"] not in fe.TREATS for o in opts)
    assert all(fid in fe.FOODS for fid in pn._RECOVERY)
    # the general selector is unchanged when no pool is named (still adds a treat for a gain)
    assert any(fe.FOODS[o["food"]]["kind"] in fe.TREATS for o in fe.options(300, goal="gain", count=4))


# ---------------------------------------------------------------- R-164 (D-763 item 8): a light daily session gets a LIGHT bite
def _light_card(kind="home", minutes=(5, 5, 5, 5, 5, 5), days=(1, 2, 3, 4, 5, 6, 7)):
    return {"id": "p2", "domain": "exercise", "kind": kind, "title": "x", "status": "active", "items": [{"key": f"i{n}", "days": list(days), "minutes": m} for n, m in enumerate(minutes)]}


def test_the_daily_light_session_gets_a_light_bite_never_a_shake_or_chicken(food):
    out = pn.pairing(None, 1, _light_card(), "fa")
    assert out["status"] == "ok" and out["after"]["kcal"] == pn._KCAL_LIGHT[1] and out["before"]["kcal"] == pn._KCAL_LIGHT[0]
    assert {i["food"] for i in out["after"]["items"]} <= pn._RECOVERY_LIGHT
    assert not {i["food"] for i in out["after"]["items"]} & {"protein_shake", "chicken_breast", "tuna_can"}


@pytest.mark.parametrize("card,light", [(_light_card(minutes=(30,)), True), (_light_card(minutes=(60,)), False), (_light_card("gym", (30,)), False),
                                        (_light_card("home", (40, 40), days=(1,)), False), (_card("home"), True)])
def test_what_counts_as_a_light_session(card, light):
    assert pn._is_light(card) is light
