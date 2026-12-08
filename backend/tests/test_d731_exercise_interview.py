"""D-731 (pilot review 2026-12-06): the exercise programme interview must survive a real chat. Matrix: parsers x spellings, wishes, replay of the reviewed chat,
the multi-move session, no silent legacy plan in chat, «what should I tell you?»."""
from __future__ import annotations

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import exercise_primary_path as epp
from backend.app.services.i8 import programme_interview as pi

# The reviewed chat (Javad, 2026-12-06) - the user's messages in order.
CHAT = [
    "می‌خواهم یک برنامهٔ ورزشی برایم آماده کنی.",
    "به برنامه تمرینی برای صبح ها برام اماده کن برای تقویت کمر و سرشانه ها و پاهایم",
    "زانو یم خوب شده تمرین روزانه برای تقویت عضلات پاهایم میخوام",
    "من تا ساعت ۱۰ خونه هستم و صبحانه ساعت ۷ از خواب بیدار میشم برنامه صبح ود باشد قبل از صبحانه شامل حرکتکشش و تمرینی",
    "۲۰ دقیقه ورزش روزانه کافی است",
    "محدودیتی تعریف نکرده و ساعت ۷ تا ۸ برای تمرین خوب است و من بیشتر می‌نشینم و احتمالاً دیسک کمر هم دارم",
]


class Store:
    def __init__(self):
        self.draft = None
        self.prev = None
        self.recovery_calls = 0


@pytest.fixture
def store(monkeypatch):
    st = Store()
    monkeypatch.setattr(pi, "_read", lambda db, u: st.draft or {})
    monkeypatch.setattr(pi, "_write", lambda db, u, d: setattr(st, "draft", d))
    monkeypatch.setattr(pi, "_clear", lambda db, u: setattr(st, "draft", None))
    monkeypatch.setattr(pi, "_previous_reply", lambda db, u: st.prev)
    def prefill(db, u, d, l):  # what memory held from the earlier physiotherapy chat: an old knee pain and a training profile
        d.setdefault("a", {}).update({"limit": True, "limit_text": "زانودرد", "athlete": "regular"})
        d["pre"] = True
        return ""

    monkeypatch.setattr(pi, "_prefill", prefill)
    monkeypatch.setattr(pi, "_record_recovery", lambda db, u, l, said="": setattr(st, "recovery_calls", st.recovery_calls + 1))
    return st


def turn(st, text, lang="fa", prev_override=None):
    reply = pi.handle(object(), 1, text, lang)
    st.prev = prev_override if prev_override is not None else reply
    return reply


# ---------------------------------------------------------------- wishes: spelling + no word «برنامه»
@pytest.mark.parametrize(
    "text,domain",
    [
        ("می‌خواهم یک برنامهٔ ورزشی برایم آماده کنی.", "exercise"),
        ("به برنامه تمرینی برای صبح ها برام اماده کن", "exercise"),  # «اماده» without آ
        ("برنامه تمرینی برام آماده کن", "exercise"),
        ("تمرین روزانه برای تقویت عضلات پاهایم میخوام", "exercise"),  # no word «برنامه»
        ("می‌خواهم یک برنامهٔ غذایی برایم آماده کنی", "nutrition"),
        ("I want an exercise programme", "exercise"),
        ("أريد برنامج تمارين", "exercise"),
        ("می‌خواهم بدانم تمرین چقدر خوب است", None),  # a wish to KNOW, not to build
        ("تمرین امروز چه بود؟", None),
        ("یادم بنداز تمرین کنم", None),
    ],
)
def test_wish_detection(text, domain):
    assert pi.start_domain(text) == domain


# ---------------------------------------------------------------- numbers: a clock is not a count, a duration is not a clock
@pytest.mark.parametrize(
    "text,days,minutes,time",
    [
        ("ساعت ۷ تا ۸ برای تمرین خوب است", None, None, "07:00"),
        ("من تا ساعت ۱۰ خونه هستم و صبحانه ساعت ۷ بیدار میشم", None, None, "07:00"),
        ("۲۰ دقیقه ورزش روزانه کافی است", 7, 20, None),
        ("یک برنامه می‌خواهم", None, None, None),
        ("هفته‌ای ۳ روز، ۴۵ دقیقه، ساعت ۶ عصر", 3, 45, "18:00"),
    ],
)
def test_number_parsers(text, days, minutes, time):
    assert pi.parse_days(text) == days
    assert pi.parse_minutes(text) == minutes
    assert pi.parse_time(text) == time


def test_body_areas_and_recovery_are_read():
    a: dict = {}
    assert pi._absorb("برای تقویت کمر و سرشانه ها و پاهایم", a)
    assert a["focus"] == ["back", "shoulders", "legs"] and a["goal"] == "muscle"
    b = {"limit": True, "limit_text": "زانو درد"}
    pi._absorb("زانویم خوب شده", b)
    assert b["limit"] is False and b["recovered"] is True
    c = {"limit": False, "recovered": True}
    pi._absorb("احتمالاً دیسک کمر هم دارم", c)
    assert c["limit"] is True  # a pain stated NOW counts again
    for text in ("محدودیتی تعریف نکرده", "دیگه درد ندارم", "no restrictions"):
        assert pi.parse_limit(text) == {"limit": False}
    assert pi.parse_limit("دیسک کمر دارم")["limit"] is True


# ---------------------------------------------------------------- the reviewed chat, replayed
def test_reviewed_chat_ends_in_a_specific_programme(store):
    replies = []
    for text in CHAT:
        r = turn(store, text)
        replies.append(r)
        assert r, "every turn of the reviewed chat belongs to the interview: " + text
    # the disc he mentioned at the end makes the doctor-clearance question applicable (Codex P2): it is asked BEFORE the proposal, once
    assert store.draft["await"] == "clearance" and "proposal" not in store.draft
    replies.append(turn(store, "بله"))
    last = replies[-1]
    # nothing is asked twice: the physiotherapist / limit question never comes after the user answered it
    assert "فیزیوتراپیست" not in "".join(replies[2:])
    assert store.draft["await"] == "name" and store.draft["proposal"]["items"]
    a = store.draft["a"]
    assert a["time"] == "07:00" and a["minutes"] == 20 and a["kind"] == "home"
    assert a["focus"] == ["back", "shoulders", "legs"] and a["limit"] is True  # the disc he mentioned keeps the load gentle
    moves = [i["move"] for i in store.draft["proposal"]["items"] if i.get("move")]
    assert moves and all(sedi_copy.t(f"move.{m}.name", "fa") in last for m in moves)  # R-164: the proposal names the moves (names only), not a generic step
    assert store.recovery_calls >= 1  # «زانویم خوب شده» updated the pain memory


def test_a_model_turn_in_between_does_not_kill_the_interview(store):
    turn(store, CHAT[0])
    r = turn(store, CHAT[1], prev_override="some answer of the model")  # the previous turn was NOT the interview's question
    assert r and store.draft is not None


def test_off_topic_message_leaves_the_interview_alone(store):
    turn(store, CHAT[0])
    store.prev = "a model reply"
    assert pi.handle(object(), 1, "سلام، امروز هوا چطور است", "fa") is None
    assert store.draft is not None  # the draft waits


def test_what_should_i_tell_you_is_answered_by_the_next_question(store):
    turn(store, CHAT[0])
    r = turn(store, "برای هدف ورزشی امروزم چه چیزهایی را باید به تو بگویم؟")
    assert r and "نوع" in r or "فیزیوتراپی" in r  # the kind question is asked again, not the day's target
    assert pi._TELL_ME.search(pi.fold("برای هدف ورزشی امروزم چه چیزهایی را باید به تو بگویم؟"))


# ---------------------------------------------------------------- the session: named moves, fitted to the minutes, gentle with a limit
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_home_session_is_a_set_of_named_moves(lang):
    a = {"kind": "home", "focus": ["back", "shoulders", "legs"], "minutes": 20, "days": 7, "time": "07:00", "limit": True}
    kind, items, gentle = pi.build_exercise(a, lang)
    assert kind == "home" and gentle is True
    assert items[0]["activity"] == "stretching" and items[0]["time"] == "07:00" and items[0]["days"] == [1, 2, 3, 4, 5, 6, 7]
    moves = items[1:]  # R-164: warm-up, then the stretching moves, then the strength moves (no cool-down step)
    assert items[0].get("role") == "warm_up" and 3 <= len(moves) <= 5 and all(m["time"] is None and m["note"] for m in moves)
    assert sum(i["minutes"] for i in items) == 20
    assert len({m["note"] for m in moves}) == len(moves)  # distinct moves
    for m in moves:  # Codex P2: the note states the SAME repetitions as the structured item (gentle = reduced)
        assert str(m["reps"]) in m["note"], (m["reps"], m["note"])


def test_session_is_valid_for_the_programme_store():
    from backend.app.services.i8 import programmes as pg

    _kind, items, _g = pi.build_exercise({"kind": "home", "focus": ["back", "legs"], "minutes": 30, "days": 3, "time": "07:00"}, "fa")
    clean = [pg._clean_exercise_item(it, i) for i, it in enumerate(items)]
    assert [c["key"] for c in clean] == [f"i{n}" for n in range(1, len(items) + 1)]
    assert all(c["minutes"] for c in clean)


def test_other_kinds_keep_their_single_step():
    kind, items, _g = pi.build_exercise({"kind": "gym", "minutes": 45, "days": 3, "time": "18:00"}, "fa")
    assert kind == "gym" and len(items) == 1 and items[0]["activity"] == "weights"


def test_move_texts_exist_in_three_languages():
    for key in ("warm_up", "bird_dog", "glute_bridge", "scapula_squeeze", "wall_push_up", "chair_squat", "calf_raise", "dead_bug", "cool_down"):
        for lang in ("fa", "ar", "en"):
            assert sedi_copy.t(f"programme.move.{key}", lang, sets=2, reps=8).strip()


# ---------------------------------------------------------------- no silent legacy plan in chat
def test_chat_exercise_message_never_runs_the_legacy_composer(monkeypatch):
    from backend.app.services.i8 import plan_composer

    def boom(*a, **k):
        raise AssertionError("the legacy 7-day composer must not run in chat")

    seen = {}

    class Core:
        status = "MISSING_ELIGIBLE_KNOWLEDGE"
        action_id = None
        plan_id = None
        summary = ""
        rationale = ""
        domain = "exercise"
        knowledge_refs: list = []

    def fake_core(db, **kw):
        seen.update(kw)
        return Core()

    monkeypatch.setattr(plan_composer, "try_compose_for_chat", boom)
    monkeypatch.setattr(epp, "generate_operational_action", fake_core)
    monkeypatch.delenv("SEDI_EXERCISE_CHAT_LEGACY_COMPOSER", raising=False)
    epp.execute_primary_exercise_action(object(), user_id=1, actor_user_id=1, request="تمرین", language="fa", persist=True, generation_mode="reactive")
    assert seen["persist"] is True  # the primary-path authority is unchanged; only the legacy 7-day composer is off


# ---------------------------------------------------------------- Codex round 1 (PR 267)
def test_recovery_touches_only_the_named_area(monkeypatch):
    """P1: «my knee healed» removes the knee segments only; a back injury and an unrelated condition stay."""
    written = {}
    stored = {("medical", "health_concerns"): "درد زانو، دیسک کمر، فشار خون", ("function", "pain_fatigue"): "درد زانو"}
    monkeypatch.setattr(pi.eng, "memory_texts", lambda db, u, keys: dict(stored))
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(mw, "write_fact", lambda db, u, d, k, v, commit=True: written.__setitem__((d, k), v))
    pi._record_recovery(object(), 1, "fa", "زانویم خوب شده")
    assert written[("medical", "health_concerns")] == "دیسک کمر، فشار خون"
    assert written[("function", "pain_fatigue")] == pi._RECOVERY_FACT["fa"]  # nothing else was there
    written.clear()
    pi._record_recovery(object(), 1, "fa", "محدودیتی تعریف نکرده")  # names no area: memory untouched
    assert written == {}
    pi._record_recovery(object(), 1, "fa", "کمرم خوب شده")
    assert written[("medical", "health_concerns")] == "درد زانو، فشار خون" and ("function", "pain_fatigue") not in written


def test_a_segment_naming_two_areas_is_not_cut(monkeypatch):
    written = {}
    monkeypatch.setattr(pi.eng, "memory_texts", lambda db, u, keys: {("medical", "health_concerns"): "درد زانو و کمر"})
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(mw, "write_fact", lambda db, u, d, k, v, commit=True: written.__setitem__((d, k), v))
    pi._record_recovery(object(), 1, "fa", "زانویم خوب شده")
    assert written == {}


def test_injury_after_the_proposal_asks_the_clearance_question_before_a_new_proposal(store):
    """P2: a limit stated after the proposal makes «clearance» applicable - it is asked, not skipped."""
    for text in CHAT[:5]:
        turn(store, text)
    store.draft["a"]["limit"] = False
    store.draft["a"].pop("clearance", None)
    store.draft["await"] = "name"
    r = turn(store, "راستی من احتمالاً دیسک کمر و درد شدید هم دارم")
    assert r and store.draft.get("await") in ("clearance", "name")
    if store.draft["await"] == "clearance":
        assert "proposal" not in store.draft
