"""R-145..R-148: durable exercise / nutrition programmes - store + validation + guards, done / feedback in the one ledger, the chart OF a programme,
and the feedback-scaled load of the daily moves. DB-less: the I6 store, the ledger and the profile are replaced by small fakes."""
from datetime import date, datetime

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import body_model as bm
from backend.app.services.i8 import burn_options as bo
from backend.app.services.i8 import energy_budget as eb
from backend.app.services.i8 import food_chat as fc
from backend.app.services.i8 import food_energy as fe
from backend.app.services.i8 import programmes as pg
from backend.app.services.i8 import today as td

TODAY = date(2026, 12, 7)  # a Monday (ISO weekday 1)
FOOD = next(f for f, row in fe.FOODS.items() if not row["allergens"] and row["kcal"] >= 50)  # a real, allergen-free food of the catalog


class _Db:
    def commit(self):  # noqa: D401
        return None


class _World:
    """The fakes: one I6 blob, one ledger, one profile."""

    def __init__(self):
        self.blob = {}
        self.ledger = []  # (event_type, meta)
        self.profile = {"age": 35, "stage": "adult", "sex": "male", "weight_kg": 80.0, "height_cm": 180.0}
        self.energy = {"goal": "maintain", "pregnant": None, "ed_signal": False}
        self.allergens = (True, set())
        self.today = TODAY


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(pg, "_stored", lambda db, uid: world.blob)
    monkeypatch.setattr(pg, "_write", lambda db, uid, blob: world.blob.update(blob))
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: world.today)
    monkeypatch.setattr(td, "_profile", lambda db, uid, day: dict(world.profile))
    monkeypatch.setattr(eb, "get_profile", lambda db, uid: dict(world.energy))
    monkeypatch.setattr(fc, "_allergens", lambda db, uid: world.allergens)

    def rows(db, uid, event_type, first, last):
        out = []
        for seq, (et, meta) in enumerate(world.ledger):
            if et != event_type:
                continue
            d = date.fromisoformat(meta["day"])
            if first <= d <= last:
                out.append({**meta, "_day": d, "_seq": seq})
        return out

    monkeypatch.setattr(td, "_rows", rows)

    def event(db, user_id, event_type, source, source_type=None, source_id=None, metadata=None, **kw):
        world.ledger.append((event_type, dict(metadata or {})))

    import backend.app.services.gate4.interaction_event_service as ies

    monkeypatch.setattr(ies, "create_interaction_event", lambda db, **kw: event(db, **kw))
    return world


def _walk(**over):
    return {"domain": "exercise", "kind": "walking", "title": "پیاده‌روی صبح", "items": [{"activity": "walking", "days": [1, 3, 5], "minutes": 30, "time": "07:00"}], **over}


def _diet(**over):
    base = {"domain": "nutrition", "kind": "weight_loss", "title": "کاهش وزن",
            "items": [{"slot": "breakfast", "time": "08:00", "foods": [{"food": FOOD, "qty": 1}]}]}
    return {**base, **over}


def _id(w):
    return w.blob["items"][0]["id"]


# ---- store + validation -------------------------------------------------------------------------------------------------------------------------
def test_an_exercise_programme_is_stored_with_computed_minutes_and_session_kcal(w):
    p = pg.create_programme(_Db(), 1, domain="exercise", kind="gym", title="باشگاه", items=[{"activity": "weights", "days": [1, 3], "sets": 3, "reps": 10}])
    assert p["items"][0]["key"] == "i1" and p["items"][0]["minutes"] == 5  # 3 x (10 x 4 s + 60 s) = 300 s
    card = pg.list_programmes(_Db(), 1)[0]
    assert card["items"][0]["kcal"] == bm.energy_kcal("weights", 5, 80.0)
    assert card["status"] == "active" and card["created_day"] == TODAY.isoformat()


@pytest.mark.parametrize("patch, code", [
    ({"domain": "sleep"}, "DOMAIN_INVALID"),
    ({"kind": "yoga_x"}, "KIND_INVALID"),
    ({"title": "  "}, "TITLE_REQUIRED"),
    ({"source": "web"}, "SOURCE_INVALID"),
    ({"items": []}, "ITEMS_REQUIRED"),
    ({"items": [{"activity": "flying", "minutes": 10}]}, "ACTIVITY_UNKNOWN"),
    ({"items": [{"activity": "walking"}]}, "MINUTES_REQUIRED"),
    ({"items": [{"activity": "walking", "minutes": 10, "days": [0, 9]}]}, "DAYS_INVALID"),
    ({"items": [{"activity": "walking", "minutes": 10, "time": "25:00"}]}, "TIME_INVALID"),
    ({"items": [{"activity": "walking", "minutes": 700}]}, "NUMBER_INVALID"),
])
def test_invalid_exercise_programmes_are_refused(w, patch, code):
    with pytest.raises(pg.ProgrammeError) as e:
        pg.create_programme(_Db(), 1, **{**_walk(), **patch})
    assert e.value.code == code and not w.blob


def test_the_same_title_replaces_the_programme_and_keeps_its_history(w):
    first = pg.create_programme(_Db(), 1, **_walk())
    pg.add_feedback(_Db(), 1, first["id"], "ok")
    again = pg.create_programme(_Db(), 1, **_walk(items=[{"activity": "walking", "minutes": 45}]))
    assert again["id"] == first["id"] and len(w.blob["items"]) == 1
    assert w.blob["items"][0]["items"][0]["minutes"] == 45 and len(w.blob["items"][0]["feedback"]) == 1


def test_the_number_of_programmes_is_bounded(w):
    for i in range(pg.MAX_PROGRAMMES):
        pg.create_programme(_Db(), 1, **_walk(title=f"p{i}"))
    with pytest.raises(pg.ProgrammeError) as e:
        pg.create_programme(_Db(), 1, **_walk(title="one more"))
    assert e.value.code == "TOO_MANY_PROGRAMMES"


# ---- nutrition guards ---------------------------------------------------------------------------------------------------------------------------
def test_a_nutrition_programme_needs_the_allergy_answer_first(w):
    w.allergens = (False, set())
    with pytest.raises(pg.ProgrammeError) as e:
        pg.create_programme(_Db(), 1, **_diet(kind="maintenance"))
    assert e.value.code == "ALLERGY_FIRST"


def test_an_allergen_and_an_unknown_food_are_refused(w):
    nut = next(f for f, row in fe.FOODS.items() if row["allergens"])
    w.allergens = (True, set(fe.FOODS[nut]["allergens"]))
    with pytest.raises(pg.ProgrammeError) as e:
        pg.create_programme(_Db(), 1, **_diet(kind="maintenance", items=[{"slot": "snack", "foods": [{"food": nut, "qty": 1}]}]))
    assert e.value.code == "ALLERGEN_BLOCKED"
    with pytest.raises(pg.ProgrammeError) as e2:
        pg.create_programme(_Db(), 1, **_diet(kind="maintenance", items=[{"slot": "snack", "foods": [{"food": "moon_cheese", "qty": 1}]}]))
    assert e2.value.code == "FOOD_UNKNOWN"


def test_a_nutrition_card_carries_the_real_kcal_of_its_foods(w):
    pg.create_programme(_Db(), 1, **_diet())
    card = pg.list_programmes(_Db(), 1)[0]
    assert card["items"][0]["kcal"] == fe.energy([{"food": FOOD, "qty": 1}]) > 0


def test_weight_loss_obeys_the_energy_guard(w):
    w.profile["stage"] = "teen"
    with pytest.raises(pg.ProgrammeError) as e:
        pg.create_programme(_Db(), 1, **_diet())
    assert e.value.code == "GOAL_NOT_ALLOWED"
    w.profile["stage"] = "senior"
    with pytest.raises(pg.ProgrammeError):
        pg.create_programme(_Db(), 1, **_diet())
    w.profile["stage"] = "adult"
    w.energy["ed_signal"] = True
    with pytest.raises(pg.ProgrammeError) as e2:
        pg.create_programme(_Db(), 1, **_diet())
    assert e2.value.code == "EATING_DISORDER_SIGNAL"
    w.energy["ed_signal"] = False
    assert pg.create_programme(_Db(), 1, **_diet())["kind"] == "weight_loss"


def test_a_woman_without_the_pregnancy_answer_gets_no_reduction_programme(w):
    w.profile["sex"] = "female"
    with pytest.raises(pg.ProgrammeError):
        pg.create_programme(_Db(), 1, **_diet())
    w.energy["pregnant"] = False
    assert pg.create_programme(_Db(), 1, **_diet())["status"] == "active"


def test_a_condition_care_programme_fails_closed_without_the_clinical_gate(w):
    with pytest.raises(pg.ProgrammeError) as e:
        pg.create_programme(_Db(), 1, **_diet(kind="condition_care"))
    assert e.value.code == "LABEL_REQUIRED"
    with pytest.raises(pg.ProgrammeError) as e2:
        pg.create_programme(_Db(), 1, **_diet(kind="condition_care", label="رژیم کم‌نمک"))
    assert e2.value.code == "SAFETY_GATE_REQUIRED"
    p = pg.create_programme(_Db(), 1, **_diet(kind="condition_care", label="رژیم کم‌نمک", safety_cleared=True))
    assert p["label"] == "رژیم کم‌نمک"


# ---- done + feedback in the one ledger ---------------------------------------------------------------------------------------------------------
def test_done_is_one_ledger_row_tagged_with_the_programme(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    out = pg.record_done(_Db(), 1, p["id"], "i1", energy_before=3)
    kind, meta = w.ledger[-1]
    assert kind == td.LEDGER_ACTIVITY and meta["programme_id"] == p["id"] and meta["item"] == "i1" and meta["minutes"] == 30
    assert meta["energy_kcal"] == bm.energy_kcal("walking", 30, 80.0) and out["report"]["energy_before"] == 3


def test_a_nutrition_item_done_is_a_meal_row_tagged_with_the_programme(w):
    p = pg.create_programme(_Db(), 1, **_diet())
    pg.record_done(_Db(), 1, p["id"], "i1")
    kind, meta = w.ledger[-1]
    assert kind == td.LEDGER_MEAL and meta["programme_id"] == p["id"] and meta["slot"] == "breakfast" and meta["kcal"] > 0


def test_done_refuses_unknown_items_and_inactive_programmes(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    with pytest.raises(pg.ProgrammeError) as e:
        pg.record_done(_Db(), 1, p["id"], "i9")
    assert e.value.code == "ITEM_NOT_FOUND"
    pg.set_status(_Db(), 1, p["id"], "paused")
    with pytest.raises(pg.ProgrammeError) as e2:
        pg.record_done(_Db(), 1, p["id"], "i1")
    assert e2.value.code == "PROGRAMME_NOT_ACTIVE"
    with pytest.raises(pg.ProgrammeError) as e3:
        pg.record_done(_Db(), 1, "nope", "i1")
    assert e3.value.code == "PROGRAMME_NOT_FOUND"


def test_feedback_is_kept_on_the_card_and_in_the_ledger_and_pain_gets_the_safety_line(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    out = pg.add_feedback(_Db(), 1, p["id"], "pain", "زانوم درد گرفت", item_key="i1", lang="fa")
    assert out["line"] == sedi_copy.t("programme.feedback.pain", "fa") and "پزشک" in out["line"]
    assert w.blob["items"][0]["feedback"][-1]["rating"] == "pain" and w.blob["items"][0]["feedback"][-1]["item"] == "i1"
    kind, meta = w.ledger[-1]
    assert kind == pg.LEDGER_FEEDBACK and meta["rating"] == "pain" and meta["programme_id"] == p["id"]
    for bad, code in (("meh", "RATING_INVALID"),):
        with pytest.raises(pg.ProgrammeError) as e:
            pg.add_feedback(_Db(), 1, p["id"], bad)
        assert e.value.code == code
    with pytest.raises(pg.ProgrammeError) as e2:
        pg.add_feedback(_Db(), 1, p["id"], "ok", item_key="i7")
    assert e2.value.code == "ITEM_NOT_FOUND"


def test_the_feedback_history_is_bounded(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    for _ in range(pg.MAX_FEEDBACK + 5):
        pg.add_feedback(_Db(), 1, p["id"], "ok")
    assert len(w.blob["items"][0]["feedback"]) == pg.MAX_FEEDBACK


# ---- the chart OF a programme -----------------------------------------------------------------------------------------------------------------
def test_the_progress_of_a_programme_counts_only_its_own_rows_against_what_was_planned(w):
    p = pg.create_programme(_Db(), 1, **_walk())  # Mon / Wed / Fri, made on Monday 2026-12-07
    w.today = date(2026, 12, 11)  # Friday: planned Mon, Wed, Fri = 3 sessions this week
    for day in ("2026-12-07", "2026-12-09"):
        w.ledger.append((td.LEDGER_ACTIVITY, {"day": day, "activity": "walking", "minutes": 30, "energy_kcal": 100, "programme_id": p["id"], "item": "i1"}))
    w.ledger.append((td.LEDGER_ACTIVITY, {"day": "2026-12-08", "activity": "yoga", "minutes": 60, "energy_kcal": 150}))  # a free report: not this programme
    data = pg.progress(_Db(), 1, p["id"], 30)
    assert data["summary"]["sessions_done"] == 2 and data["summary"]["sessions_planned"] == 3 and data["summary"]["percent"] == 67
    assert data["summary"]["week"] == {"planned": 3, "done": 2, "percent": 67} and data["summary"]["month"]["percent"] == 67
    assert sum(pt["burn_kcal"] for pt in data["points"]) == 200
    assert pg.progress(_Db(), 1, "nope") is None


def test_a_programme_is_not_planned_before_it_was_made(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    card = pg.list_programmes(_Db(), 1)[0]
    assert card["week"]["planned"] == 1 and card["week"]["percent"] == 0  # only today (Monday) counts, not the six days before
    assert p["created_day"] == TODAY.isoformat()


def test_summary_lines_name_each_active_programme(w):
    pg.create_programme(_Db(), 1, **_walk())
    assert pg.summary_lines(_Db(), 1, "fa") == [sedi_copy.t("programme.summary.week", "fa", title="پیاده‌روی صبح", percent=0)]
    pg.set_status(_Db(), 1, w.blob["items"][0]["id"], "archived")
    assert pg.summary_lines(_Db(), 1, "en") == []


# ---- R-146: the feedback decides the load of the daily moves -------------------------------------------------------------------------------------
def _mark(w, day, feedback):
    w.ledger.append((td.LEDGER_ACTIVITY, {"day": day, "activity": "walking", "minutes": 20, "feedback": feedback}))


def test_hard_feedback_shortens_and_softens_the_options(w):
    base = bo.options(80.0, 200, "adult", preferred=["jump_rope"])
    _mark(w, "2026-12-06", "hard")
    assert bo.feedback_scale(_Db(), 1, TODAY) == bo.SCALE_DOWN
    scaled = bo.options(80.0, 200, "adult", preferred=["jump_rope"], scale=bo.SCALE_DOWN)
    assert scaled[0]["activity"] in bo.GENTLE and all(o["minutes"] % 5 == 0 and o["minutes"] >= bo.MIN_MINUTES for o in scaled)
    first = next(o for o in base if o["activity"] == scaled[0]["activity"])
    assert scaled[0]["minutes"] <= first["minutes"]
    assert scaled[0]["kcal"] == bm.energy_kcal(scaled[0]["activity"], scaled[0]["minutes"], 80.0)  # the kcal stays the REAL energy of those minutes


def test_two_easy_moves_raise_the_load_a_little_and_old_or_mixed_feedback_changes_nothing(w):
    _mark(w, "2026-12-05", "easy")
    _mark(w, "2026-12-06", "easy")
    assert bo.feedback_scale(_Db(), 1, TODAY) == bo.SCALE_UP
    w.ledger.clear()
    _mark(w, "2026-11-25", "hard")  # older than a week
    assert bo.feedback_scale(_Db(), 1, TODAY) == 1.0
    _mark(w, "2026-12-05", "easy")
    _mark(w, "2026-12-06", "ok")
    assert bo.feedback_scale(_Db(), 1, TODAY) == 1.0


def test_programme_feedback_also_lowers_tomorrows_daily_moves(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    pg.add_feedback(_Db(), 1, p["id"], "hard")
    assert bo.feedback_scale(_Db(), 1, TODAY) == bo.SCALE_DOWN


def test_log_activity_keeps_the_feedback_and_refuses_an_unknown_one(w):
    report = td.log_activity(_Db(), 1, "walking", 20, feedback="hard")
    assert report["feedback"] == "hard" and w.ledger[-1][1]["feedback"] == "hard"
    with pytest.raises(ValueError):
        td.log_activity(_Db(), 1, "walking", 20, feedback="meh")
    assert "feedback" not in td.log_activity(_Db(), 1, "walking", 20)


def test_the_programmes_key_is_in_the_memory_vocabulary_and_kept_out_of_the_prompt():
    from backend.app.services.memory import memory_contract as mc

    assert "programmes" in mc.ALLOWED_KEYS["preferences"]
    assert ("preferences", "programmes") in mc.I6_CONTEXT_EXCLUDED_KEYS


def test_every_programme_text_exists_in_three_languages():
    for key in ("programme.feedback.easy", "programme.feedback.ok", "programme.feedback.hard", "programme.feedback.unsuitable",
                "programme.feedback.pain", "programme.summary.week", "programme.summary.new"):
        for lang in ("fa", "ar", "en"):
            assert sedi_copy.t(key, lang, title="x", percent=1)


def test_the_newest_report_wins_across_programme_and_free_feedback_on_the_same_day(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    pg.add_feedback(_Db(), 1, p["id"], "easy")
    pg.add_feedback(_Db(), 1, p["id"], "easy")
    _mark(w, TODAY.isoformat(), "pain")  # the free report came LAST, so it decides - not the programme rows that were read second
    assert bo.feedback_scale(_Db(), 1, TODAY) == bo.SCALE_DOWN


def test_a_refused_feedback_leaves_no_completion_behind(w):
    p = pg.create_programme(_Db(), 1, **_walk())
    with pytest.raises(pg.ProgrammeError) as e:
        pg.record_done(_Db(), 1, p["id"], "i1", feedback="meh")
    assert e.value.code == "RATING_INVALID"
    assert not [m for et, m in w.ledger if et == td.LEDGER_ACTIVITY]


def test_the_card_carries_readable_item_names_in_the_users_language(w):
    walk = pg.create_programme(_Db(), 1, **_walk())
    card = pg.view(_Db(), 1, walk, lang="en")
    assert card["items"][0]["name"] and card["items"][0]["name"] == bm.name("activity", "walking", "en")
    assert pg.view(_Db(), 1, walk, lang="fa")["items"][0]["name"] == bm.name("activity", "walking", "fa")
