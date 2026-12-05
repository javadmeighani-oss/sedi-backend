"""R-153 brick 2a: the condition ledger (stated / doctor_confirmed / document_supported), the one verification question with a
deterministic answer binding, document support and the known-diagnosis question guard. Matrix: fa / en / ar."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from backend.app.services.care_state import conditions as c
from backend.app.services.intelligence.grounding_guard import strip_known_diagnosis_questions

NOW = datetime(2026, 12, 5, 10, 0, 0)
ASKED = "خوشحالم که گفتی. آیا پزشک دیابت را تشخیص داده است؟"


class _Row:
    def __init__(self, key, value):
        self.key = key
        self.value_json = json.dumps(value, ensure_ascii=False)


class _Db:
    def rollback(self):
        pass


@pytest.fixture
def store(monkeypatch):
    data = {"health_concerns": ["دیابت", "فشار خون"]}

    def fake_list(db, uid, domain=None):
        return [_Row(k, v) for k, v in data.items()]

    def fake_write(db, uid, domain, key, value, **kw):
        assert domain == "medical" and kw.get("sensitivity_class") == "high"
        data[key] = value

    monkeypatch.setattr("backend.app.services.i6.memory_writes.list_facts_readonly_or_empty", fake_list)
    monkeypatch.setattr("backend.app.services.i6.memory_writes.write_fact", fake_write)
    return data


@pytest.mark.parametrize(
    "msg,expected",
    [
        ("بله", True), ("آره دکتر گفته", True), ("دکتر تشخیص داده", True), ("yes", True), ("my doctor diagnosed it", True), ("نعم", True),
        ("نه", False), ("نخیر خودم حدس زدم", False), ("no", False), ("not yet", False), ("لا", False), ("دکتر نگفته", False),
        ("امروز هوا خوب است و می‌خواهم درباره رژیم غذایی صحبت کنم لطفاً", None), ("", None), ("سلام", None),
    ],
)
def test_classify_answer_matrix(msg, expected):
    assert c.classify_answer(msg) is expected


def test_load_marks_everything_stated_first(store):
    out = c.load(_Db(), 1)
    assert [(x.name, x.status) for x in out] == [("دیابت", "stated"), ("فشار خون", "stated")]
    assert not any(x.confirmed for x in out)


def test_hint_asks_once_then_binds_the_answer(store):
    hint, known = c.turn_hint(_Db(), 1, "سلام", "fa", NOW)
    assert known == ("دیابت", "فشار خون")
    assert "[ASK_ONCE]" in hint and "دیابت" in hint and "NOT confirmed" in hint
    # second turn the same day: no second question (daily cap)
    hint2, _ = c.turn_hint(_Db(), 1, "خوبم", "fa", NOW + timedelta(hours=2))
    assert "[ASK_ONCE]" not in hint2
    # the short answer is bound to the condition asked about
    hint3, _ = c.turn_hint(_Db(), 1, "بله دکتر گفته", "fa", NOW + timedelta(hours=3), last_assistant=ASKED)
    assert "Confirmed" in hint3 and "دیابت" in hint3.split("Confirmed")[1].split("Stated")[0]
    assert {x.name: x.status for x in c.load(_Db(), 1)}["دیابت"] == "doctor_confirmed"


def test_negative_answer_declines_for_two_weeks_without_confirming(store):
    c.turn_hint(_Db(), 1, "سلام", "fa", NOW)
    c.turn_hint(_Db(), 1, "نه خودم حدس زدم", "fa", NOW + timedelta(hours=1), last_assistant=ASKED)
    assert not any(x.confirmed for x in c.load(_Db(), 1))
    # a day later the second condition is asked, the declined one is not
    hint, _ = c.turn_hint(_Db(), 1, "سلام", "fa", NOW + timedelta(days=1, hours=2))
    assert "فشار خون" in hint.split("[ASK_ONCE]")[1] and "دیابت" not in hint.split("[ASK_ONCE]")[1]


def test_answer_after_the_window_is_not_bound(store):
    c.turn_hint(_Db(), 1, "سلام", "fa", NOW)
    assert c.apply_answer(_Db(), 1, "بله", NOW + timedelta(hours=60), ASKED) is None
    assert not any(x.confirmed for x in c.load(_Db(), 1))


def test_an_answer_without_a_pending_question_is_ignored(store):
    assert c.apply_answer(_Db(), 1, "بله", NOW) is None


FLAGS = [{"name": "HbA1c", "flag": "high"}, {"name": "Hemoglobin", "flag": "low"}]


def test_document_support_confirms_only_a_fitting_marker(store):
    store["health_concerns"] = ["diabetes", "high blood pressure", "کم‌خونی"]
    changed = c.document_support(_Db(), 1, FLAGS, NOW)
    assert set(changed) == {"diabetes", "کم‌خونی"}
    status = {x.name: x.status for x in c.load(_Db(), 1)}
    assert status["diabetes"] == "document_supported" and status["high blood pressure"] == "stated"


def test_document_support_wrong_direction_or_marker_does_nothing(store):
    store["health_concerns"] = ["diabetes"]
    assert c.document_support(_Db(), 1, [{"name": "HbA1c", "flag": "low"}], NOW) == []
    assert c.document_support(_Db(), 1, [{"name": "ALT", "flag": "high"}], NOW) == []
    assert c.document_support(_Db(), 1, [], NOW) == []


def test_no_consent_or_failure_is_fail_open(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no consent")

    monkeypatch.setattr("backend.app.services.i6.memory_writes.list_facts_readonly_or_empty", boom)
    assert c.load(_Db(), 1) == ()
    assert c.turn_hint(_Db(), 1, "بله", "fa", NOW) == ("", ())
    assert c.document_support(_Db(), 1, FLAGS, NOW) == []


def test_kill_switch(store, monkeypatch):
    monkeypatch.setenv("SEDI_CONDITION_LEDGER_DISABLED", "1")
    assert c.load(_Db(), 1) == ()
    assert c.turn_hint(_Db(), 1, "سلام", "fa", NOW) == ("", ())


def test_vocabulary_key_is_allowed_in_the_memory_contract():
    from backend.app.services.memory import memory_contract as mc

    assert "condition_verification" in mc.ALLOWED_KEYS["medical"]
    assert mc.KEY_OWNERSHIP_OVERRIDES[("medical", "condition_verification")] == mc.CANONICAL_I6


def test_care_state_carries_conditions(store):
    from backend.app.services.care_state import state as cs

    assert cs._conditions(_Db(), 1) == (("دیابت", "stated"), ("فشار خون", "stated"))


@pytest.mark.parametrize(
    "reply,gone,kept",
    [
        ("خوشحالم که گفتی. چه بیماری‌هایی داری؟ امشب زود بخواب.", "چه بیماری", "زود بخواب"),
        ("دکتر چه گفت؟ آب بیشتر بنوش.", "دکتر چه گفت", "آب بیشتر"),
        ("Thanks for telling me. What conditions do you have? Drink water.", "What conditions", "Drink water"),
        ("What did the doctor say about it? Rest tonight.", "What did the doctor", "Rest tonight"),
        ("ماذا قال الطبيب؟ اشرب الماء.", "ماذا قال", "اشرب"),
    ],
)
def test_open_diagnosis_question_is_removed_statements_stay(reply, gone, kept):
    out = strip_known_diagnosis_questions(reply)
    assert gone not in out and kept in out


def test_the_verification_question_and_other_questions_survive():
    v = "آیا پزشک دیابت را تشخیص داده است؟"
    assert strip_known_diagnosis_questions(v) == v
    mixed = "درد از کی شروع شد؟ آب بنوش."
    assert strip_known_diagnosis_questions(mixed) == mixed
    only = "چه بیماری‌هایی داری؟"
    assert strip_known_diagnosis_questions(only) == only  # never empties


# ---- Codex round 1 on PR 263 ----
def test_p1_an_unrelated_yes_does_not_confirm(store):
    c.turn_hint(_Db(), 1, "سلام", "fa", NOW)
    # the user moved on: Sedi's previous message is about exercise, not the verification question
    c.turn_hint(_Db(), 1, "yes please show me the workout", "en", NOW + timedelta(hours=1), last_assistant="Do you want a short workout for today?")
    assert not any(x.confirmed for x in c.load(_Db(), 1))
    # no previous assistant message at all -> never bound
    assert c.apply_answer(_Db(), 1, "بله", NOW + timedelta(hours=1), "") is None
    # a previous question about ANOTHER condition does not bind either
    assert c.apply_answer(_Db(), 1, "بله", NOW + timedelta(hours=1), "آیا پزشک آسم را تشخیص داده است؟") is None


@pytest.mark.parametrize(
    "msg",
    ["my doctor said I do not have diabetes", "the doctor said no", "doctor told me I don't have it", "دکتر گفته ندارم", "yes but I do not have it", "الطبيب قال ليس لدي"],
)
def test_p1_a_denial_is_never_a_confirmation(msg):
    assert c.classify_answer(msg) is not True


def test_p1_denial_in_chat_does_not_confirm_even_with_pending_question(store):
    c.turn_hint(_Db(), 1, "سلام", "fa", NOW)
    c.turn_hint(_Db(), 1, "my doctor said I do not have it", "en", NOW + timedelta(hours=1), last_assistant=ASKED)
    assert not any(x.confirmed for x in c.load(_Db(), 1))


def test_p2_deleting_the_document_revokes_its_support(store):
    store["health_concerns"] = ["diabetes", "کم‌خونی"]
    c.document_support(_Db(), 1, FLAGS, NOW)
    assert {x.name: x.status for x in c.load(_Db(), 1)} == {"diabetes": "document_supported", "کم‌خونی": "document_supported"}
    # the remaining documents still flag hemoglobin but not HbA1c
    changed = c.refresh_document_support(_Db(), 1, [{"name": "Hemoglobin", "flag": "low"}])
    assert changed == ["diabetes"]
    assert {x.name: x.status for x in c.load(_Db(), 1)} == {"diabetes": "stated", "کم‌خونی": "document_supported"}
    assert c.refresh_document_support(_Db(), 1, []) == ["کم‌خونی"]


def test_a_doctor_confirmed_status_is_never_downgraded_by_documents(store):
    store["health_concerns"] = ["diabetes"]
    c.turn_hint(_Db(), 1, "hi", "en", NOW)
    c.turn_hint(_Db(), 1, "yes the doctor diagnosed it", "en", NOW + timedelta(hours=1), last_assistant="Has a doctor diagnosed diabetes?")
    assert c.load(_Db(), 1)[0].status == "doctor_confirmed"
    c.document_support(_Db(), 1, FLAGS, NOW)
    assert c.load(_Db(), 1)[0].status == "doctor_confirmed"
    assert c.refresh_document_support(_Db(), 1, []) == []
    assert c.load(_Db(), 1)[0].status == "doctor_confirmed"
