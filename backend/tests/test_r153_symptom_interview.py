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


def test_first_turn_asks_at_most_two_essential_slots_and_the_emergency_line_once(store):
    hint = si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)
    assert "Ask now ONLY" in hint and "this once" in hint
    ask_part = hint.split("Ask now ONLY:")[1].split(". Exactly")[0]
    assert ask_part.count("«") == 2  # two grouped questions (severity + onset), not the old four-question checklist
    assert store["symptom_draft"]["asked"] == ["severity", "onset"] and store["symptom_draft"]["warned"] is True
    # next turn: the emergency signs are not listed again
    hint2 = si.hint_for_turn(_Db(), 1, "۷", complaint=False, now=NOW + timedelta(minutes=1))
    assert "ALREADY said earlier" in hint2


def test_a_short_reply_is_bound_to_the_slot_that_was_asked(store):
    si.hint_for_turn(_Db(), 1, "قلبم درد می‌کند", complaint=True, now=NOW)
    h = si.hint_for_turn(_Db(), 1, "۷", complaint=False, now=NOW + timedelta(minutes=1))
    assert store["symptom_draft"]["answers"]["severity"] == "7/10"
    assert "severity=7/10" in h and "since when" in h  # onset is still asked, severity never again


def test_the_pilot_loop_every_question_once_then_the_picture(store):
    turns = ["قلبم درد می‌کند", "۷", "از دیروز", "مداوم است", "تنگی نفس ندارم ولی عرق می‌کنم"]
    hints = [si.hint_for_turn(_Db(), 1, t, complaint=(i == 0), now=NOW + timedelta(minutes=i)) for i, t in enumerate(turns)]
    asked_log = [tuple(store["symptom_draft"]["asked"])]
    assert "You now know enough" in hints[-1] and "Do NOT ask more interview questions" in hints[-1]
    # no slot was ever asked twice across the turns
    seen = []
    for h in hints[:-1]:
        for slot, intent in si.INTENT.items():
            if f"«{intent}»" in h.split("Ask now ONLY:")[1].split(". Exactly")[0]:
                seen.append(slot)
    assert all(seen.count(k) <= si.MAX_TRIES for k in seen)  # never more than twice, and an answered slot is never asked again
    assert seen.count("severity") == 1  # answered in turn 2
    assert store["symptom_draft"]["asked"] == []


def test_enough_hint_gives_picture_steps_and_one_specialist_offer(store):
    for i, t in enumerate(["درد دارم شدتش ۵ از ۱۰ است از دیروز و مداوم و تنگی نفس ندارم"]):
        h = si.hint_for_turn(_Db(), 1, t, complaint=True, now=NOW)
    assert "NON-DRUG" in h and "specialist" in h and "emergency now" in h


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
    assert "R-153 2c" in out and "Ask now ONLY" in out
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
