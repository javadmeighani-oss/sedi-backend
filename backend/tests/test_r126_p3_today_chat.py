"""R-126 P3a (Javad 2026-12-04): the «امروز» model in the chat - a first-person past TODAY report with an activity and a duration is recorded once and
answered with the updated coach line; «what is my target today?» is answered from the same read model; everything else is left to the normal flow."""
from types import SimpleNamespace

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import body_model as bm
from backend.app.services.i8 import today as td
from backend.app.services.i8 import today_chat as tc

COACH = "COACH-LINE"


@pytest.fixture()
def engine(monkeypatch):
    calls = {"log": []}

    def fake_log(db, uid, activity, minutes=None, **kw):
        calls["log"].append((uid, activity, minutes, kw.get("channel")))
        return {"activity": activity, "minutes": minutes, "energy_kcal": 490 if activity == "football" else None}

    monkeypatch.setattr(td, "log_activity", fake_log)
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: {"coach": COACH})
    return calls


# --- reports -------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang, text, activity, minutes", [
    ("fa", "امروز یک ساعت فوتبال بازی کردم", "football", 60),
    ("fa", "نیم ساعت شنا کردم", "swimming", 30),
    ("fa", "۴۵ دقیقه پیاده‌روی رفتم", "walking", 45),
    ("fa", "دو ساعت کوه رفتم", "hiking", 120),
    ("en", "I played football for an hour", "football", 60),
    ("en", "I went swimming for 30 min", "swimming", 30),
    ("en", "did yoga for half an hour today", "yoga", 30),
    ("ar", "لعبت كرة القدم ساعة", "football", 60),
    ("ar", "مارست السباحة نصف ساعة", "swimming", 30),
])
def test_a_first_person_past_report_is_recorded_once_and_answered(engine, lang, text, activity, minutes):
    out = tc.handle(object(), 7, text, lang)
    assert engine["log"] == [(7, activity, minutes, "chat")]
    assert out.startswith(sedi_copy.t("today.chat.logged", lang, activity=bm.name("activity", activity, lang), minutes=minutes))
    assert out.endswith(COACH)


def test_energy_is_mentioned_only_when_known(engine):
    assert "490" in tc.handle(object(), 7, "امروز یک ساعت فوتبال بازی کردم", "fa")
    assert "کیلوکالری" not in tc.handle(object(), 7, "نیم ساعت پیاده‌روی کردم", "fa")


@pytest.mark.parametrize("text", [
    "میخوام یک ساعت فوتبال بازی کنم", "فردا یک ساعت شنا میرم", "دیروز یک ساعت فوتبال بازی کردم", "یک ساعت فوتبال دیدم", "امروز ورزش نکردم",
    "یک ساعت فوتبال بازی کردی؟", "یادم بنداز ساعت ۵ یک ساعت ورزش کردم", "فوتبال بازی کردم",                    # no duration
    "I want to play football for an hour", "I will swim for 30 min tomorrow", "I played football yesterday for an hour", "I watched football for an hour",
    "I did not exercise today", "should I walk for 30 minutes?",
    "أريد أن ألعب كرة القدم ساعة", "لعبت كرة القدم أمس ساعة", "شاهدت كرة القدم ساعة", "لم أمارس الرياضة اليوم",
])
def test_wishes_plans_questions_negations_other_days_and_watching_are_never_reports(engine, text):
    assert tc.handle(object(), 7, text, "fa") is None
    assert engine["log"] == []


# --- ask ------------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang, text", [
    ("fa", "امروز چقدر باید ورزش کنم؟"), ("fa", "برنامه ورزش امروزم چیه"), ("fa", "هدف امروز من چیست"),
    ("en", "what is my workout target today?"), ("en", "how much should I exercise today"), ("en", "today's goal"),
    ("ar", "ما هو هدف اليوم؟"), ("ar", "ماذا أفعل اليوم من تمرين"),
])
def test_a_question_about_todays_movement_gets_the_coach_line(engine, lang, text):
    assert tc.handle(object(), 7, text, lang) == COACH
    assert engine["log"] == []


@pytest.mark.parametrize("text", ["سلام حالت چطوره", "امروز هوا چطوره", "what is the weather today", "رژیم غذایی امروزم چیه", "یادم بنداز امروز ورزش کنم",
                                  "remind me to exercise today", "", "   "])
def test_other_chat_is_left_to_the_normal_flow(engine, text):
    assert tc.handle(object(), 7, text, "fa") is None


def test_fail_open_and_no_user(monkeypatch):
    assert tc.handle(None, 7, "یک ساعت فوتبال بازی کردم", "fa") is None
    assert tc.handle(object(), None, "یک ساعت فوتبال بازی کردم", "fa") is None

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(td, "log_activity", boom)
    db = SimpleNamespace(rollback=lambda: None)
    assert tc.handle(db, 7, "یک ساعت فوتبال بازی کردم", "fa") is None


def test_an_empty_coach_line_falls_through(monkeypatch):
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: {"coach": ""})
    assert tc.handle(object(), 7, "امروز چقدر باید ورزش کنم؟", "fa") is None


def test_catalog_keys_three_languages():
    for key, kw in (("today.chat.logged", {"activity": "x", "minutes": 5}), ("today.chat.energy", {"kcal": 100})):
        for lang in ("fa", "ar", "en"):
            assert sedi_copy.t(key, lang, **kw).strip()
