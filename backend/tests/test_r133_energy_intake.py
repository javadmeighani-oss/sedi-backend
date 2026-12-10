"""R-133 am.2 + am.3 (Javad 2026-12-04): the facts the energy budget needs come OUT OF THE CHAT - Sedi asks ONE question at a time, a short reply is the answer,
it is recorded DIRECTLY and acknowledged, the user corrects in chat, and the profile page is not touched. A conversation MATRIX (3 languages x every item)."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from backend.app import sedi_copy
from backend.app.services.i5 import place_prompt
from backend.app.services.i8 import energy_budget as eb
from backend.app.services.i8 import energy_intake as ei
from backend.app.services.i8 import today as td
from backend.app.services.i8 import today_chat as tc
from backend.app.services.knowledge import service as kservice

YEAR = datetime.utcnow().year


class World:
    """A fake user: the profile columns, the energy_profile fact and the previous Sedi turn."""

    def __init__(self):
        self.profile = {"sex": None, "birth_year": None, "height_cm": None, "weight_kg": None}
        self.stored = {"goal": "maintain", "goal_set": False, "pregnant": None, "ed_signal": False, "day": None}
        self.last_reply = None
        self.writes = []

    def prof(self):
        age = YEAR - self.profile["birth_year"] if self.profile["birth_year"] else None
        return {"age": age, "stage": ("adult" if age and 18 <= age <= 39 else "middle" if age and 40 <= age <= 64 else None), "sex": self.profile["sex"],
                "weight_kg": self.profile["weight_kg"], "height_cm": self.profile["height_cm"]}

    def energy(self):
        p = self.prof()
        return eb.compute(sex=p["sex"], weight_kg=p["weight_kg"], height_cm=p["height_cm"], age=p["age"], stage=p["stage"], goal=self.stored["goal"],
                          pregnant=self.stored["pregnant"], ed_signal=self.stored["ed_signal"], day=self.stored["day"])


@pytest.fixture()
def world(monkeypatch):
    w = World()

    def apply_answer(db, uid, field, value, **kw):
        w.profile[field] = value
        w.writes.append((field, value))
        return {"applied": "profile"}

    def save_profile(db, uid, patch):
        if "goal" in patch:
            w.stored["goal"], w.stored["goal_set"] = patch["goal"], True
        for k in ("day", "pregnant"):
            if k in patch:
                w.stored[k] = patch[k]
        w.writes.append(("fact", dict(patch)))
        return dict(w.stored)

    def state(db, uid, lang="fa", **kw):
        en = w.energy()
        return {"coach": "", "energy": en, "energy_line": eb.line(en, lang)}

    monkeypatch.setattr(kservice, "apply_answer", apply_answer)
    monkeypatch.setattr(eb, "save_profile", save_profile)
    monkeypatch.setattr(eb, "get_profile", lambda db, uid: dict(w.stored))
    monkeypatch.setattr(eb, "note_eating_disorder_signal", lambda db, uid, text: False)
    monkeypatch.setattr(td, "today_state", state)
    monkeypatch.setattr(place_prompt, "_recent_rows",
                        lambda db, uid, since=None: [SimpleNamespace(sedi_response=w.last_reply, created_at=datetime.utcnow())] if w.last_reply else [])
    return w


def say(w, text, lang):
    out = tc.handle(object(), 7, text, lang)
    if out:
        w.last_reply = out
    return out


ANSWERS = {
    "fa": {"sex": "مرد", "age": "۳۵", "height": "۱۷۵", "weight": "۷۰", "day": "نشسته و پشت میز", "goal": "حفظ وزن", "ask": "امروز چقدر کالری باید بخورم؟"},
    "en": {"sex": "male", "age": "35", "height": "175", "weight": "70", "day": "sitting at a desk", "goal": "keep my weight", "ask": "how many calories should I eat today?"},
    "ar": {"sex": "رجل", "age": "٣٥", "height": "١٧٥", "weight": "٧٠", "day": "جالسا خلف مكتب", "goal": "الحفاظ على الوزن", "ask": "كم سعرة حرارية يجب أن آكل اليوم؟"},
}


# --- the whole conversation, in every language ------------------------------------------------------------------------------------------------------
BODY_TOGETHER = {
    "fa": "مرد، ۳۵ ساله، ۱۷۵ سانتی‌متر، ۷۰ کیلو",
    "en": "male, 35 years, 175 cm, 70 kg",
    "ar": "رجل، ٣٥ سنة، ١٧٥ سم، ٧٠ كغ",
}


@pytest.mark.parametrize("lang", ["fa", "en", "ar"])
def test_sedi_asks_the_body_facts_together_records_each_answer_and_ends_with_the_number(world, lang):
    a = ANSWERS[lang]
    out = say(world, a["ask"], lang)
    assert out == ei.body_question(list(ei.BODY_ITEMS), lang)  # R-170: sex+age+height+weight in ONE question
    assert ei.asked_item(out) == "body"
    out = say(world, BODY_TOGETHER[lang], lang)
    assert sedi_copy.t("today.energy.ask.day", lang) in out  # the next question is a NEW topic (daily activity)
    assert out.count("؟") + out.count("?") <= 3
    out = say(world, a["day"], lang)
    assert sedi_copy.t("today.energy.ask.goal", lang) in out
    out = say(world, a["goal"], lang)
    en = world.energy()
    assert en["state"] == "ok" and str(en["low"]) in out and str(en["high"]) in out
    assert world.profile == {"sex": "male", "birth_year": YEAR - 35, "height_cm": 175, "weight_kg": 70.0}
    assert world.stored["day"] == "sit" and world.stored["goal"] == "maintain" and world.stored["goal_set"] is True
    # nothing is asked again
    again = say(world, a["ask"], lang)
    assert again and asked(again) is None and str(en["low"]) in again


@pytest.mark.parametrize("lang", ["fa", "en", "ar"])
def test_a_partial_answer_is_recorded_and_only_the_missing_part_is_asked_next(world, lang):
    a = ANSWERS[lang]
    say(world, a["ask"], lang)
    out = say(world, a["sex"], lang)
    assert world.profile.get("sex") == "male"
    assert out.endswith(ei.body_question(["age", "height", "weight"], lang)) or ei.body_question(["age", "height", "weight"], lang) in out
    out = say(world, {"fa": "۳۵ ساله", "en": "35 years", "ar": "٣٥ سنة"}[lang], lang)
    assert world.profile.get("birth_year") == YEAR - 35
    assert ei.body_question(["height", "weight"], lang) in out


def asked(reply):
    return ei.asked_item(reply)


@pytest.mark.parametrize("lang", ["fa", "en", "ar"])
def test_every_question_is_recognised_in_every_language_and_none_collide(lang):
    seen = {}
    for item in ei.ASK_ORDER:
        text = sedi_copy.t(f"today.energy.ask.{item}", lang)
        assert ei.asked_item(text) == item, (item, lang)
        seen[item] = text
    assert len(seen) == len(ei.ASK_ORDER)


def test_a_record_is_acknowledged_in_one_sentence(world):
    say(world, "امروز چقدر کالری باید بخورم؟", "fa")
    out = say(world, "مرد", "fa")
    assert out.startswith(sedi_copy.t("today.energy.recorded.sex", "fa", value="مرد"))


# --- understanding ---------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, want", [("مرد", "male"), ("زن هستم", "female"), ("خانم", "female"), ("I am a man", "male"), ("female", "female"), ("امرأة", "female"),
                                        ("رجل", "male"), ("نمی‌دانم", None)])
def test_sex(text, want):
    assert ei.parse_sex(text) == want


@pytest.mark.parametrize("text, want", [("۳۵", 35), ("35 years", 35), ("۳۵ ساله", 35), ("1370", YEAR - 1991), ("1990", YEAR - 1990), ("٣٥", 35), ("3", None), ("200", None), ("خیلی", None)])
def test_age(text, want):
    assert ei.parse_age(text) == want


@pytest.mark.parametrize("text, want", [("۱۷۵", 175.0), ("175 cm", 175.0), ("1.75", 175.0), ("۱٫۷۵ متر", 175.0), ("1.75 m", 175.0), ("60", None), ("999", None)])
def test_height(text, want):
    assert ei.parse_height(text) == want


@pytest.mark.parametrize("text, want", [("۷۰", 70.0), ("70.5 kg", 70.5), ("٧٠", 70.0), ("۷۰٫۵", 70.5), ("5", None), ("900", None)])
def test_weight(text, want):
    assert ei.parse_weight(text) == want


@pytest.mark.parametrize("text, want", [("بیشتر نشسته و پشت میز", "sit"), ("سرپا و در حرکت", "stand"), ("کار بدنی سنگین", "hard"), ("office desk job", "sit"),
                                        ("on my feet all day", "stand"), ("heavy manual labour", "hard"), ("جالس", "sit"), ("نمی‌دانم", None)])
def test_day(text, want):
    assert ei.parse_day(text) == want


@pytest.mark.parametrize("text, want", [("کاهش وزن", "lose"), ("می‌خوام لاغر بشم", "lose"), ("lose weight", "lose"), ("حفظ وزن", "maintain"), ("keep it", "maintain"),
                                        ("افزایش وزن", "gain"), ("I want to gain muscle", "gain"), ("إنقاص الوزن", "lose"), ("الحفاظ", "maintain"), ("چه می‌دانم", None)])
def test_goal(text, want):
    assert ei.parse_goal(text) == want


@pytest.mark.parametrize("text, want", [("بله", True), ("آره باردارم", True), ("نه", False), ("نیستم", False), ("yes", True), ("not pregnant", False), ("لا", False), ("نعم", True), ("شاید", None)])
def test_yes_no(text, want):
    assert ei.parse_yes_no(text) is want


# --- correction, odd numbers, statements, being left alone ------------------------------------------------------------------------------------------
def test_an_impossible_number_is_asked_again_and_not_recorded(world):
    world.last_reply = sedi_copy.t("today.energy.ask.weight", "fa")
    out = tc.handle(object(), 7, "۹۰۰", "fa")
    assert out.startswith(sedi_copy.t("today.energy.recheck", "fa")) and sedi_copy.t("today.energy.ask.weight", "fa") in out
    assert world.profile["weight_kg"] is None


@pytest.mark.parametrize("lang, text, field, value", [
    ("fa", "وزنم ۷۰ کیلو است", "weight_kg", 70.0), ("fa", "قدم ۱۷۵ است", "height_cm", 175), ("fa", "۳۵ ساله هستم", "birth_year", YEAR - 35),
    ("en", "I weigh 70 kg", "weight_kg", 70.0), ("en", "my height is 175 cm", "height_cm", 175), ("en", "I am 35 years old", "birth_year", YEAR - 35),
])
def test_a_short_statement_is_recorded_and_acknowledged_only(world, lang, text, field, value):
    out = tc.handle(object(), 7, text, lang)
    assert world.profile[field] == value and out and asked(out) is None and "؟" not in out and "?" not in out


def test_a_correction_in_chat_replaces_the_value(world):
    tc.handle(object(), 7, "وزنم ۷۰ کیلو است", "fa")
    tc.handle(object(), 7, "نه وزنم ۷۲ کیلو است", "fa")
    assert world.profile["weight_kg"] == 72.0


def test_a_long_message_is_never_swallowed(world):
    text = "وزنم ۷۰ کیلو است ولی مشکل اصلی من این است که زانوم چند روزه خیلی درد می‌کند و نمی‌دانم چه کنم"
    # R-170 am.1: the weight mentioned inside a long message is learned silently, the message itself still goes to the normal conversation
    assert tc.handle(object(), 7, text, "fa") is None and world.profile["weight_kg"] == 70.0


@pytest.mark.parametrize("text", ["سلام", "من ۷۰ نفر را دعوت کردم", "I have 70 apples", "قیمت ۱۷۵ هزار تومان است", "خوبم"])
def test_ordinary_short_messages_record_nothing(world, text):
    assert tc.handle(object(), 7, text, "fa") is None and world.writes == []


def test_a_number_without_an_open_question_is_not_a_weight(world):
    assert tc.handle(object(), 7, "۷۰", "fa") is None and world.writes == []


def test_a_question_mark_reply_is_not_an_answer(world):
    world.last_reply = sedi_copy.t("today.energy.ask.weight", "fa")
    assert tc.handle(object(), 7, "۷۰ یعنی چی؟", "fa") is None and world.writes == []


# --- the guard questions ---------------------------------------------------------------------------------------------------------------------------
def test_a_woman_who_wants_to_lose_weight_is_asked_the_pregnancy_question_once(world):
    world.profile.update(sex="female", birth_year=YEAR - 30, height_cm=165, weight_kg=60.0)
    world.stored.update(day="sit", goal="maintain", goal_set=False)
    world.last_reply = sedi_copy.t("today.energy.ask.goal", "fa")
    out = tc.handle(object(), 7, "کاهش وزن", "fa")
    assert world.stored["goal"] == "lose" and sedi_copy.t("today.energy.ask.pregnant", "fa") in out
    world.last_reply = out
    out = tc.handle(object(), 7, "نه", "fa")
    assert world.stored["pregnant"] is False and sedi_copy.t("today.energy.ask.pregnant", "fa") not in out
    assert "کاهش آرام وزن" in out


def test_next_item_order_and_skip():
    base = {"state": "needs", "needs": ["age", "sex", "height", "weight"], "guard": []}
    stored = {"day": None, "goal_set": False, "goal": "maintain", "pregnant": None}
    assert ei.next_item(base, stored) == "sex"
    assert ei.next_item(base, stored, skip="sex") == "age"
    ok = {"state": "ok", "needs": [], "guard": []}
    assert ei.next_item(ok, stored) == "day"
    assert ei.next_item(ok, {**stored, "day": "sit"}) == "goal"
    assert ei.next_item(ok, {**stored, "day": "sit", "goal_set": True}) is None
    assert ei.next_item(ok, {**stored, "day": "sit"}, skip="goal") is None
    lose = {"state": "ok", "needs": [], "guard": ["pregnancy_unknown"]}
    assert ei.next_item(lose, {"day": "sit", "goal_set": True, "goal": "lose", "pregnant": None}) == "pregnant"
    assert ei.next_item({"state": "needs", "needs": ["check"], "guard": []}, stored) is None


def test_an_unanswered_question_is_not_repeated_back_to_back(world):
    world.profile.update(sex="male", birth_year=YEAR - 35, height_cm=175, weight_kg=70.0)
    world.last_reply = sedi_copy.t("today.energy.ask.day", "fa")
    out = tc.handle(object(), 7, "چقدر کالری باید بخورم؟", "fa")  # she asked about the day last time; the user asked again instead of answering
    assert sedi_copy.t("today.energy.ask.day", "fa") not in out and sedi_copy.t("today.energy.ask.goal", "fa") in out


# --- safety and fail-open --------------------------------------------------------------------------------------------------------------------------
def test_eating_disorder_signs_in_the_question_withhold_the_number(world):
    out = tc.handle(object(), 7, "I am afraid of eating; how many calories should I eat?", "en")
    assert out == sedi_copy.t("today.energy.withheld.ed", "en")


def test_without_memory_read_the_calorie_question_still_works(world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no consent")

    monkeypatch.setattr(place_prompt, "_recent_rows", boom)
    assert tc.handle(object(), 7, "امروز چقدر کالری باید بخورم؟", "fa") == ei.body_question(list(ei.BODY_ITEMS), "fa")


def test_a_failing_write_falls_back_to_the_normal_conversation(world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(kservice, "apply_answer", boom)
    world.last_reply = sedi_copy.t("today.energy.ask.weight", "fa")
    db = SimpleNamespace(rollback=lambda: None)
    assert tc.handle(db, 7, "۷۰", "fa") is None


@pytest.mark.parametrize("text", ["این غذا چند کالری دارد", "how many calories does an apple have", "یادم بنداز کالری بشمرم"])
def test_food_energy_questions_and_reminders_are_not_the_users_budget(world, text):
    assert tc.handle(object(), 7, text, "fa") is None


# --- Codex round 2 (PR 249) ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["My son is 10 years old", "I am not 30 years old", "my sister is 40 years old", "پسرم ۱۰ ساله است", "من ۳۰ ساله نیستم", "he weighs 70 kg",
                                  "همسرم وزنش ۷۰ کیلو است"])
def test_statements_about_other_people_or_negations_never_overwrite_the_profile(world, text):
    world.profile.update(sex="male", birth_year=YEAR - 40, height_cm=180, weight_kg=80.0)
    before = dict(world.profile)
    assert tc.handle(object(), 7, text, "en") is None
    assert world.profile == before and world.writes == []


@pytest.mark.parametrize("asked_item_, text", [("age", "I walked 30 minutes"), ("age", "۳۰ دقیقه پیاده‌روی کردم"), ("weight", "I ran 45 minutes"),
                                               ("height", "I swam 60 minutes"), ("age", "I paid 35 dollars"), ("weight", "I did yoga for 30 min")])
def test_a_short_reply_must_look_like_an_answer_to_the_open_question(world, asked_item_, text):
    world.last_reply = sedi_copy.t(f"today.energy.ask.{asked_item_}", "en")
    world.profile.update(sex="male", birth_year=YEAR - 40, height_cm=180, weight_kg=80.0)
    before = dict(world.profile)
    tc.handle(object(), 7, text, "en")
    assert world.profile == before  # nothing was taken for an age / height / weight


def test_an_activity_report_after_a_question_still_reaches_the_ledger(world, monkeypatch):
    logged = []
    monkeypatch.setattr(td, "log_activity", lambda db, uid, activity, minutes=None, **kw: logged.append((activity, minutes)) or {"energy_kcal": None})
    world.last_reply = sedi_copy.t("today.energy.ask.age", "en")
    out = tc.handle(object(), 7, "I walked 30 minutes", "en")
    assert logged == [("walking", 30)] and out and world.profile["birth_year"] is None


def test_an_explicit_weight_statement_after_an_age_question_is_a_weight(world):
    world.last_reply = sedi_copy.t("today.energy.ask.age", "en")
    tc.handle(object(), 7, "I weigh 70 kg", "en")
    assert world.profile["weight_kg"] == 70.0 and world.profile["birth_year"] is None


@pytest.mark.parametrize("item, text, field, value", [("age", "۳۵ ساله", "birth_year", YEAR - 35), ("age", "35 years old", "birth_year", YEAR - 35), ("height", "175 cm", "height_cm", 175),
                                                      ("height", "قدم ۱۷۵ سانتی‌متر است", "height_cm", 175), ("weight", "حدود ۷۰ کیلو", "weight_kg", 70.0),
                                                      ("weight", "about 70 kg", "weight_kg", 70.0), ("weight", "٧٠ كيلو", "weight_kg", 70.0)])
def test_real_answers_with_units_and_filler_are_still_answers(world, item, text, field, value):
    world.last_reply = sedi_copy.t(f"today.energy.ask.{item}", "fa")
    tc.handle(object(), 7, text, "fa")
    assert world.profile[field] == value


@pytest.mark.parametrize("text", ["I have anorexia. Can you help?", "I think I have anorexia. How many calories should I eat?", "من بی‌اشتهایی عصبی دارم. کمکم می‌کنی؟"])
def test_a_disclosure_followed_by_a_question_is_remembered(text):
    assert eb.is_self_disclosure(text) is True


@pytest.mark.parametrize("text", ["Do I have anorexia?", "What is anorexia? Tell me more.", "My sister has anorexia. What can I do?", "I do not have anorexia. Thanks."])
def test_questions_negations_and_other_people_are_still_not_disclosures(text):
    assert eb.is_self_disclosure(text) is False


# --- Codex round 3 (PR 249) ---------------------------------------------------------------------------------------------------------------------
def test_each_value_comes_from_its_own_statement(world):
    out = tc.handle(object(), 7, "I am 30, my weight is 70 kg", "en")
    assert world.profile["weight_kg"] == 70.0 and world.profile["birth_year"] == YEAR - 30 and out


@pytest.mark.parametrize("text, kg", [("I weigh 150 pounds", 68.0), ("I weigh 150 lb", 68.0), ("وزنم ۱۵۰ پوند است", 68.0)])
def test_pounds_are_converted_to_kilograms(world, text, kg):
    tc.handle(object(), 7, text, "en")
    assert world.profile["weight_kg"] == kg


@pytest.mark.parametrize("text", ["my height is 6 feet", "my height is 70 inches", "قدم ۷۰ اینچ است"])
def test_lengths_in_feet_or_inches_are_never_taken_for_centimetres(world, text):
    tc.handle(object(), 7, text, "en")
    assert world.profile["height_cm"] is None


@pytest.mark.parametrize("text, want", [("I do not want to lose weight", None), ("maintain, not lose", "maintain"), ("I don't want to gain weight", None),
                                        ("نمی‌خوام لاغر بشم", None), ("حفظ وزن، نه کاهش", "maintain"), ("I want to lose weight", "lose"), ("لا أريد إنقاص الوزن", None)])
def test_a_refused_goal_is_never_chosen(text, want):
    assert ei.parse_goal(text) == want


def test_a_negated_goal_answer_does_not_reduce_the_budget(world):
    world.profile.update(sex="male", birth_year=YEAR - 35, height_cm=175, weight_kg=70.0)
    world.stored.update(day="sit")
    world.last_reply = sedi_copy.t("today.energy.ask.goal", "en")
    tc.handle(object(), 7, "I do not want to lose weight", "en")
    assert world.stored["goal"] == "maintain"
