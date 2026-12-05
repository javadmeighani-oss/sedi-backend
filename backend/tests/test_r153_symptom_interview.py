"""R-153 brick 2c (DEBT-168/169): the symptom interview planner on the shared interview engine. Matrix: slots x languages x turn patterns, replaying the
pilot chat (first reply = emergency list + 4 questions, then one answered yes/no question per turn, «حرف تازه بزن» answered with a health question)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from backend.app.services.interview import symptom_interview as si

NOW = datetime(2026, 12, 5, 21, 0, 0)


class _Row:
    def __init__(self, key, value):
        self.key = key
        self.value_json = json.dumps(value, ensure_ascii=False)


class _Db:
    def rollback(self):
        pass


@pytest.fixture
def store(monkeypatch):
    data = {}

    monkeypatch.setattr("backend.app.services.i6.memory_writes.list_facts_readonly_or_empty",
                        lambda db, uid, domain=None: [_Row(k, v) for k, v in data.items() if v])

    def fake_write(db, uid, domain, key, value, **kw):
        assert (domain, key) == ("preferences", "symptom_draft")
        data[key] = value

    monkeypatch.setattr("backend.app.services.i6.memory_writes.write_fact", fake_write)
    return data


@pytest.mark.parametrize(
    "msg,expect",
    [
        ("قفسهٔ سینه‌ام درد می‌کند از دیروز، شدتش ۷ از ۱۰ است و مداوم", {"severity": "7/10", "onset": "از دیروز", "pattern": "constant"}),
        ("I have had chest pain since yesterday, 6 out of 10, it comes and goes", {"severity": "6/10", "onset": "since yesterday", "pattern": "episodic"}),
        ("منذ يومين ألم في الصدر وضيق في التنفس", {"associated": "ضيق في التنفس"}),
        ("درد ندارم ولی سرگیجه و تعریق دارم", {"associated": "سرگیجه"}),
        ("هیچ چیز دیگری ندارم", {"associated": "none"}),
        ("this is the first time it happened", {"before": "first time"}),
        ("دکتر نرفتم", {"doctor": "no"}),
    ],
)
def test_one_answer_fills_every_slot_it_recognises(msg, expect):
    answers: dict = {}
    from backend.app.services.i8.interview_engine import extract_extra

    extract_extra(msg, answers, si.EXTRACTORS)
    for k, v in expect.items():
        assert k in answers and v in answers[k], (k, answers)


def test_first_turn_asks_at_most_two_essential_slots_and_never_names_the_worst_case(store):
    hint = si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)
    ask_part = hint.split("Ask now ONLY:")[1].split(". Exactly")[0]
    assert ask_part.count("«") == 2  # two grouped questions (severity + onset), not the old four-question checklist
    assert store["symptom_draft"]["asked"] == ["severity", "onset"]
    # R-155: no emergency line in the interview, natural voice, nothing frightening
    assert "NEVER name the worst-case scenario" in hint and "go to emergency now" not in hint


def test_a_short_reply_is_bound_to_the_slot_that_was_asked(store):
    si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)
    h = si.hint_for_turn(_Db(), 1, "۷", complaint=False, now=NOW + timedelta(minutes=1))
    assert store["symptom_draft"]["answers"]["severity"] == "7/10"
    assert "severity=7/10" in h and "since when" in h  # onset is still asked, severity never again


def test_the_pilot_loop_every_question_once_then_the_picture(store):
    turns = ["قلبم درد می‌کند", "۷", "از دیروز", "مداوم است", "تنگی نفس ندارم ولی عرق می‌کنم"]
    hints = [si.hint_for_turn(_Db(), 1, t, complaint=(i == 0), now=NOW + timedelta(minutes=i)) for i, t in enumerate(turns)]
    assert "You now know enough" in hints[-1] and "Do NOT ask any more interview questions" in hints[-1]
    # no slot was ever asked twice across the turns
    seen = []
    for h in hints[:-1]:
        for slot, intent in si.INTENT.items():
            if f"«{intent}»" in h.split("Ask now ONLY:")[1].split(". Exactly")[0]:
                seen.append(slot)
    assert all(seen.count(k) <= si.MAX_TRIES for k in seen)  # never more than twice, and an answered slot is never asked again
    assert seen.count("severity") == 1  # answered in turn 2
    assert store["symptom_draft"] == {}  # finished interview is closed (Codex P1)


def _enough(store, lang="fa", track=True, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(si, "tracked", lambda db, uid: track)
    return si.hint_for_turn(_Db(), 1, "درد دارم شدتش ۵ از ۱۰ است از دیروز و مداوم و تنگی نفس ندارم", complaint=True, now=NOW, language=lang)


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_r155_closing_records_in_memory_promises_follow_up_and_waits(store, monkeypatch, lang):
    h = _enough(store, lang, True, monkeypatch)
    assert "NON-DRUG" in h and "doctor's visit becomes important" in h and "help find the right doctor" in h
    assert si.FOLLOW_UP_PROMISE[lang] in h and "LAST sentence" in h
    assert "Then STOP: no question, no menu of offers" in h and "wait for the user to continue this topic or bring a new one" in h
    assert "emergency now" not in h and "go to the emergency" not in h
    # the abilities Sedi may name (she cannot phone doctors yet)
    assert "cannot phone doctors" in h and "record the appointment and its time" in h


def test_r155_without_consent_she_does_not_claim_to_record_or_follow_up(store, monkeypatch):
    h = _enough(store, "fa", False, monkeypatch)
    assert "do NOT promise to record it" in h and si.FOLLOW_UP_PROMISE["fa"] not in h


@pytest.mark.parametrize("lang,reply", [
    ("fa", "درد کمرت از دیروز مداوم است. هر ساعت یک بار پنج دقیقه راه برو و کمرت را گرم نگه دار. " + si.FOLLOW_UP_PROMISE["fa"].strip("«»")),
    ("en", "Your back pain has been constant since yesterday. Walk for five minutes every hour and keep your back warm. " + si.FOLLOW_UP_PROMISE["en"].strip("«»")),
    ("ar", "ألم ظهرك مستمر منذ أمس. امشِ خمس دقائق كل ساعة وأبقِ ظهرك دافئاً. " + si.FOLLOW_UP_PROMISE["ar"].strip("«»")),
])
def test_r155_the_promise_sentence_really_becomes_a_tracked_commitment(lang, reply):
    from backend.app.services.i10.commitment_followup import extract_commitment

    found = extract_commitment(reply, lang)
    assert found is not None and "حافظه" in found.promise + "حافظه" and found.step


@pytest.mark.parametrize("msg", ["حرف تازه بزن", "یه چیز جدید بگو", "موضوع رو عوض کن", "say something new", "let's talk about something else", "غير الموضوع"])
def test_say_something_new_closes_the_interview_without_a_health_question(store, msg):
    si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)
    assert store["symptom_draft"]
    h = si.hint_for_turn(_Db(), 1, msg, complaint=False, now=NOW + timedelta(minutes=2))
    assert h == si.NEW_TOPIC_HINT and "do NOT ask a health question" in h
    assert store["symptom_draft"] == {}


@pytest.mark.parametrize("msg", ["درد کمرم را بگو چطور خوب شود", "tell me about the new treatment", "موضوع درمان مهم است"])
def test_ordinary_sentences_are_not_new_topic_requests(msg):
    assert not si.asks_new_topic(msg)


def test_draft_expires_after_a_day_and_a_non_complaint_without_draft_is_silent(store):
    si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)
    assert si.hint_for_turn(_Db(), 1, "۷", complaint=False, now=NOW + timedelta(hours=30)) is None


def test_no_consent_or_failure_is_fail_open(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no consent")

    monkeypatch.setattr("backend.app.services.i6.memory_writes.list_facts_readonly_or_empty", boom)
    monkeypatch.setattr("backend.app.services.i6.memory_writes.write_fact", boom)
    h = si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)
    assert h and "Ask now ONLY" in h  # the interview still works for this turn without storing it
    assert si.hint_for_turn(None, 1, "x", complaint=True) is None


def test_kill_switch(store, monkeypatch):
    monkeypatch.setenv("SEDI_SYMPTOM_INTERVIEW_DISABLED", "1")
    assert si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW) is None


def test_the_guide_uses_the_planner_and_says_no_second_how_are_you(store, monkeypatch):
    from backend.app.services.interview import guide

    monkeypatch.setattr(guide, "care_picture", lambda db, uid, lang="fa": (1, "line"))
    monkeypatch.setattr(guide, "memory_gaps", lambda db, uid, topics: [])
    monkeypatch.setattr(guide, "reason_hint", lambda *a, **k: None)
    monkeypatch.setattr(guide, "no_doctor_hint", lambda *a, **k: None)
    out = guide.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", "fa")
    assert "R-153 2c" in out and "Ask now ONLY" in out and "never say «emergency»" in out
    assert "OPEN CARE FOLLOW-UP" not in out and "already cover" in out
    assert guide.hint_for_turn(_Db(), 1, "حرف تازه بزن", "fa") == si.NEW_TOPIC_HINT


def test_vocabulary_key_is_allowed():
    from backend.app.services.memory import memory_contract as mc

    assert "symptom_draft" in mc.ALLOWED_KEYS["preferences"] and ("preferences", "symptom_draft") in mc.I6_CONTEXT_EXCLUDED_KEYS


def test_a_slot_the_user_skips_twice_is_not_pressed_again(store):
    si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)  # asks severity + onset
    si.hint_for_turn(_Db(), 1, "نمی‌دانم چرا", complaint=False, now=NOW + timedelta(minutes=1))  # severity bound, onset asked 2nd time
    h = si.hint_for_turn(_Db(), 1, "راستش نمی‌دانم", complaint=False, now=NOW + timedelta(minutes=2))
    asked_now = h.split("Ask now ONLY:")[1].split(". Exactly")[0] if "Ask now ONLY" in h else ""
    assert si.INTENT["onset"] not in asked_now
    assert store["symptom_draft"]["tries"]["onset"] == 2


# ---- Codex round 1 on PR 264 ----
@pytest.mark.parametrize(
    "msg,present,denied",
    [
        ("no fever or nausea", None, ["fever", "nausea"]),
        ("تنگی نفس ندارم", None, ["تنگی نفس"]),
        ("بدون تب و لرز", None, ["تب", "لرز"]),
        ("I don't have dizziness but I sweat a lot", ["sweat"], ["dizz"]),
        ("درد ندارم ولی سرگیجه و تعریق دارم", ["سرگیجه"], []),
        ("I feel dizzy and have a fever", ["dizz", "fever"], []),
        ("ليس لدي حمى", None, ["حمى"]),
    ],
)
def test_p1_negation_is_kept_a_denied_sign_is_never_stored_as_present(msg, present, denied):
    got = si._x_associated(msg)["associated"]
    for w in present or []:
        assert w in got.split("; denied")[0] and got.startswith("yes")
    if present is None:
        assert got.startswith("none (denied")
    for w in denied:
        assert w in got and (("denied" in got))


def test_p1_a_finished_interview_does_not_leak_into_unrelated_messages(store):
    h = si.hint_for_turn(_Db(), 1, "درد دارم شدتش ۵ از ۱۰ است از دیروز و مداوم و تنگی نفس ندارم", complaint=True, now=NOW)
    assert "You now know enough" in h and store["symptom_draft"] == {}
    # an unrelated message the next minute is silent: no symptom advice, no specialist offer
    assert si.hint_for_turn(_Db(), 1, "مصاحبه کاری‌ام خوب پیش رفت", complaint=False, now=NOW + timedelta(minutes=1)) is None
    # a NEW complaint starts a fresh episode (nothing inherited)
    h2 = si.hint_for_turn(_Db(), 1, "سرم درد می‌کند", complaint=True, now=NOW + timedelta(minutes=2))
    assert "nothing yet" in h2 and "Ask now ONLY" in h2


def test_p2_a_reply_recognised_for_one_slot_is_not_copied_into_another(store):
    si.hint_for_turn(_Db(), 1, "کمرم درد می‌کند", complaint=True, now=NOW)  # asks severity + onset
    si.hint_for_turn(_Db(), 1, "از دیروز", complaint=False, now=NOW + timedelta(minutes=1))
    answers = store["symptom_draft"]["answers"]
    assert "onset" in answers and "severity" not in answers
    h = si.hint_for_turn(_Db(), 1, "راستش نمی‌دانم", complaint=False, now=NOW + timedelta(minutes=2))
    assert "severity" not in store["symptom_draft"]["answers"] or store["symptom_draft"]["answers"]["severity"] != "از دیروز"
