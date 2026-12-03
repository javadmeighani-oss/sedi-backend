"""R-133 P2b (Javad 2026-12-04, am.4/am.7): the FOOD-ENERGY table, real «what should I eat» options, meal reports in chat and the intake side of the energy account.
A MATRIX over languages x guard cases; time is pinned."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app import sedi_copy
from backend.app.services.i5 import place_prompt
from backend.app.services.i8 import energy_account as ea
from backend.app.services.i8 import energy_budget as eb
from backend.app.services.i8 import energy_intake as ei
from backend.app.services.i8 import food_chat as fc
from backend.app.services.i8 import food_energy as fe
from backend.app.services.i8 import plan_composer as pc
from backend.app.services.i8 import progress as pg
from backend.app.services.i8 import today as td
from backend.app.services.i8 import today_chat as tc

TODAY = date(2026, 12, 4)


# --- the table ---------------------------------------------------------------------------------------------------------------------------------------
def test_the_table_is_sound():
    assert len(fe.FOODS) >= 140 and fe.TABLE_VERSION == "food_energy_v2"
    for f in fe.FOODS.values():
        assert f["unit"] in fe.UNITS and f["kind"] in fe.KINDS and f["allergens"] <= fe.ALLERGENS
        assert 10 <= f["kcal"] <= 1000 and 5 <= f["grams"] <= 700
        assert f["kcal"] / f["grams"] <= 9.0  # nothing denser than pure fat
        assert all(f["names"][lang] for lang in ("fa", "ar", "en"))
        assert sedi_copy.has(f"today.food.unit.{f['unit']}")  # every unit word is in the catalog
    assert len({f["id"] for f in fe.FOODS.values()}) == len(fe.FOODS)


def test_the_allergens_are_the_ones_the_plan_composer_understands():
    assert fe.ALLERGENS == set(pc.catalog()["allergen_aliases"])


def test_nuts_are_dense_and_flagged():
    for fid in ("walnut", "almond", "pistachio"):
        assert fe.FOODS[fid]["dense"] and "nuts" in fe.FOODS[fid]["allergens"]
    assert fe.FOODS["cucumber"]["light"] and fe.kcal_of("dates", 3) == 75


# --- finding the foods in a sentence (a MATRIX of wordings) ---------------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("ناهار قورمه سبزی با برنج خوردم", [("ghormeh_sabzi", 1.0), ("polo", 1.0)]),
    ("I had two eggs and a banana", [("boiled_egg", 2.0), ("banana", 1.0)]),
    ("دو تا سیب خوردم", [("apple", 2.0)]),
    ("یه لیوان شیر و سه تا خرما", [("milk", 1.0), ("dates", 3.0)]),
    ("أكلت تفاحة", [("apple", 1.0)]),
    ("ate 2 apples", [("apple", 2.0)]),
    ("امروز ۲ بشقاب برنج خوردم", [("polo", 2.0)]),
])
def test_the_foods_a_sentence_names(text, expected):
    assert [(i["food"], i["qty"]) for i in fe.find(text)] == expected


def test_nothing_in_a_sentence_without_food():
    assert fe.find("امروز هوا خوب است") == [] and fe.find("") == [] and fe.find(None) == []


def test_energy_adds_the_portions():
    assert fe.energy([{"food": "polo", "qty": 2.0}, {"food": "ghormeh_sabzi", "qty": 1.0}]) == 1170
    assert fe.energy([]) == 0


# --- the options ------------------------------------------------------------------------------------------------------------------------------------
def test_options_fill_about_the_figure_with_real_portions():
    for kcal in (100, 200, 300, 500, 800):
        out = fe.options(kcal)
        assert out, kcal
        for o in out:
            assert abs(fe.FOODS[o["food"]]["kcal"] * o["qty"] - kcal) / kcal <= fe.TOLERANCE + 1e-9 and o["qty"] in fe.QTYS + fe.EXTRA_QTYS


def test_an_allergen_is_never_offered():
    for blocked in ({"nuts"}, {"dairy", "gluten"}, {"fish", "egg", "soy", "sesame"}):
        for kcal in (150, 250, 500):
            assert not any(fe.FOODS[o["food"]]["allergens"] & blocked for o in fe.options(kcal, allergens=blocked))


def test_the_users_own_foods_come_first_and_kinds_are_spread():
    out = fe.options(250, prefer=["yogurt", "almond"], count=4)
    assert out[0]["food"] in ("yogurt", "almond")
    kinds = [fe.FOODS[o["food"]]["kind"] for o in fe.options(200, count=4)]
    assert all(kinds.count(k) <= 2 for k in kinds)


def test_a_reduction_is_never_served_sweets_and_never_three_of_a_thing():
    for kcal in (200, 300, 600):
        for o in fe.options(kcal, goal="lose"):
            f = fe.FOODS[o["food"]]
            assert not (f["kind"] == "snack" and not f["dense"]) and f["kind"] not in fe.TREATS  # am.8: no cake / jam / butter either
    assert all(o["qty"] <= 2.0 for o in fe.options(600, goal="lose")[:2])


@pytest.mark.parametrize("kcal", [None, 0, 5, 9999, "x"])
def test_no_honest_figure_means_no_options(kcal):
    assert fe.options(kcal) == []


# --- the account: the intake side ---------------------------------------------------------------------------------------------------------------
def _energy(**kw):
    base = dict(sex="male", weight_kg=80.0, height_cm=178.0, age=35, stage="adult", goal="maintain", pregnant=None, ed_signal=False, avg_activity_kcal=0.0, day="sit")
    base.update(kw)
    return eb.compute(**base)


def test_the_intake_status_against_the_range():
    en = _energy()
    low, high = en["low"], en["high"]
    for eaten, status in ((None, "below"), (low - 1, "below"), (low, "within"), (high, "within"), (high + 1, "over")):
        acc = ea.account({"energy": en, "today": {"eaten_kcal": eaten}}, {"burn_share": 0.4})
        assert acc["intake"]["status"] == status
    below = ea.account({"energy": en, "today": {"eaten_kcal": 500}}, {"burn_share": 0.4})["intake"]
    assert below["left_to_low"] == low - 500 and below["left_to_high"] == high - 500


@pytest.mark.parametrize("kw", [dict(ed_signal=True), dict(age=9), dict(sex=None)])
def test_a_withheld_or_unknown_range_has_no_status(kw):
    acc = ea.account({"energy": _energy(**kw), "today": {"eaten_kcal": 900}}, {"burn_share": 0.4})
    assert acc["intake"]["status"] is None and acc["intake"]["left_to_low"] is None


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_progress_sentence_names_the_numbers(lang):
    en = _energy()
    for eaten in (400, en["low"] + 10, en["high"] + 200):
        acc = ea.account({"energy": en, "today": {"eaten_kcal": eaten}}, {"burn_share": 0.4})
        text = fc.progress_line(acc, lang)
        assert text and str(eaten) in text
    assert fc.progress_line(ea.account({"energy": _energy(sex=None), "today": {}}, {}), lang) == ""


# --- the chat ---------------------------------------------------------------------------------------------------------------------------------------
class World:
    def __init__(self):
        self.meals = []
        self.allergies = None
        self.energy = _energy()
        self.last_reply = None
        self.written = []

    def state(self, db, uid, lang="fa", **kw):
        eaten = sum(m["kcal"] for m in self.meals) or None
        acc = ea.account({"energy": self.energy, "today": {"eaten_kcal": eaten}}, {"burn_share": 0.4})
        return {"day": TODAY.isoformat(), "coach": "", "energy": acc["energy"], "account": {"share": 0.4, "burn": acc["burn"], "intake": acc["intake"]}, "energy_line": ""}


@pytest.fixture()
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(td, "today_state", w.state)
    monkeypatch.setattr(td, "log_meal", lambda db, uid, items, kcal, **kw: (w.meals.append({"items": items, "kcal": kcal, "slot": kw.get("slot")}) or {"kcal": kcal}))
    monkeypatch.setattr(td, "_rows", lambda db, uid, et, a, b: [])
    monkeypatch.setattr(pc, "read_answers", lambda db, uid: (({"allergies": w.allergies} if w.allergies else {}), None))
    monkeypatch.setattr(eb, "note_eating_disorder_signal", lambda db, uid, text: False)
    monkeypatch.setattr(eb, "get_profile", lambda db, uid: {"goal": "maintain", "goal_set": True, "pregnant": None, "ed_signal": False, "day": "sit", "burn_share": 0.4})
    monkeypatch.setattr(place_prompt, "_recent_rows",
                        lambda db, uid, since=None: [SimpleNamespace(sedi_response=w.last_reply, created_at=datetime.utcnow())] if w.last_reply else [])
    from backend.app.services.i8 import plan_builder as pb

    monkeypatch.setattr(pb, "_write", lambda db, uid, key, value: (setattr(w, "allergies", value), w.written.append((key, value))))
    return w


def say(w, text, lang="fa"):
    out = tc.handle(object(), 7, text, lang)
    if out:
        w.last_reply = out
    return out


@pytest.mark.parametrize("lang, text", [("fa", "ناهار قورمه سبزی با برنج خوردم"), ("en", "I had ghormeh sabzi with rice for lunch"), ("ar", "أكلت أرز وطماطم على الغداء")])
def test_a_meal_report_is_recorded_and_the_day_is_shown(world, lang, text):
    out = say(world, text, lang)
    assert world.meals and world.meals[0]["slot"] == "lunch" and world.meals[0]["kcal"] > 0
    assert str(world.meals[0]["kcal"]) in out and "kcal" in out.lower() or "کیلوکالری" in out or "سعرة" in out
    assert str(sum(m["kcal"] for m in world.meals)) in out  # where the day stands


@pytest.mark.parametrize("text", [
    "ناهار چی بخورم؟", "قورمه سبزی چند کالری دارد؟", "فردا قورمه سبزی می‌خورم", "دیروز قورمه سبزی خوردم", "قورمه سبزی نخوردم", "پسرم قورمه سبزی خورد",
    "I did not eat rice", "will I eat rice tomorrow", "what is in an apple?", "یادم بنداز قورمه سبزی بخورم",
])
def test_these_are_not_meal_reports(world, text):
    assert not fc.is_meal_report(text)
    say(world, text)
    assert world.meals == []


def test_a_message_without_any_known_food_is_left_to_the_normal_conversation(world):
    assert fc.handle(object(), 7, "امروز یک چیز عجیب خوردم", "fa") is None and world.meals == []


@pytest.mark.parametrize("withheld", [dict(ed_signal=True), dict(age=9)])
def test_a_withheld_state_never_counts_food(world, withheld):
    world.energy = _energy(**withheld)
    assert say(world, "ناهار برنج خوردم") is None and world.meals == []
    world.allergies = "none"
    out = say(world, "چی بخورم؟")
    assert out == sedi_copy.t("today.energy.withheld." + ("ed" if withheld.get("ed_signal") else "child"), "fa")


def test_the_allergy_question_comes_first_then_the_answer_opens_the_options(world):
    out = say(world, "چی بخورم؟ ۲۰۰ کالری")
    assert out == sedi_copy.t("today.energy.ask.allergies", "fa")
    out2 = say(world, "به بادام و گردو")
    assert world.written and world.written[0][0] == "allergies" and "بادام" in world.written[0][1]
    assert sedi_copy.t("today.energy.recorded.allergies", "fa", value="به بادام و گردو")[:12] in out2
    out3 = say(world, "چی بخورم؟ ۲۰۰ کالری")
    assert "200" in out3 and "کیلوکالری" in out3
    assert not any("nuts" in fe.FOODS[o["food"]]["allergens"] for o in fe.options(200, allergens=pc.parse_allergens("بادام و گردو")))


@pytest.mark.parametrize("lang, ask, answer, none_word", [("fa", "چی بخورم؟ ۲۰۰ کالری", "نه ندارم", "ندارم"), ("en", "what should I eat? 200 kcal", "no allergies", "none"),
                                                         ("ar", "ماذا آكل؟ ٢٠٠ سعرة", "لا", "لا يوجد")])
def test_no_allergy_is_recorded_as_none_and_options_follow(world, lang, ask, answer, none_word):
    assert say(world, ask, lang) == sedi_copy.t("today.energy.ask.allergies", lang)
    say(world, answer, lang)
    assert world.written and world.written[0] == ("allergies", none_word)
    out = say(world, ask, lang)
    assert "200" in out


def test_without_a_figure_the_room_left_in_the_range_is_used(world):
    world.allergies = "none"
    low = world.energy["low"]
    world.meals.append({"items": [], "kcal": low - 300, "slot": None})
    out = say(world, "what should I eat?", "en")
    assert out.startswith("For about 300 kcal") or "300" in out


def test_over_the_range_is_said_without_blame_and_no_options(world):
    world.allergies = "none"
    world.meals.append({"items": [], "kcal": world.energy["high"] + 500, "slot": None})
    out = say(world, "چی بخورم؟")
    assert out == sedi_copy.t("today.food.over", "fa", eaten=world.energy["high"] + 500, high=world.energy["high"])


def test_no_range_and_no_figure_asks_for_a_figure(world):
    world.allergies = "none"
    world.energy = _energy(sex=None)
    assert say(world, "چی بخورم؟") == sedi_copy.t("today.food.no_figure", "fa")


def test_the_calorie_question_is_still_the_budget_not_the_food_list(world):
    assert not fc.is_eat_question("امروز چقدر کالری باید بخورم؟")
    assert fc.is_eat_question("امروز چی بخورم؟") and fc.is_eat_question("what can I eat tonight?") and fc.is_eat_question("ماذا آكل اليوم؟")


# --- the ledger and the chart ----------------------------------------------------------------------------------------------------------------------
def test_log_meal_validates(monkeypatch):
    import backend.app.services.gate4.interaction_event_service as ies

    written = []
    monkeypatch.setattr(ies, "create_interaction_event", lambda db, **kw: written.append(kw))
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: TODAY)
    db = type("DB", (), {"commit": lambda self: None})()
    items = [{"food": "polo", "qty": 1.0}]
    assert td.log_meal(db, 1, [], 100) is None and td.log_meal(db, 1, items, 0) is None and td.log_meal(db, 1, items, 99999) is None and written == []
    meta = td.log_meal(db, 1, items, 260, slot="lunch")
    assert meta["kcal"] == 260 and meta["slot"] == "lunch" and meta["day"] == TODAY.isoformat() and len(written) == 1
    assert td.log_meal(db, 1, items, 260, slot="brunch")["slot"] is None
    with pytest.raises(ValueError):
        td.log_meal(db, 1, items, 260, channel="nope")


def test_the_chart_series_carries_the_intake(monkeypatch):
    rows = {td.LEDGER_ACTIVITY: [], td.LEDGER_ENERGY: [], td.LEDGER_WEIGHT: [],
            td.LEDGER_MEAL: [{"day": (TODAY - timedelta(days=1)).isoformat(), "kcal": 700}, {"day": (TODAY - timedelta(days=1)).isoformat(), "kcal": 300}, {"day": TODAY.isoformat(), "kcal": 500}]}
    monkeypatch.setattr(td, "_rows", lambda db, uid, et, a, b: [dict(r, _day=date.fromisoformat(r["day"])) for r in rows[et] if a <= date.fromisoformat(r["day"]) <= b])
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: TODAY)
    out = pg.series(None, 1, 30)
    assert out["points"][-2]["intake_kcal"] == 1000 and out["points"][-1]["intake_kcal"] == 500
    assert out["summary"]["intake_kcal"] == 1500 and out["summary"]["logged_days"] == 2
    weekly = pg.series(None, 1, 365)
    assert sum(p["intake_kcal"] for p in weekly["points"]) == 1500  # nothing lost by bucketing


# --- Codex round 1 (PR 251) ------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, food, qty", [
    ("I had 2 slices of bread", "whole_bread", 2.0),
    ("I ate 2 slices of pizza", "pizza_slice", 2.0),
    ("ate two glasses of milk", "milk", 2.0),
    ("۲ قاشق برنج خوردم", "polo", 0.15),  # two spoons of rice = 30 g of a 200 g plate, never two plates
    ("۳ لیوان دوغ خوردم", "doogh", 3.0),
    ("I had 1 spoonful of honey", "honey", 1.0),  # the honey portion IS a spoon
    ("یک مشت گردو خوردم", "walnut", 1.0),
    ("2 cups of yogurt", "yogurt", 2.0),  # 2 x 200 g = 2 portions of 200 g
])
def test_units_are_converted_and_english_of_is_understood(text, food, qty):
    found = fe.find(text)
    assert found and found[0]["food"] == food and found[0]["qty"] == pytest.approx(qty, abs=0.01)


def test_a_spoon_of_rice_is_a_few_kcal_not_a_meal():
    assert fe.energy(fe.find("۲ قاشق برنج خوردم")) < 60


def test_the_meal_acknowledgement_carries_the_range_progress(world):
    out = say(world, "ناهار قورمه سبزی با برنج خوردم")
    low, high = world.energy["low"], world.energy["high"]
    assert str(low) in out and str(high) in out  # the day's range sentence, not only the meal itself


@pytest.mark.parametrize("text", ["I am afraid of gaining weight, what should I eat for 200 calories?", "من از چاق شدن می‌ترسم، چی بخورم؟"])
def test_the_current_messages_eating_disorder_signal_withholds_food_even_when_not_stored(world, text):
    world.allergies = "none"  # the signal could not be stored (the energy state is NOT withheld here)
    assert world.energy["state"] == "ok"
    out = say(world, text, "en" if text[0] == "I" else "fa")
    assert out == sedi_copy.t("today.energy.withheld.ed", "en" if text[0] == "I" else "fa") and "200" not in out
    assert say(world, "I starve myself, I ate rice today", "en") is None and world.meals == []


# --- am.8 (Javad): suggestions are not only meals - cakes, jam, butter, honey, tahini, grape molasses, dates, lettuce salad, fruit, ice cream -------------
@pytest.mark.parametrize("text, expected", [
    ("نان و کره و مربا خوردم", ["bread_butter_jam"]),
    ("یه قاشق ارده شیره خوردم", ["tahini_molasses"]),
    ("سالاد کاهو و شیره انگور و ۵ تا خرما خوردم", ["salad_lettuce", "grape_molasses", "dates"]),
    ("I had ice cream and a slice of cake", ["ice_cream", "cake_slice"]),
    ("ate 2 spoons of butter and jam", ["butter", "jam"]),
    ("أكلت كعكة وشربت عصير", ["cake_slice", "juice"]),
    ("خوردم یک تکه کیک خامه‌ای و یک گیلاس", ["cream_cake", "cherry"]),
])
def test_the_new_foods_are_found_in_every_wording(text, expected):
    assert [i["food"] for i in fe.find(text)] == expected


def test_the_new_kinds_exist_and_the_sweets_and_spreads_are_tagged():
    kinds = {f["kind"] for f in fe.FOODS.values()}
    assert {"sweet", "spread"} <= kinds
    for fid in ("cake_slice", "ice_cream", "biscuit", "baklava", "halva"):
        assert fe.FOODS[fid]["kind"] == "sweet"
    for fid in ("honey", "tahini", "butter", "jam", "grape_molasses", "date_syrup"):
        assert fe.FOODS[fid]["kind"] == "spread"


@pytest.mark.parametrize("goal", ["maintain", "gain"])
@pytest.mark.parametrize("kcal", [200, 250, 300, 400, 500])
def test_a_treat_has_a_slot_when_not_reducing(goal, kcal):
    out = fe.options(kcal, goal=goal)
    assert any(fe.FOODS[o["food"]]["kind"] in fe.TREATS for o in out), (goal, kcal, out)
    assert len(out) >= 3


def test_a_treat_never_pushes_out_the_users_own_foods():
    out = fe.options(250, prefer=["salmon", "smoothie_banana_milk", "yogurt", "almond"], count=4)
    assert {"salmon", "smoothie_banana_milk"} <= {o["food"] for o in out} or len([o for o in out if o["food"] in ("salmon", "smoothie_banana_milk", "yogurt", "almond")]) >= 3


@pytest.mark.parametrize("blocked", [{"dairy"}, {"gluten"}, {"sesame"}, {"nuts"}, {"egg"}, {"dairy", "gluten", "egg", "nuts", "sesame"}])
def test_an_allergen_is_never_offered_even_as_a_treat(blocked):
    for kcal in (100, 200, 300, 500):
        for goal in ("maintain", "gain"):
            assert not any(fe.FOODS[o["food"]]["allergens"] & blocked for o in fe.options(kcal, allergens=blocked, goal=goal))


def test_small_portions_may_be_several_but_never_ten_cucumbers():
    big = [o for o in fe.options(200, goal="gain", count=20) if o["qty"] > 3]
    assert all(not fe.FOODS[o["food"]]["light"] for o in big)
    assert fe.kcal_of("dates", 8) == 200 and fe._fits(fe.FOODS["dates"], 200.0) == 8.0 and fe._fits(fe.FOODS["cucumber"], 100.0) is None


def test_every_new_food_has_names_in_three_languages_and_a_sound_portion():
    for f in fe.FOODS.values():
        assert f["names"]["fa"] and f["names"]["ar"] and f["names"]["en"]
        assert f["kcal"] / f["grams"] <= 9.0


# --- Codex round 2 (PR 251) ------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, food", [
    ("ماهی خوردم", "white_fish"), ("سالاد شیرازی خوردم", "salad_shirazi"), ("ظهر ماهی سالمون خوردم", "salmon"), ("سالاد کاهو و ماهی خوردم", "salad_lettuce"),
])
def test_a_food_name_that_contains_a_period_word_is_still_a_meal_report(world, text, food):
    assert fc.is_meal_report(text)
    say(world, text)
    assert world.meals and food in [i["food"] for i in world.meals[0]["items"]]


@pytest.mark.parametrize("text", ["دیروز ماهی خوردم", "ماه پیش ماهی خوردم", "سال گذشته سالاد شیرازی خوردم", "ماهی سالمون و سال پیش برنج خوردم"])
def test_a_real_period_word_next_to_a_food_still_excludes_the_report(world, text):
    assert not fc.is_meal_report(text)


def test_strip_foods_drops_only_the_food_words():
    assert fe.strip_foods("ماهی خوردم") == "خوردم" and fe.strip_foods("ناهار قورمه سبزی با برنج خوردم") == "ناهار با خوردم"
    assert fe.strip_foods("") == "" and fe.strip_foods(None) == ""


def test_a_message_with_movement_and_food_records_both(world, monkeypatch):
    logged = []
    monkeypatch.setattr(td, "log_activity", lambda db, uid, act, minutes, **kw: (logged.append((act, minutes)) or {"energy_kcal": 120}))
    out = say(world, "I walked for 30 minutes and I had a banana", "en")
    assert logged == [("walking", 30)] and world.meals and world.meals[0]["items"][0]["food"] == "banana"
    assert "30" in out and "banana" in out.lower()


def test_a_food_only_message_does_not_log_movement(world, monkeypatch):
    logged = []
    monkeypatch.setattr(td, "log_activity", lambda *a, **k: logged.append(1))
    say(world, "I had a banana", "en")
    assert logged == [] and world.meals


# --- am.9 (Javad): breakfast / afternoon snack / drinks, meal-slot aware suggestions ------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("صبحانه پنیر و تخم مرغ و شیر خوردم", ["breakfast_cheese_egg_milk"]),
    ("پنیر و تخم مرغ و شیر خوردم", ["breakfast_cheese_egg_milk"]),
    ("عصرانه پنیر و خیار و گوجه و گردو خوردم", ["cheese_cucumber_tomato_walnut"]),
    ("یک لیوان چای و قهوه نوشیدم", ["tea_plain", "coffee_black"]),
    ("چای شیرین نوشیدم", ["tea_sweet"]),
    ("عرق نعنا و چای سبز نوشیدم", ["araq_nana", "green_tea"]),
    ("دمنوش بهارنارنج نوشیدم", ["herbal_tea"]),
    ("I had green tea and coffee", ["green_tea", "coffee_black"]),
    ("شربت بیدمشک نوشیدم", ["sharbat_bidmeshk"]),
    ("شربت خاکشیر و عرق کاسنی نوشیدم", ["khakshir", "araq_kasni"]),
    ("شربت آلبالو نوشیدم", ["sharbat_albaloo"]),
])
def test_the_new_breakfast_snack_and_drink_foods_are_found(text, expected):
    got = [i["food"] for i in fe.find(text)]
    assert got == expected


def test_the_distillates_are_the_herbal_waters_and_never_alcohol():
    ids = [f for f in fe.FOODS if f.startswith("araq_")] + ["golab"]
    assert len(ids) >= 9
    for fid in ids:
        f = fe.FOODS[fid]
        assert f["kind"] == "drink" and f["light"] and f["kcal"] <= 15 and not f["allergens"]


@pytest.mark.parametrize("slot, kcal, must", [
    ("breakfast", 500, "breakfast_cheese_egg_milk"), ("breakfast", 300, "egg_cheese_plate"), ("snack", 330, "cheese_cucumber_tomato_walnut"), ("snack", 150, "cheese_cucumber_tomato_walnut"),
])
def test_a_time_of_the_day_names_its_own_combinations_first(slot, kcal, must):
    out = fe.options(kcal, slot=slot)
    assert out[0]["food"] == must and all(fe.in_slot(fe.FOODS[o["food"]], slot) for o in out)


def test_lunch_and_dinner_are_never_cakes_or_breakfast_dishes():
    for slot in ("lunch", "dinner"):
        for o in fe.options(500, slot=slot):
            f = fe.FOODS[o["food"]]
            assert f["kind"] in ("meal", "protein", "staple", "side") and f["id"] not in ("breakfast_cheese_egg_milk", "cornflakes")


@pytest.mark.parametrize("blocked", [{"dairy"}, {"egg"}, {"dairy", "egg", "nuts"}])
def test_a_slot_never_offers_an_allergen(blocked):
    for slot in fe.SLOTS:
        assert not any(fe.FOODS[o["food"]]["allergens"] & blocked for o in fe.options(400, allergens=blocked, slot=slot))
    assert not any(fe.FOODS[o["food"]]["allergens"] & blocked for o in fe.drink_options(allergens=blocked))


def test_drink_options_rotate_and_mix_light_with_one_rich_drink():
    a, b = fe.drink_options(day_index=0), fe.drink_options(day_index=1)
    assert len(a) == 4 and a != b
    assert sum(1 for o in a if fe.FOODS[o["food"]]["light"]) == 3 and fe.FOODS[a[-1]["food"]]["kind"] == "drink"
    assert fe.drink_options(prefer=["green_tea"])[0]["food"] == "green_tea"


@pytest.mark.parametrize("lang, ask", [
    ("fa", "صبحانه چی بخورم؟"), ("fa", "برای عصرانه چه پیشنهادی داری؟"), ("en", "what should I have for breakfast?"), ("ar", "اقترح لي فطور"),
])
def test_the_slot_questions_are_eat_questions_with_a_slot(lang, ask):
    assert fc.is_eat_question(ask) and fc._slot(ask) in ("breakfast", "snack")


@pytest.mark.parametrize("ask", ["چه نوشیدنی بنوشم؟", "what should I drink?", "ماذا أشرب؟", "یک نوشیدنی پیشنهاد بده"])
def test_the_drink_questions_are_recognised(ask):
    assert fc.is_eat_question(ask) and fc._DRINK_Q.search(ask) and not fc._slot(ask)


def _known_world(world):
    world.allergies = "none"
    world.energy = _energy()
    return world


@pytest.mark.parametrize("lang, ask", [("fa", "صبحانه چی بخورم؟"), ("en", "what should I have for breakfast?")])
def test_breakfast_question_sizes_the_answer_to_a_part_of_the_day(world, lang, ask):
    _known_world(world)
    out = say(world, ask, lang)
    assert out and (sedi_copy.t("today.food.slot.breakfast", lang) in out)
    assert fe.name("breakfast_cheese_egg_milk", lang) in out or fe.name("egg_cheese_plate", lang) in out


@pytest.mark.parametrize("lang, ask", [("fa", "چه نوشیدنی بنوشم؟"), ("en", "what should I drink?"), ("ar", "ماذا أشرب؟")])
def test_the_drink_question_names_drinks_without_a_calorie_sum(world, lang, ask):
    _known_world(world)
    out = say(world, ask, lang)
    assert out and any(fe.name(f, lang) in out for f in fe.FOODS if fe.FOODS[f]["kind"] == "drink")
    assert sedi_copy.t("today.food.drinks", lang, items="X").split("X")[0] in out


# --- Codex round 3 (PR 251) ------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, food, qty", [
    ("I ate 1/2 banana", "banana", 0.5), ("ate 1 / 2 apple", "apple", 0.5), ("۱/۲ بشقاب برنج خوردم", "polo", 0.5), ("3/2 apples", "apple", 1.5), ("12 apples", "apple", 10.0), ("ate 2 apples", "apple", 2.0),
])
def test_fractions_are_read_whole(text, food, qty):
    got = [(i["food"], i["qty"]) for i in fe.find(text)]
    assert got == [(food, qty)]


def test_a_zero_denominator_is_not_a_crash():
    assert fe.find("ate 1/0 apple")[0]["food"] == "apple"


@pytest.mark.parametrize("lang, ask", [("en", "what should I eat for 200 calories?"), ("fa", "۲۰۰ کالری چی بخورم؟")])
def test_a_named_figure_keeps_the_users_reduction_goal(world, lang, ask):
    _known_world(world)
    world.energy = _energy(goal="lose")
    out = say(world, ask, lang)
    assert out
    for o in fe.options(200, goal="lose"):
        assert fe.FOODS[o["food"]]["kind"] not in fe.TREATS
    assert not any(fe.name(f, lang) in out for f, d in fe.FOODS.items() if d["kind"] in fe.TREATS)
