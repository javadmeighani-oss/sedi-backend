"""R-133 P3b (Javad 2026-12-04, am.7): the «حساب امروز» push - notification, Lifestyle icon and chat are ONE connected system. The push is lock-screen safe (no calorie figure), goes
through the one I10 intake, never reaches a withheld user, adapts its time after dislikes and the chat opened from it states today's numbers and asks ONE question."""
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from backend.app import sedi_copy
from backend.app.services import notification_openers as no
from backend.app.services.i10 import today_account_notifier as tn
from backend.app.services.i8 import today as td

TZ = ZoneInfo("Asia/Tehran")


def at(hh, mm=0):
    return datetime(2026, 12, 4, hh, mm, tzinfo=TZ)


def state(*, energy="ok", burn_left=150, eaten=None, done=None, low=2000, high=2200):
    return {"energy": {"state": energy, "low": low, "high": high, "guard": ["ed"] if energy == "withheld" else []},
            "account": {"burn": {"left_kcal": burn_left, "done_kcal": done}, "intake": {"eaten_kcal": eaten}}}


# --- the decision ------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("when, expected", [(at(8, 59), None), (at(9, 0), "morning"), (at(11, 59), "morning"), (at(12, 1), None), (at(19, 29), None), (at(19, 30), "evening"), (at(22, 29), "evening"), (at(22, 31), None)])
def test_the_windows(when, expected):
    assert tn.decide(when, state(), sent_today=set()) == expected


def test_a_kind_is_sent_once_a_day():
    assert tn.decide(at(9, 30), state(), sent_today={"morning"}) is None
    assert tn.decide(at(20), state(), sent_today={"morning"}) == "evening"
    assert tn.decide(at(20), state(), sent_today={"evening"}) is None


def test_after_dislikes_the_time_shifts_never_stops():
    assert tn.decide(at(9, 30), state(), sent_today=set(), shifted=True) is None
    assert tn.decide(at(10, 30), state(), sent_today=set(), shifted=True) == "morning"
    assert tn.decide(at(18, 30), state(), sent_today=set(), shifted=True) == "evening"


@pytest.mark.parametrize("st", [state(energy="withheld"), state(energy="needs", burn_left=None), {}])
def test_nothing_for_a_withheld_or_unknown_account(st):
    for h in (9, 20):
        assert tn.decide(at(h, 30), st, sent_today=set()) is None


def test_a_range_without_exercise_still_speaks_and_exercise_alone_does_too():
    assert tn.decide(at(9, 30), state(burn_left=None), sent_today=set()) == "morning"
    assert tn.decide(at(9, 30), state(energy="needs", burn_left=200), sent_today=set()) == "morning"


def test_the_morning_push_is_skipped_when_the_user_already_told_sedi_something():
    assert tn.decide(at(9, 30), state(eaten=400), sent_today=set()) is None
    assert tn.decide(at(9, 30), state(done=120), sent_today=set()) is None


def test_the_evening_push_needs_something_still_open():
    assert tn.decide(at(20), state(burn_left=None, eaten=1800), sent_today=set()) is None
    assert tn.decide(at(20), state(burn_left=None, eaten=None), sent_today=set()) == "evening"  # nothing eaten reported
    assert tn.decide(at(20), state(burn_left=120, eaten=1800), sent_today=set()) == "evening"  # exercise still due


# --- the words ------------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
@pytest.mark.parametrize("kind", ["morning", "evening"])
def test_the_lock_screen_carries_no_calorie_figure(lang, kind):
    title, body = tn.build_text(kind, lang)
    assert title and body and not re.search(r"[\d۰-۹٠-٩]", title + body) and not re.search(r"(?:kcal|کیلوکالری|سعر)", title + body, re.I)


def test_the_payload_is_the_one_i10_family_with_a_stable_template():
    p = tn._payload(7, "morning", "fa", "k")
    assert p.template_key == "today_account_morning" and p.metadata["alert_code"] == tn.ALERT_CODE and p.dedupe_key == "k"
    assert tn._payload(7, "evening", "en", "k").template_key == "today_account_evening"


# --- the chat opened from it -----------------------------------------------------------------------------------------------------------------------
def _notification(kind):
    return SimpleNamespace(template_key=f"today_account_{kind}", semantic_family="EXERCISE_PLAN_FOLLOW_UP", context_json="{}", source_id=None)


@pytest.fixture()
def opened(monkeypatch):
    holder = {"state": state()}
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: holder["state"])
    return holder


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_morning_opener_states_the_numbers_and_asks_one_question(opened, lang):
    out = tn.opener(None, 7, _notification("morning"), lang)
    assert "2000" in out and "2200" in out and "150" in out
    assert out.count("؟") + out.count("?") == 1


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_evening_opener_asks_what_is_missing(opened, lang):
    out = tn.opener(None, 7, _notification("evening"), lang)
    assert out == sedi_copy.t("today.notify.opener.evening_meals", lang)
    opened["state"] = state(eaten=1500, burn_left=120)
    assert tn.opener(None, 7, _notification("evening"), lang) == sedi_copy.t("today.notify.opener.evening_burn", lang, burn=120)


def test_other_openers_variants(opened):
    opened["state"] = state(burn_left=None)
    assert tn.opener(None, 7, _notification("morning"), "en") == sedi_copy.t("today.notify.opener.morning_intake", "en", low=2000, high=2200)
    opened["state"] = state(energy="needs", burn_left=200)
    assert tn.opener(None, 7, _notification("morning"), "en") == sedi_copy.t("today.notify.opener.burn_only", "en", burn=200)


def test_a_withheld_account_keeps_the_generic_opener(opened):
    opened["state"] = state(energy="withheld")
    assert tn.opener(None, 7, _notification("morning"), "fa") is None


def test_the_family_opener_routes_to_it_before_the_plan_families(opened):
    user = SimpleNamespace(id=7, preferred_language="fa")
    out = no.family_opener(None, user, _notification("morning"), language="fa", name=None)
    assert out and "2000" in out  # not the «plan_exercise» generic text
    assert no._key_for(_notification("evening")) == "today_evening"


# --- the tick ---------------------------------------------------------------------------------------------------------------------------------------
class _Q:
    def __init__(self, row):
        self.row = row

    def filter(self, *a, **k):
        return self

    def first(self):
        return self.row


class FakeDB:
    def query(self, *a, **k):
        return _Q(("fa",))

    def rollback(self):
        pass


@pytest.fixture()
def tick(monkeypatch):
    sent, calls = [], {}
    when = datetime(2026, 12, 4, 6, 30, tzinfo=timezone.utc)  # 10:00 in Tehran (UTC+3:30)
    import backend.app.services.i10.plan_progress as pp
    import backend.app.services.i8.local_day as ld

    monkeypatch.setattr(tn, "_recent_user_ids", lambda db, since, limit, **kw: [7, 8])
    monkeypatch.setattr(tn, "_sent_kinds", lambda db, uid, midnight: set())
    monkeypatch.setattr(ld, "local_today_for_user", lambda db, uid, now_utc=None: ("Asia/Tehran", when.astimezone(TZ).date()))
    monkeypatch.setattr(pp, "feedback_state", lambda db, uid, now: {"shift_time": False})
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: calls.setdefault("states", {}).get(uid, state()))
    monkeypatch.setattr(tn, "enqueue_self_scheduler_notification", lambda db, **kw: sent.append(kw) or SimpleNamespace(id=1))
    return SimpleNamespace(sent=sent, calls=calls, when=when)


def test_the_flag_is_off_by_default(monkeypatch, tick):
    monkeypatch.delenv("SEDI_I8_TODAY_NOTIFY_ENABLED", raising=False)
    assert tn.process_today_account(FakeDB(), now_utc=tick.when) == 0 and tick.sent == []


def test_the_tick_enqueues_through_the_one_intake(tick):
    n = tn.process_today_account(FakeDB(), now_utc=tick.when, force=True)
    assert n == 2 and len(tick.sent) == 2
    kw = tick.sent[0]
    assert kw["semantic_family"].value == "EXERCISE_PLAN_FOLLOW_UP" and kw["candidate_key"].startswith("i10:self:today_account:7:morning:2026-12-04")
    assert kw["payload"].template_key == "today_account_morning" and kw["source_type"] == "i8_today_account"


def test_a_withheld_user_gets_nothing_and_one_failure_does_not_stop_the_others(tick, monkeypatch):
    tick.calls["states"] = {7: state(energy="withheld")}
    assert tn.process_today_account(FakeDB(), now_utc=tick.when, force=True) == 1
    assert [k["payload"].user_id for k in tick.sent] == [8]
    tick.sent.clear()
    boom = {"n": 0}

    def flaky(db, uid, lang="fa", **kw):
        boom["n"] += 1
        if uid == 7:
            raise RuntimeError("db down")
        return state()

    monkeypatch.setattr(td, "today_state", flaky)
    assert tn.process_today_account(FakeDB(), now_utc=tick.when, force=True) == 1


def test_the_scan_tick_calls_it_behind_the_flag():
    import inspect

    from backend.app.services.i8 import schedule_scan

    src = inspect.getsource(schedule_scan)
    assert "today_notify_enabled()" in src and "process_today_account(db)" in src


# --- Codex round 1 (PR 252) ---------------------------------------------------------------------------------------------------------------------------
def test_an_activity_report_without_minutes_also_silences_the_morning_push():
    st = state()
    st["today"] = {"reports": 1}
    assert tn.decide(at(9, 30), st, sent_today=set()) is None
    assert tn.decide(at(9, 30), state(), sent_today=set()) == "morning"


class _IdQ:
    def __init__(self, ids):
        self.ids = ids

    def filter(self, *a, **k):
        return self

    def distinct(self):
        return self

    def order_by(self, *a, **k):
        return self

    def all(self):
        return [(i,) for i in self.ids]


class _IdDb:
    def __init__(self, ids):
        self.ids = ids

    def query(self, *a, **k):
        return _IdQ(self.ids)


def test_the_scan_window_rotates_so_every_active_user_is_reached():
    ids = list(range(1, 11))
    since = datetime(2026, 11, 1)
    seen = set()
    for minute in range(10):
        got = tn._recent_user_ids(_IdDb(ids), since, 4, now_utc=datetime(2026, 12, 4, 9, minute, tzinfo=timezone.utc))
        assert len(got) == 4 and len(set(got)) == 4
        seen |= set(got)
    assert seen == set(ids)
    assert tn._recent_user_ids(_IdDb([3, 5]), since, 4) == [3, 5]
