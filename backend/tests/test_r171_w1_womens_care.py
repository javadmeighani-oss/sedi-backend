"""R-171 W1: women's care for ages 40+ - topic briefs, red-flag signs, screening state, one cluster question, the answer read, the reminder only after «yes».
DB-less: the profile, the I6 facts, the open question and the event owner are small fakes; the conversation is driven turn by turn."""
from datetime import date, datetime

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import today as td
from backend.app.services.i8 import womens_care as wc

TODAY = date(2026, 12, 10)
NOW = datetime(2026, 12, 10)
LANGS = ["fa", "en", "ar"]


class _Q:
    def filter(self, *a, **k):
        return self

    def first(self):
        return None


class _Db:
    def commit(self):
        return None

    def rollback(self):
        return None

    def query(self, *a):
        return _Q()


class _World:
    def __init__(self):
        self.profile = {"age": 52, "stage": "middle_age", "sex": "female"}
        self.draft, self.facts, self.events, self.interview = {}, {}, [], {}


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: TODAY)
    monkeypatch.setattr(td, "_profile", lambda db, uid, day: dict(world.profile))
    monkeypatch.setattr(wc, "_read", lambda db, uid: dict(world.draft))
    monkeypatch.setattr(wc, "_write", lambda db, uid, d: world.draft.clear() or world.draft.update(d, at="now"))
    monkeypatch.setattr(wc, "_clear", lambda db, uid: world.draft.clear())
    monkeypatch.setattr(wc, "_facts", lambda db, uid, domain: {k[1]: v for k, v in world.facts.items() if k[0] == domain})
    monkeypatch.setattr(wc, "_write_history", lambda db, uid, hist: world.facts.__setitem__(("medical", "screening_history"), "; ".join(f"{t} {hist[t]}" for t in wc.TESTS if t in hist)) or True)
    monkeypatch.setattr(pi, "_read", lambda db, uid: dict(world.interview))
    import backend.app.services.gate2_data_service as g2

    monkeypatch.setattr(g2, "create_event", lambda db, uid, body: world.events.append(body) or {"id": len(world.events)})
    return world


def say(text, lang="fa"):
    return wc.handle(_Db(), 1, text, lang)


def fa(key, **kw):
    return sedi_copy.t(key, "fa", **kw)


# ---- who it is for ----------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("profile", [{"age": 52, "sex": "male"}, {"age": 35, "sex": "female"}, {"age": None, "sex": "female"}, {"age": 52, "sex": None}])
def test_silent_unless_a_woman_of_forty_or_more(w, profile):
    w.profile = profile
    assert say("پوکی استخوان چیست؟") is None and say("ماموگرافی لازم است؟") is None


def test_a_red_flag_reaches_a_younger_woman_too(w):
    w.profile = {"age": 33, "sex": "female"}
    assert say("یک توده در پستانم حس می‌کنم") == fa("womens.redflag.breast")
    w.profile = {"age": 33, "sex": "male"}
    assert say("یک توده در پستانم حس می‌کنم") is None


@pytest.mark.parametrize("text", ["مادرم پوکی استخوان دارد", "my mother has osteoporosis", "خواهرم ماموگرافی کرده", "أمي عندها هشاشة العظام"])
def test_another_persons_condition_is_not_hers(w, text):
    assert say(text) is None


# ---- the topic briefs (matrix: topics x languages) ---------------------------------------------------------------------------------------------
TOPICS = {
    "menopause": {"fa": "گرگرفتگی دارم و دیگر قاعده نمی‌شوم", "en": "I get hot flushes, is this menopause?", "ar": "عندي هبات ساخنة وأظن أنه سن اليأس"},
    "bone": {"fa": "پوکی استخوان چطور پیشگیری می‌شود؟", "en": "How do I protect my bones from osteoporosis?", "ar": "كيف أحمي نفسي من هشاشة العظام؟"},
    "breast": {"fa": "ماموگرافی را هر چند وقت باید انجام داد؟", "en": "How often should I get a mammogram?", "ar": "كل كم سنة أجري التصوير الشعاعي للثدي؟"},
    "cervical": {"fa": "پاپ اسمیر چیست؟", "en": "What is a pap smear?", "ar": "ما هي مسحة عنق الرحم؟"},
    "pelvic": {"fa": "موقع سرفه ادرار نشت می‌کند، چه کنم؟", "en": "I leak urine when I cough, what can I do about it?", "ar": "يحدث تسرب البول عند السعال، ماذا أفعل؟"},
    "overview": {"fa": "چکاپ زنان بالای ۴۰ سال چیست؟", "en": "What screening checks do women over 40 need?", "ar": "ما فحوصات للمرأة بعد الأربعين؟"},
}


@pytest.mark.parametrize("topic", sorted(TOPICS))
@pytest.mark.parametrize("lang", LANGS)
def test_each_topic_gets_its_brief_in_every_language(w, topic, lang):
    reply = say(TOPICS[topic][lang], lang)
    assert reply and reply.startswith(sedi_copy.t(f"womens.brief.{topic}", lang)), (topic, lang, reply)


@pytest.mark.parametrize("text", ["سلام", "امروز ورزش کردم", "دلم درد می‌کند", "what is my diet plan?", "برنامه غذایی می‌خواهم"])
def test_other_talk_is_not_taken(w, text):
    assert say(text) is None


def test_an_open_programme_interview_keeps_its_answers(w):
    w.interview = {"domain": "exercise", "await": "kind"}
    assert say("پوکی استخوان دارم") is None


# ---- red flags: matrix (sign x language), no «emergency» line, one direct offer to find a specialist ----------------------------------------------------
FLAGS = {
    "bleeding": {"fa": "بعد از یائسگی خونریزی دارم", "en": "I am postmenopausal and I have bleeding", "ar": "بعد انقطاع الطمث عندي نزيف"},
    "breast": {"fa": "یک توده در سینه‌ام پیدا کرده‌ام", "en": "I found a lump in my breast", "ar": "وجدت كتلة في الثدي"},
    "pelvic": {"fa": "درد شدید پایین شکم دارم", "en": "I have severe pain in my lower belly", "ar": "عندي ألم شديد في أسفل البطن"},
}


@pytest.mark.parametrize("sign", sorted(FLAGS))
@pytest.mark.parametrize("lang", LANGS)
def test_a_red_flag_goes_to_a_doctor_quickly_with_a_direct_offer(w, sign, lang):
    reply = say(FLAGS[sign][lang], lang)
    assert reply == sedi_copy.t(f"womens.redflag.{sign}", lang)
    from backend.app.services.intelligence.specialist_offer import is_specialist_offer

    assert is_specialist_offer(reply)
    assert "115" not in reply and "اورژانس" not in reply


@pytest.mark.parametrize("text", ["درد سینه‌ام قبل از قاعدگی است", "سرفه و خلط سینه دارم", "قبل از یائسگی قاعدگی‌هایم نامنظم است", "pain in my chest when I run"])
def test_ordinary_words_are_not_red_flags(w, text):
    assert wc.red_flag(text) is None


# ---- the screening state ------------------------------------------------------------------------------------------------------------------------
def test_the_state_follows_the_usual_interval():
    assert wc.state_of("mammography", {"mammography": "2025"}, NOW) == "ok"
    assert wc.state_of("mammography", {"mammography": "2023"}, NOW) == "due"
    assert wc.state_of("pap", {"pap": "2024"}, NOW) == "ok"
    assert wc.state_of("pap", {"pap": "2022"}, NOW) == "due"
    assert wc.state_of("pap", {"pap": "never"}, NOW) == "never"
    assert wc.state_of("pap", {}, NOW) == "unknown"


def test_the_eligible_tests_follow_the_age():
    assert wc.eligible_tests(45) == ["mammography", "pap"]
    assert wc.eligible_tests(66) == ["mammography", "bone_density"]
    assert wc.eligible_tests(80) == ["bone_density"]


def test_a_confirmed_imaging_report_is_the_newest_source(w):
    w.facts[("medical", "imaging_reports")] = "mammography [2025-03-02]: BI-RADS 1؛ bone_density [2020-01-05]"
    w.facts[("medical", "screening_history")] = "mammography 2022; pap 2024"
    hist = wc.history(_Db(), 1)
    assert hist == {"mammography": "2025", "pap": "2024", "bone_density": "2020"}
    w.facts[("medical", "screening_history")] = "mammography 2026"
    assert wc.history(_Db(), 1)["mammography"] == "2026"  # what she said later wins over an older printed date


# ---- one cluster question, every part of the answer read ---------------------------------------------------------------------------------------------
def test_the_breast_brief_asks_the_screening_date_once_and_reads_the_answer(w):
    first = say("ماموگرافی را هر چند وقت باید انجام داد؟")
    assert fa("womens.ask.screening", tests=fa("womens.test.mammography")) in first and w.draft["await"] == "screening"
    reply = say("دو سال پیش")
    assert fa("womens.recorded") in reply and w.facts[("medical", "screening_history")] == "mammography 2024"
    assert fa("womens.status.due", test=fa("womens.test.mammography"), year="2024") in reply  # 24 months since mid-2024 = due
    assert fa("womens.offer.remind", test=fa("womens.test.mammography")) in reply and w.draft["await"] == "remind"


def test_the_overview_asks_one_question_for_everything_unknown_and_never_asks_a_known_test(w):
    w.facts[("medical", "screening_history")] = "mammography 2026"
    reply = say("چکاپ زنان بالای ۴۰ سال چیست؟")
    assert fa("womens.ask.screening", tests=fa("womens.test.pap")) in reply and w.draft["asked"] == ["pap"]
    assert fa("womens.status.ok", test=fa("womens.test.mammography"), year="2026") in reply


@pytest.mark.parametrize("answer, want", [
    ("ماموگرافی دو سال پیش، پاپ اسمیر هرگز", {"mammography": "2024", "pap": "never"}),
    ("پاپ اسمیر سال ۱۴۰۳ و ماموگرافی پارسال", {"pap": "2024", "mammography": "2025"}),
    ("سه سال پیش، هرگز", {"mammography": "2023", "pap": "never"}),
    ("2 years ago, never", {"mammography": "2024", "pap": "never"}),
    ("mammography last year and pap smear 2022", {"mammography": "2025", "pap": "2022"}),
    ("منذ سنتين، لم أجرِ مسحة", {"mammography": "2024", "pap": "never"}),
    ("یادم نیست", {"mammography": "unsure"}),
])
def test_the_answer_is_read_by_meaning(answer, want):
    asked = ["mammography", "pap"] if len(want) == 2 else ["mammography"]
    assert wc.parse_history(answer, asked, NOW) == want


@pytest.mark.parametrize("answer", ["نمی‌خواهم بگویم", "ممنون", "hello", "چرا می‌پرسی؟"])
def test_an_answer_without_a_time_records_nothing(w, answer):
    w.draft = {"await": "screening", "asked": ["mammography"], "topic": "breast", "at": "now"}
    assert say(answer) is None and ("medical", "screening_history") not in w.facts and not w.draft


def test_a_year_of_the_jalali_calendar_becomes_the_gregorian_year():
    assert wc.parse_history("سال ۱۴۰۳", ["pap"], NOW) == {"pap": "2024"}


# ---- the reminder: only after «yes» --------------------------------------------------------------------------------------------------------------------
def test_the_reminder_is_created_only_when_she_accepts(w):
    w.draft = {"await": "remind", "test": "mammography", "at": "now"}
    assert say("بله") == fa("womens.remind.done", day="2026-12-17") and len(w.events) == 1
    ev = w.events[0]
    assert ev.title == fa("womens.remind.title", test=fa("womens.test.mammography")) and ev.event_type == "care_followup" and ev.reminder_enabled and ev.source == "conversation"
    assert (ev.starts_at.hour, ev.starts_at.minute) == (9, 0) and not w.draft


@pytest.mark.parametrize("answer", ["نه", "لازم نیست", "no thanks"])
def test_a_refusal_creates_nothing(w, answer):
    w.draft = {"await": "remind", "test": "pap", "at": "now"}
    assert say(answer) == fa("womens.remind.no") and not w.events and not w.draft


def test_an_unrelated_message_drops_the_offer_and_is_left_to_the_chat(w):
    w.draft = {"await": "remind", "test": "pap", "at": "now"}
    assert say("امروز هوا خوب است") is None and not w.events and not w.draft


# ---- copy ----------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", LANGS)
def test_no_drug_or_hormone_advice_in_the_briefs(lang):
    for topic in ("menopause", "bone", "breast", "cervical", "pelvic", "overview"):
        text = sedi_copy.t(f"womens.brief.{topic}", lang).lower()
        for banned in ("mg", "میلی‌گرم", "ملغ", "قرص", "tablet", "hrt", "هورمون درمانی", "hormone therapy", "العلاج بالهرمونات"):
            assert banned not in text, (topic, lang, banned)


# ---- Codex P1, PR 287: every key this route writes is in the memory contract (the fakes above would hide a rejected write) ---------------------------------------
def test_every_fact_key_the_route_writes_is_allowed_by_the_memory_contract():
    from backend.app.services.memory.memory_contract import ALLOWED_KEYS

    assert wc.DRAFT_KEY in ALLOWED_KEYS[wc.DRAFT_DOMAIN]
    assert wc.HISTORY_KEY in ALLOWED_KEYS[wc.HISTORY_DOMAIN]
    assert "imaging_reports" in ALLOWED_KEYS["medical"]  # the D1 source the state reads
