"""R-171 P3a: pain 0-10 from the chat - recorded, trend read back, tracked regions asked once, safety, no hijack of a first complaint.
DB-less: the I6 log / draft and the clock are small fakes; the conversation is driven turn by turn."""
from datetime import date, datetime, timedelta

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import pain_log as pl
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import today as td

LANGS = ["fa", "en", "ar"]


class _World:
    def __init__(self):
        self.today = date(2026, 12, 10)
        self.log = ""
        self.draft = {}
        self.interview = {}


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: world.today)
    monkeypatch.setattr(pl, "_fact", lambda db, uid: world.log)
    monkeypatch.setattr(pl, "_save", lambda db, uid, rows: setattr(world, "log", "; ".join(f"{r} {d.isoformat()} {s}" for r, d, s in sorted(rows, key=lambda x: x[1])[-pl.MAX_ENTRIES:])) or True)
    monkeypatch.setattr(pl, "_read", lambda db, uid: dict(world.draft))
    monkeypatch.setattr(pl, "_write", lambda db, uid, d: world.draft.clear() or world.draft.update(d, at="now"))
    monkeypatch.setattr(pl, "_clear", lambda db, uid: world.draft.clear())
    monkeypatch.setattr(pi, "_read", lambda db, uid: dict(world.interview))
    return world


def say(text, lang="fa"):
    return pl.handle(object(), 1, text, lang)


def fa(key, **kw):
    return sedi_copy.t(key, "fa", **kw)


def advance(world, days):
    world.today = world.today + timedelta(days=days)


# ---- reading the number ----------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, want", [
    ("درد زانوم ۶ از ۱۰ است", 6), ("knee pain 7/10", 7), ("my pain is 4 out of 10", 4), ("ألم الركبة 5 من 10", 5), ("نمره درد: ۳", 3), ("pain score 8", 8),
    ("دردم ۱۰ از ۱۰ است", 10), ("دیگر درد ندارم", 0), ("I am pain free", 0), ("لا ألم الآن", 0),
    ("از ۳ روز پیش درد دارم", None), ("درد ۳ هفته است", None), ("pain for 3 days", None), ("درد زانوم ۱۵ از ۱۰ است", None),
])
def test_the_score_is_read_from_the_words(text, want):
    assert pl.score_of(text) == want


@pytest.mark.parametrize("text, want", [("۶", 6), ("حدود ۴", 4), ("about 5", 5), ("پنج", 5), ("ten", 10), ("صفر", 0), ("نمی‌دانم", None), ("۱۴", None), ("امروز زانوم خیلی بدتر شده است", None)])
def test_a_bare_answer_is_a_score_only_after_the_question(text, want):
    assert pl.score_of(text, answer=True) == want


@pytest.mark.parametrize("text, region", [("زانوم درد می‌کند", "knee"), ("my lower back hurts", "low_back"), ("ألم في الكتف", "shoulder"), ("آرنجم درد می‌کند", "elbow"),
                                            ("my ankle hurts", "ankle"), ("درد دارم", "general")])
def test_the_region_is_found(text, region):
    assert pl.region_of(text) == region


# ---- a first complaint is not hijacked ----------------------------------------------------------------------------------------------------------------
def test_the_first_number_is_recorded_silently_and_the_conversation_continues(w):
    assert say("زانوم درد می‌کند، ۶ از ۱۰") is None
    assert w.log == "knee 2026-12-10 6"


def test_a_pain_complaint_without_a_number_is_not_taken_when_nothing_is_tracked(w):
    assert say("زانوم خیلی درد می‌کند") is None and not w.draft and w.log == ""


@pytest.mark.parametrize("text", ["سلام", "امروز ورزش کردم", "برنامه غذایی می‌خواهم", "مادرم زانوش ۶ از ۱۰ درد دارد", "my wife has knee pain 7/10"])
def test_other_talk_and_other_persons_are_left_alone(w, text):
    assert say(text) is None and w.log == ""


def test_an_open_programme_interview_keeps_its_answers(w):
    w.interview = {"domain": "exercise", "await": "limit"}
    assert say("زانوم درد می‌کند ۶ از ۱۰") is None and w.log == ""


# ---- tracking: the trend is read back ---------------------------------------------------------------------------------------------------------------
def test_the_second_number_gets_the_direction(w):
    say("درد زانوم ۷ از ۱۰ است")
    advance(w, 3)
    reply = say("درد زانوم ۴ از ۱۰ است")
    assert fa("pain.recorded", area=fa("pain.area.knee"), score=4) in reply
    assert fa("pain.trend.better", prev=7, score=4, series="7، 4") in reply
    assert w.log == "knee 2026-12-10 7; knee 2026-12-13 4"


@pytest.mark.parametrize("scores, kind", [([5, 5], "same"), ([5, 6], "same"), ([5, 3], "better"), ([5, 7], "worse"), ([3, 5, 7], "worse_again"), ([7, 5, 7], "worse")])
def test_the_trend_classes(scores, kind):
    assert pl.trend(scores) == kind


def test_a_worsening_trend_ends_with_one_direct_offer_that_the_yes_routing_understands(w):
    say("درد زانوم ۳ از ۱۰ است")
    advance(w, 2)
    reply = say("درد زانوم ۶ از ۱۰ است")
    assert reply.rstrip().endswith(fa("pain.offer"))
    from backend.app.services.intelligence.specialist_offer import is_specialist_offer

    assert is_specialist_offer(reply)


def test_a_better_trend_has_no_offer(w):
    say("درد زانوم ۷ از ۱۰ است")
    advance(w, 2)
    assert fa("pain.offer") not in say("درد زانوم ۳ از ۱۰ است")


def test_the_same_day_replaces_the_entry(w):
    say("درد زانوم ۷ از ۱۰ است")
    say("درد زانوم ۵ از ۱۰ است")
    assert w.log == "knee 2026-12-10 5"


def test_regions_are_separate_series(w):
    say("درد زانوم ۷ از ۱۰ است")
    advance(w, 1)
    assert say("درد شانه‌ام ۴ از ۱۰ است") is None  # the first shoulder number
    assert "knee 2026-12-10 7" in w.log and "shoulder 2026-12-11 4" in w.log


# ---- the question for a tracked region ----------------------------------------------------------------------------------------------------------------
def test_a_tracked_region_is_asked_once_and_the_bare_answer_is_recorded(w):
    say("درد زانوم ۶ از ۱۰ است")
    advance(w, 2)
    ask = say("زانوم دوباره درد می‌کند")
    assert ask == fa("pain.ask", area=fa("pain.area.knee"), last=6) and w.draft["region"] == "knee"
    reply = say("۴")
    assert fa("pain.trend.better", prev=6, score=4, series="6، 4") in reply and not w.draft


def test_an_answer_that_is_not_a_number_drops_the_question_and_the_chat_continues(w):
    say("درد زانوم ۶ از ۱۰ است")
    advance(w, 2)
    say("زانوم دوباره درد می‌کند")
    assert say("نمی‌دانم") is None and not w.draft


def test_a_region_not_tracked_for_a_month_is_not_asked(w):
    say("درد زانوم ۶ از ۱۰ است")
    advance(w, 45)
    assert say("زانوم درد می‌کند") is None and not w.draft


def test_a_first_answer_to_the_question_is_acknowledged(w):
    w.draft = {"region": "neck", "at": "now"}
    reply = say("۵")
    assert fa("pain.first") in reply and w.log == "neck 2026-12-10 5"


# ---- safety ------------------------------------------------------------------------------------------------------------------------------------------
def test_a_first_high_score_is_not_silent(w):
    reply = say("درد کمرم ۹ از ۱۰ است")
    assert fa("pain.high") in reply and w.log == "low_back 2026-12-10 9"


def test_a_red_flag_in_the_words_gets_the_guard_text_even_on_a_first_number(w):
    reply = say("بی‌اختیاری ادرار دارم و کمرم درد می‌کند ۵ از ۱۰")
    from backend.app.services.care_journey import msk_guard

    assert msk_guard.care_text("urgent", "fa") in reply and fa("pain.offer") not in reply


# ---- languages + contract ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang, first, second", [("fa", "درد زانوم ۷ از ۱۰ است", "درد زانوم ۴ از ۱۰ است"), ("en", "my knee pain is 7 out of 10", "my knee pain is 4 out of 10"),
                                                  ("ar", "ألم الركبة 7 من 10", "ألم الركبة 4 من 10")])
def test_the_trend_in_every_language(w, lang, first, second):
    assert say(first, lang) is None
    advance(w, 2)
    reply = say(second, lang)
    assert sedi_copy.t("pain.recorded", lang, area=sedi_copy.t("pain.area.knee", lang), score=4) in reply
    assert sedi_copy.t("pain.trend.better", lang, prev=7, score=4, series="7, 4" if lang == "en" else "7، 4") in reply


def test_every_fact_key_the_route_writes_is_allowed_by_the_memory_contract():
    from backend.app.services.memory.memory_contract import ALLOWED_KEYS

    assert pl.DRAFT_KEY in ALLOWED_KEYS[pl.DRAFT_DOMAIN] and pl.LOG_KEY in ALLOWED_KEYS[pl.LOG_DOMAIN]


def test_the_log_is_bounded(w):
    for i in range(60):
        w.today = date(2026, 1, 1) + timedelta(days=i)
        pl.record(object(), 1, "knee", 5, w.today)
    assert len(w.log.split("; ")) == pl.MAX_ENTRIES


# ---- Codex PR 288 -------------------------------------------------------------------------------------------------------------------------------
def test_a_red_flag_without_a_number_is_answered_before_the_tracking_question(w):
    say("درد کمرم ۴ از ۱۰ است")
    advance(w, 2)
    reply = say("بی‌اختیاری ادرار دارم و کمرم درد می‌کند")
    from backend.app.services.care_journey import msk_guard

    assert reply == msk_guard.care_text("urgent", "fa") and not w.draft


@pytest.mark.parametrize("text", ["my father has knee pain 9/10", "پدرم زانوش ۶ از ۱۰ درد دارد", "my son's knee pain is 7/10", "برادرم کمردرد دارد ۸ از ۱۰", "her knee pain is 8/10", "ألم ركبة أبي 7 من 10 وزوجي ألمه 6 من 10"])
def test_a_male_relative_or_any_third_person_is_never_recorded(w, text):
    assert say(text) is None and w.log == ""


def test_a_named_other_region_in_the_answer_is_a_new_complaint_not_the_asked_one(w):
    say("درد زانوم ۶ از ۱۰ است")
    advance(w, 2)
    say("زانوم دوباره درد می‌کند")
    assert w.draft["region"] == "knee"
    assert say("my shoulder pain is 7/10", "en") is None  # first shoulder number: silent
    assert w.log == "knee 2026-12-10 6; shoulder 2026-12-12 7" and not w.draft
