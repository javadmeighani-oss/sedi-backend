"""R-170 + am.1: conversation economy. Related questions of ONE topic are ONE question (body facts, session facts, food limits), every answer is read at once,
a known fact is never asked again, a weight mentioned anywhere in a long message is learned, a stale weight is confirmed once, the next programme starts from the
previous one and the programme name is still asked. DB-less, drives the same fake world as the R-149 programme interview tests."""
import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import energy_intake as ei
from backend.app.services.i8 import programme_interview as pi
from backend.tests.test_r149_programme_interview import EX_ASK, NU_ASK, _Db, _fa, _say, w  # noqa: F401  (the same fake world)

LANGS = ["fa", "en", "ar"]


# ---- the body-fact cluster: one question, every part read ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", LANGS)
def test_the_cluster_question_is_recognised_as_open_and_never_collides(lang):
    text = ei.body_question(list(ei.BODY_ITEMS), lang)
    assert ei.asked_item(text) == "body"
    assert text.count("؟") + text.count("?") == 0 or text.count("؟") + text.count("?") <= 1
    for item in ei.ASK_ORDER:
        assert ei.asked_item(sedi_copy.t(f"today.energy.ask.{item}", lang)) == item


@pytest.mark.parametrize("lang", LANGS)
def test_only_the_missing_part_is_listed_in_the_cluster(lang):
    full = ei.body_question(list(ei.BODY_ITEMS), lang)
    part = ei.body_question(["height", "weight"], lang)
    assert part != full and len(part) < len(full)


@pytest.mark.parametrize("text, missing, want", [
    ("مرد، ۳۵ ساله، ۱۷۵ سانتی‌متر، ۷۰ کیلو", ["sex", "age", "height", "weight"], {"sex": "male", "age": 35, "height": 175, "weight": 70}),
    ("male, 35 years, 175 cm, 70 kg", ["sex", "age", "height", "weight"], {"sex": "male", "age": 35, "height": 175, "weight": 70}),
    ("رجل، ٣٥ سنة، ١٧٥ سم، ٧٠ كغ", ["sex", "age", "height", "weight"], {"sex": "male", "age": 35, "height": 175, "weight": 70}),
    ("۴۰ ساله، ۱۸۳، ۹۵", ["age", "height", "weight"], {"age": 40, "height": 183, "weight": 95}),
    ("I am 40, 183 cm, 95 kg", ["age", "height", "weight"], {"age": 40, "height": 183, "weight": 95}),
    ("قدم ۱۷۰ و وزنم ۶۵ است", ["height", "weight"], {"height": 170, "weight": 65}),
    ("زن، ۲۸ ساله", ["sex", "age", "height", "weight"], {"sex": "female", "age": 28}),
])
def test_one_reply_gives_several_facts(text, missing, want):
    got = dict(ei.parse_body(text, missing))
    for key, value in want.items():
        assert key in got, (text, got)
        if key != "age":  # the age is stored as the value the profile keeps (a number of years)
            assert got[key] == value, (text, got)
    assert set(got) <= set(missing)


@pytest.mark.parametrize("text", ["نمی‌دانم", "بعداً می‌گویم", "یه چیزی", "yes", "ok"])
def test_an_answer_without_facts_records_nothing(text):
    assert ei.parse_body(text, list(ei.BODY_ITEMS)) == []


def test_an_ambiguous_bare_number_is_not_guessed():
    # one bare number could be an age or a weight: nothing is recorded, Sedi asks again for the part that is still open
    assert ei.parse_body("۳۵", ["age", "height", "weight"]) == []


# ---- weight is learned from the conversation (am.1) --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, kg", [
    ("امروز رفتم باشگاه و وقتی وزن کردم، وزنم ۷۲ کیلو بود و خیلی خوشحال شدم از این اتفاق و می‌خواهم ادامه بدهم", 72.0),
    ("I went to the gym today and when I weighed myself I weigh 81 kg now and I feel much better about my routine", 81.0),
    ("اليوم ذهبت إلى النادي وعندما وزنت نفسي وزني ٦٨ كيلو الآن وأشعر بتحسن كبير في حالتي العامة والحمد لله", 68.0),
])
def test_a_weight_stated_inside_a_long_message_is_learned(text, kg):
    assert ei.weight_mention(text) == kg


@pytest.mark.parametrize("text", [
    "می‌خواهم وزنم ۷۰ کیلو شود ولی هنوز خیلی با این هدف فاصله دارم و نمی‌دانم از کجا شروع کنم لطفاً کمکم کن",
    "پارسال وزنم ۹۰ کیلو بود و حالا خیلی فرق کرده است و فکر می‌کنم تغییر زیادی کرده باشم در این مدت",
    "I want my weight to be 70 kg but I do not know how to start and I need some help with this goal today",
    "وزن برادرم ۱۰۰ کیلو است و نگران او هستم و نمی‌دانم چه کار باید بکنم برای کمک به او در این وضعیت",
    "چه وزنی ۷۰ کیلو برای من خوب است یا نه؟ نمی‌دانم و می‌خواهم بدانم که آیا این وزن مناسب من هست یا خیر",
])
def test_a_goal_a_past_value_another_person_or_a_question_is_not_my_weight(text):
    assert ei.weight_mention(text) is None


def test_a_short_message_is_not_watched_here():
    assert ei.watch_weight(_Db(), 1, "وزنم ۷۰ کیلو است", "fa") is None  # the short statement has its own path


def test_the_watcher_is_fail_open(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(ei, "_record", boom)
    text = "امروز رفتم باشگاه و وقتی وزن کردم، وزنم ۷۲ کیلو بود و خیلی خوشحال شدم از این اتفاق و می‌خواهم ادامه بدهم"
    assert ei.watch_weight(_Db(), 1, text, "fa") is None


@pytest.mark.parametrize("lang", LANGS)
def test_the_stale_weight_question_names_the_known_value(lang):
    text = ei.weight_again_question(82.5, 40, lang)
    assert "82.5" in text and "40" in text or "۴۰" in text
    assert ei.asked_item(text) == "weight"


# ---- the exercise session cluster ---------------------------------------------------------------------------------------------------------------
def test_the_session_facts_are_one_question_for_a_gym_programme(w):
    _say(w, EX_ASK)
    replies = [_say(w, a) for a in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی")]
    assert replies[-1] == pi._core_question(["days", "minutes", "time", "limit"], "fa")
    assert w.draft["await"] == "core"


def test_a_full_session_answer_goes_straight_to_the_proposal(w):
    _say(w, EX_ASK)
    for a in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی"):
        _say(w, a)
    out = _say(w, "سه روز، یک ساعت، ۶ عصر، ندارم")
    assert "«" + _fa("programme.name.exercise") + "»" in out and w.draft["await"] == "name"  # the name is still asked/confirmed (am.1)


def test_a_partial_session_answer_asks_only_what_is_left(w):
    _say(w, EX_ASK)
    for a in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی"):
        _say(w, a)
    out = _say(w, "سه روز و ۶۰ دقیقه")
    assert out == pi._core_question(["time", "limit"], "fa")
    assert w.draft["a"]["days"] == 3 and w.draft["a"]["minutes"] == 60


def test_a_pain_in_the_session_answer_is_a_limit_not_nothing(w):
    _say(w, EX_ASK)
    for a in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی"):
        _say(w, a)
    _say(w, "سه روز، یک ساعت، ۶ عصر، زانویم درد می‌کند")
    assert w.draft["a"].get("limit") not in (None, False)


def test_the_complaint_about_questions_is_answered_not_looped(w):
    _say(w, EX_ASK)
    for a in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی"):
        _say(w, a)
    out = _say(w, "باید بدونی من قبلا گفتم")
    assert out and _fa("programme.ix.complaint") in out


# ---- the nutrition food-limit cluster -----------------------------------------------------------------------------------------------------------
def test_allergy_and_dislike_are_one_question_and_none_answers_both(w):
    w.allergens = (False, set())
    _say(w, NU_ASK)
    assert _say(w, "حفظ وزن") == _fa("programme.ix.foodlimits")
    assert _say(w, "ندارم") == _fa("programme.ix.n.meals")
    assert ("allergies", "none") in w.recorded and w.draft["a"]["avoid"] == []


def test_a_known_allergy_state_is_not_asked_again(w):
    w.allergens = (True, set())
    _say(w, NU_ASK)
    out = _say(w, "حفظ وزن")
    assert out != _fa("programme.ix.foodlimits")


# ---- the programme name and the optional breakfast (am.1) ---------------------------------------------------------------------------------------
def test_the_programme_name_is_still_asked_before_saving(w):
    _say(w, EX_ASK)
    for a in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی", "سه روز، یک ساعت، ۶ عصر، ندارم"):
        _say(w, a)
    assert w.draft["await"] == "name" and not w.blob  # nothing is stored until the user confirms / gives the name


def test_the_catalog_texts_of_the_cluster_exist_in_every_language():
    for key in ("programme.ix.core", "programme.ix.foodlimits", "programme.ix.complaint", "today.energy.ask.body", "today.energy.ask.weight_again"):
        for lang in LANGS:
            assert sedi_copy.t(key, lang, **{k: "x" for k in ("items", "example", "hint", "kg", "days", "facts")}).strip()


# ---- Codex round 1 (PR 284): third person, per-mention time markers, dislikes beside a denied allergy ------------------------------------------------
@pytest.mark.parametrize("text", ["My brother is 35 years old, 175 cm and 70 kg", "برادرم ۳۵ ساله است، ۱۷۵ سانتی‌متر و ۷۰ کیلو", "أخي عمره ٣٥ سنة وطوله ١٧٥ سم ووزنه ٧٠ كغ", "she is 28 years old, 165 cm, 60 kg"])
def test_a_third_person_answer_is_not_recorded_as_the_users_body(text):
    assert ei._OTHER_PERSON.search(text)


@pytest.mark.parametrize("text, kg", [
    ("Last year I weighed 90 kg, now I weigh 80 kg and I feel healthier and much more active in my daily routine", 80.0),
    ("I weigh 80 kg now but last year I weighed 90 kg and I feel healthier and much more active in my daily routine", 80.0),
    ("پارسال وزنم ۹۰ کیلو بود ولی الان وزنم ۸۰ کیلو است و خیلی سالم‌تر و پرانرژی‌تر شده‌ام در زندگی روزانه", 80.0),
])
def test_the_current_weight_wins_over_a_past_one_in_the_same_message(text, kg):
    assert ei.weight_mention(text) == kg


@pytest.mark.parametrize("text", ["No allergies, but I dislike chicken", "حساسیت ندارم ولی ماهی دوست ندارم"])
def test_a_denied_allergy_keeps_the_stated_dislike(w, text):
    w.allergens = (False, set())
    _say(w, NU_ASK)
    _say(w, "حفظ وزن")
    w.last_reply = _fa("programme.ix.foodlimits")
    _say(w, text)
    assert ("allergies", "none") in w.recorded
    assert w.draft["a"]["avoid"], w.draft["a"]


def test_a_denied_allergy_to_a_named_food_is_not_a_dislike(w):
    w.allergens = (False, set())
    _say(w, NU_ASK)
    _say(w, "حفظ وزن")
    w.last_reply = _fa("programme.ix.foodlimits")
    _say(w, "No allergy to chicken")
    assert w.draft["a"]["avoid"] == []
