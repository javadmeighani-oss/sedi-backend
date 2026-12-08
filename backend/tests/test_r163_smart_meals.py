"""R-163 (Javad 2026-12-08): smarter meals beside exercise. Matrix (R-065): parsers x languages, the offer after a saved exercise programme (breakfast only beside a
light daily one / a plan matched to professional training), calories matched to the training (snack before + food after, supplement energy counted), the protein
question asked once and remembered, ability / motivation -> a simpler plan, substitutes on every meal, allergens / avoided foods never offered, refusal ends it."""
from __future__ import annotations

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import food_energy as fe
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import programme_meals as pm
from backend.app.services.i8 import programmes as pg
from backend.tests.test_r149_programme_interview import EX_ASK, _Db, _fa, _say, w  # noqa: F401  (the same fake world)

LIGHT = ("ورزش سبک روزانه", "مبتدی هستم", "تناسب اندام", "هر روز", "۲۰ دقیقه", "۷ صبح", "کارمندم و پشت میز", "ندارم")  # the last answer ends with the proposal; «بله» saves it
PRO = ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی", "سه روز", "یک ساعت", "۶ عصر", "ندارم", "بله")


def _run(w, answers):
    reply = _say(w, EX_ASK)
    for a in answers:
        reply = _say(w, a)
    return reply


# ---------------------------------------------------------------- parsers
@pytest.mark.parametrize("text,value", [("آره، پودر وی مصرف می‌کنم", "yes"), ("نه مصرف نمی‌کنم", "no"), ("I take whey protein", "yes"), ("no, I don't", "no"),
                                        ("نعم أتناول بروتين", "yes"), ("لا", "no"), ("", None),
                                        ("نمی‌خورم", "no"), ("نمی خورم", "no"), ("نه، مکمل نمی‌خورم", "no"), ("مکمل ندارم", "no"), ("مکمل دارم", "yes"), ("وی می‌خورم", "yes")])
def test_protein_parser(text, value):
    assert pm.parse_protein(text) == value


@pytest.mark.parametrize("text,value", [("وقتم کم است و غذای آماده می‌خورم", "low"), ("وقتم زیاد است", "high"), ("وقتم متوسط است", "medium"), ("I have little time", "low"),
                                        ("plenty of time", "high"), ("وقتي قليل", "low")])
def test_ability_parser(text, value):
    assert pm.parse_ability(text) == value


@pytest.mark.parametrize("text,value", [("انگیزه‌ام کم است", "low"), ("مطمئن نیستم", "low"), ("خیلی زیاد", "high"), ("متوسط", "medium"), ("not sure", "low"), ("very motivated", "high"),
                                        ("دافعيتي قليلة", "low")])
def test_motivation_parser(text, value):
    assert pm.parse_motivation(text) == value


def test_shift_time_and_training_load():
    assert pm.shift_time("07:00", 40) == "07:40" and pm.shift_time("23:30", 60) == "00:30" and pm.shift_time("بد", 5) is None
    load = pm.training_load([{"days": [1, 3], "minutes": 30, "kcal": 200, "time": "18:00"}, {"days": [1], "minutes": 20, "kcal": 150}])
    assert load == {"kcal": 350, "days": [1], "minutes": 50, "time": "18:00"} or load["kcal"] == 350
    assert pm.training_load([]) == {"kcal": 0, "days": [], "minutes": 0, "time": None}


def test_pre_post_kcal_counts_the_supplement_out_of_the_after_food():
    pre, post, sup = pm.pre_post_kcal(400, "yes")
    pre2, post2, sup2 = pm.pre_post_kcal(400, "no")
    assert sup == pm.SUPPLEMENT_KCAL and sup2 == 0 and post + sup == post2 and pre == pre2
    assert pm.pre_post_kcal(50, "no") == (0, 0, 0)


# ---------------------------------------------------------------- light daily exercise -> breakfast only
def test_light_exercise_offers_only_a_breakfast_and_builds_it_with_substitutes(w):
    _run(w, LIGHT)
    saved = _say(w, "بله")
    assert saved.endswith(_fa("programme.ix.offer.breakfast")) and w.draft["await"] == "offer_ok" and w.draft["a"]["mode"] == "breakfast"
    assert _say(w, "بله") is not None  # the user wants it; the engine now asks what is still missing
    while w.draft.get("await") not in ("name", None):
        reply = _say(w, {"avoid": "ندارم"}.get(w.draft["await"], "ندارم"))
    proposal = reply
    assert _fa("programme.slot.breakfast") in proposal and _fa("programme.ix.note.breakfast") in proposal and _fa("programme.ix.line.alt", alts="")[:8] in proposal
    item = w.draft["proposal"]["items"][0]
    assert [i["slot"] for i in w.draft["proposal"]["items"]] == ["breakfast"] and item["alternatives"] and w.draft["proposal"]["name"] == _fa("programme.name.breakfast")
    kcal = fe.energy(item["foods"])
    assert 350 <= kcal <= 650  # a quarter of the 1800-2200 day, never a full plan
    assert not any(q in proposal for q in (_fa("programme.ix.ability"), _fa("programme.ix.motivation")))  # nothing heavy is asked for one breakfast
    _say(w, "بله")
    cards = [c for c in pg.list_programmes(_Db(), 1) if c["domain"] == "nutrition"]
    assert len(cards) == 1 and len(cards[0]["items"]) == 1 and cards[0]["items"][0].get("alternatives")


def test_refusing_the_offer_ends_it_and_keeps_the_exercise_programme(w):
    _run(w, LIGHT)
    _say(w, "بله")
    assert _say(w, "نه") == _fa("programme.ix.offer.declined") and not w.draft
    assert [c["domain"] for c in pg.list_programmes(_Db(), 1)] == ["exercise"]


# ---------------------------------------------------------------- professional training -> a plan matched to it
def test_professional_training_offers_a_matched_plan_with_pre_and_post_snacks(w):
    saved = _run(w, PRO)  # PRO ends with «بله» = the exercise programme is saved
    assert saved.endswith(_fa("programme.ix.offer.train")) and w.draft["a"]["mode"] == "training" and w.draft["a"]["train_kcal"] >= 100
    reply = _say(w, "بله")
    seen = []
    while w.draft.get("await") not in ("name", None):
        seen.append(w.draft["await"])
        answer = {"protein": "آره، پودر وی مصرف می‌کنم", "ability": "وقتم متوسط است", "motivation": "خیلی زیاد", "goal": "حفظ وزن", "meals": "سه وعده", "times": "صبحانه ۷، ناهار ۱۳، شام ۲۰"}.get(w.draft["await"], "ندارم")
        reply = _say(w, answer)
    assert "protein" in seen and "ability" in seen and "motivation" in seen
    assert ("lifestyle", "protein_supplement") in w.facts  # asked once and remembered (I6)
    items = w.draft["proposal"]["items"]
    pre_text, post_text = _fa("programme.ix.slot.pre"), _fa("programme.ix.slot.post")
    assert any(i.get("note") and pre_text in i["note"] for i in items) and any(i.get("note") and post_text in i["note"] for i in items)
    assert _fa("programme.ix.note.supplement") in reply and all(i.get("alternatives") for i in items)
    pre = next(i for i in items if i.get("note") and pre_text in i["note"])
    train_start = w.draft["a"]["train_time"]
    assert pre["time"] == pm.shift_time(train_start, -45) and pre["days"] == w.draft["a"]["train_days"]


@pytest.mark.parametrize("said,value", [("نه مصرف نمی‌کنم", "no"), ("پودر وی مصرف می‌کنم", "yes")])
def test_the_protein_answer_in_memory_is_never_asked_again(w, monkeypatch, said, value):
    monkeypatch.setattr(pi.eng, "memory_texts", lambda db, uid, keys: {("lifestyle", "protein_supplement"): said})
    d = {"domain": "nutrition", "a": {"mode": "training", "goal": "maintain"}, "tries": {}}
    pi._prefill(_Db(), 1, d, "fa")
    assert d["a"]["protein"] == value and pi._next_slot(d) != "protein"


# ---------------------------------------------------------------- simpler plan when the user cannot / will not run a full one
@pytest.mark.parametrize("ability,motivation,simple", [("low", "high", True), ("high", "low", True), ("medium", "medium", False), ("high", "high", False)])
def test_low_ability_or_motivation_makes_the_plan_simple(w, ability, motivation, simple):
    a = {"goal": "maintain", "meals": 5, "ability": ability, "motivation": motivation, "times": ["07:00", "13:00", "20:00"]}
    kind, items = pi.build_nutrition(_Db(), 1, a, "fa", w.energy)
    assert pm.is_simple(a) is simple
    assert (len(items) <= 3) if simple else (len(items) == 5)
    assert all(i["alternatives"] for i in items)


@pytest.mark.parametrize("allergen", ["egg", "milk", "nuts", "gluten", "sesame"])
def test_allergens_and_avoided_foods_never_appear_in_meals_or_substitutes(w, allergen):
    w.allergens = (True, {allergen})
    avoid_id = next(iter(fe.find("نان")), {}).get("food")
    a = {"goal": "maintain", "meals": 4, "avoid": [avoid_id] if avoid_id else [], "times": ["07:00", "13:00", "20:00"]}
    kind, items = pi.build_nutrition(_Db(), 1, a, "fa", w.energy)
    for it in items:
        for f in it["foods"] + it["alternatives"]:
            assert not (fe.FOODS[f["food"]]["allergens"] & {allergen}) and f["food"] != avoid_id


def test_the_substitute_view_shows_name_portion_and_energy(w):
    a = {"goal": "maintain", "meals": 3, "times": ["07:00", "13:00", "20:00"]}
    kind, items = pi.build_nutrition(_Db(), 1, a, "fa", w.energy)
    programme = pg.create_programme(_Db(), 1, domain="nutrition", kind=kind, title="x", items=items, source="chat")
    view = pg.view(_Db(), 1, programme, lang="fa")
    for it in view["items"]:
        assert it["alternatives"] and all({"name", "qty", "unit", "unit_label", "kcal"} <= set(alt) for alt in it["alternatives"])


# ---------------------------------------------------------------- Codex round 1 (P2 x4)
def test_the_protein_fact_is_allowed_by_the_real_memory_contract():
    from backend.app.services.memory.memory_contract import MemoryContract

    assert MemoryContract.validate_fact("lifestyle", "protein_supplement")[0] is True


def test_the_supplement_energy_stays_in_the_saved_meal_and_the_done_log(w):
    a = {"mode": "training", "goal": "maintain", "protein": "yes", "train_kcal": 500, "train_days": [1, 3], "train_minutes": 60, "train_time": "18:00",
         "meals": 3, "times": ["07:00", "13:00", "20:00"]}
    kind, items = pi.build_nutrition(_Db(), 1, a, "fa", w.energy)
    post = next(i for i in items if i.get("extra_kcal"))
    assert post["extra_kcal"] == pm.SUPPLEMENT_KCAL
    programme = pg.create_programme(_Db(), 1, domain="nutrition", kind=kind, title="x", items=items, source="chat")
    saved = next(i for i in programme["items"] if i.get("extra_kcal"))
    assert pg.meal_kcal(saved) == fe.energy(saved["foods"]) + pm.SUPPLEMENT_KCAL
    view = pg.view(_Db(), 1, programme, lang="fa")
    assert next(i for i in view["items"] if i.get("extra_kcal"))["kcal"] == pg.meal_kcal(saved)


@pytest.mark.parametrize("meals", [3, 4, 5, 6])
@pytest.mark.parametrize("ability,motivation", [("low", "high"), ("high", "low")])
def test_a_simple_training_plan_never_has_more_than_three_eating_occasions_a_day(w, meals, ability, motivation):
    a = {"mode": "training", "goal": "maintain", "protein": "no", "train_kcal": 500, "train_days": [1, 3], "train_minutes": 60, "train_time": "18:00", "meals": meals,
         "ability": ability, "motivation": motivation, "times": ["07:00", "13:00", "20:00"]}
    kind, items = pi.build_nutrition(_Db(), 1, a, "fa", w.energy)
    for day in range(1, 8):
        assert 1 <= sum(1 for i in items if day in i["days"]) <= 3
    assert any(i.get("note") and _fa("programme.ix.slot.post") in i["note"] for i in items)  # the recovery food stays
