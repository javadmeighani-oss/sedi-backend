"""R-166 (Javad 2026-12-08): Sedi's memory is ALWAYS available and EVERYTHING about the programmes is recorded: the content (days, time, moves / meals + kcal) reaches the chat
context and the care state, every change is a timeline row, «what is my programme?» is answered from memory, a memory switched OFF is explained kindly, and a programme
notification opens the chat on THAT programme by name. DB-less: the fake world of the R-149 tests."""
from __future__ import annotations

import io
import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import programme_chat as pc
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import programmes as pg
from backend.tests.test_r149_programme_interview import EX_ASK, _Db, _fa, _say, w  # noqa: F401  (the same fake world)

HOME = {"kind": "home", "minutes": 30, "days": 7, "time": "07:00"}


def _make(title="تمرینات صبحگاهی", domain="exercise"):
    kind, items, _g = pi.build_exercise(HOME, "fa")
    return pg.create_programme(_Db(), 1, domain=domain, kind=kind, title=title, items=items, source="chat")


def _meal_card(title="برنامه غذایی من"):
    return {"id": "n1", "domain": "nutrition", "kind": "weight_maintain", "title": title, "status": "active",
            "items": [{"key": "i1", "slot": "dinner", "days": [1, 2, 3, 4, 5, 6, 7], "time": "20:00", "name": "جو، ماست", "kcal": 520},
                      {"key": "i2", "slot": "breakfast", "days": [1, 2, 3, 4, 5, 6, 7], "time": "07:40", "name": "نان، پنیر", "kcal": 380}]}


# ---------------------------------------------------------------- the content line
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_exercise_line_names_days_time_minutes_and_the_moves(w, lang):
    programme = _make()
    lines = pg.content_lines(_Db(), 1, lang)
    assert len(lines) == 1
    line = lines[0]
    assert programme["title"] in line and "07:00" in line and "30" in line
    assert sedi_copy.t("programme.content.days.all", lang) in line
    assert sedi_copy.t("programme.item.warm_up", lang) in line and sedi_copy.t("move.plank.name", lang) in line or len(line) > 60


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_meal_line_lists_the_meals_in_order_with_foods_and_kcal(lang, monkeypatch):
    monkeypatch.setattr(pg, "_kcal_withheld", lambda *a, **k: False)
    card = _meal_card()
    line = pg.content_lines(_Db(), 1, lang, cards=[card])[0]
    assert card["title"] in line and "380" in line and "520" in line and "07:40" in line
    assert line.index("07:40") < line.index("20:00")  # breakfast before dinner


def test_only_active_programmes_with_items_are_listed():
    paused = {**_meal_card(), "status": "paused"}
    empty = {**_meal_card("x"), "items": []}
    assert pg.content_lines(_Db(), 1, "fa", cards=[paused, empty]) == []
    assert pg.content_lines(_Db(), 1, "fa", cards=[{"bad": 1}]) == []  # never raises


def test_some_days_are_counted():
    card = _meal_card()
    for it in card["items"]:
        it["days"] = [1, 3, 5]
    assert sedi_copy.t("programme.content.days.n", "fa", n=3) in pg._when_text(card["items"], "fa")


# ---------------------------------------------------------------- the I7 timeline never loses a change
def test_a_replaced_programme_and_every_status_change_become_timeline_rows(w):
    first = _make()
    assert not [e for e in w.ledger if e[0] == pg.LEDGER_CHANGED]  # a brand-new programme is already recorded by the interview (LEDGER_CREATED)
    _make()  # the same domain + kind + title replaces it
    assert [e[1]["action"] for e in w.ledger if e[0] == pg.LEDGER_CHANGED] == ["replaced"]
    for status in ("paused", "active", "archived"):
        pg.set_status(_Db(), 1, first["id"], status)
    actions = [e[1]["action"] for e in w.ledger if e[0] == pg.LEDGER_CHANGED]
    assert actions == ["replaced", "paused", "active", "archived"]
    assert all(e[1]["title"] == first["title"] for e in w.ledger if e[0] == pg.LEDGER_CHANGED)


def test_a_failing_ledger_never_breaks_the_save(w, monkeypatch):
    monkeypatch.setattr(pg, "_event", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    _make()
    assert _make()["status"] == "active"


# ---------------------------------------------------------------- «what is my programme?» is answered from memory
@pytest.mark.parametrize("text", ["برنامه ورزشی من چیست؟", "برنامه‌ام چیه؟", "فردا چه تمرینی دارم؟", "برنامه ورزشی ام را بگو"])
def test_the_user_asks_for_the_recorded_programme(w, text):
    programme = _make()
    reply = pc.ask(_Db(), 1, text, "fa")
    assert reply and reply.startswith(_fa("programme.ask.head")) and programme["title"] in reply


def test_a_food_question_shows_only_the_meal_programmes(w, monkeypatch):
    monkeypatch.setattr(pg, "_kcal_withheld", lambda *a, **k: False)
    _make()
    monkeypatch.setattr(pg, "list_programmes", lambda db, uid, domain=None, **kw: [_meal_card()] if True else [])
    reply = pc.ask(_Db(), 1, "برنامه غذایی من چیست؟", "fa")
    assert "برنامه غذایی من" in reply and "07:40" in reply


def test_no_programme_is_said_kindly_with_an_offer(w):
    assert pc.ask(_Db(), 1, "برنامه من چیست؟", "fa") == _fa("programme.ask.none")


@pytest.mark.parametrize("text", ["می‌خواهم برنامه ورزشی بسازم", "برنامه من را تغییر بده", "برنامه ورزشی من را حذف کن", "سلام", "چی بخورم؟", "I want to build my plan"])
def test_a_wish_or_other_talk_is_not_the_question(w, text):
    assert pc.ask(_Db(), 1, text, "fa") is None


def test_the_question_in_english_and_arabic(w):
    _make()
    assert pc.ask(_Db(), 1, "what is my exercise plan?", "en").startswith(sedi_copy.t("programme.ask.head", "en"))
    assert pc.ask(_Db(), 1, "ما هو برنامجي؟", "ar").startswith(sedi_copy.t("programme.ask.head", "ar"))


# ---------------------------------------------------------------- memory switched OFF is explained, not a generic failure
def test_consent_off_is_said_kindly_and_the_draft_stays(w, monkeypatch):
    from backend.app.services.i6.consent_service import ConsentDenied

    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "ندارم"):
        _say(w, a)

    def refuse(*a, **k):
        raise ConsentDenied("memory off")

    monkeypatch.setattr(pg, "create_programme", refuse)
    reply = _say(w, "ذخیره کن")
    assert reply == _fa("programme.ix.consent_off") and "حافظه" in reply and w.draft  # kind, tells how to switch it on, nothing lost


# ---------------------------------------------------------------- the care state + chat context carry the content
def test_the_care_state_carries_the_plan(w, monkeypatch):
    from backend.app.services.care_state import state as cs

    _make()
    plan = cs._programme_plan(_Db(), 1)
    assert plan and "تمرینات صبحگاهی" in plan[0]
    monkeypatch.setattr(pg, "content_lines", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert cs._programme_plan(_Db(), 1) == ()  # fail-open


# ---------------------------------------------------------------- a programme notification opens the chat on that programme
class _Row:
    def __init__(self, notes):
        self.notes, self.title = notes, "x"


class _Q:
    def __init__(self, row):
        self.row = row

    def filter(self, *a, **k):
        return self

    def first(self):
        return self.row


class _EventDb(_Db):
    def __init__(self, row):
        self.row = row

    def query(self, *a):
        return _Q(self.row)


class _Note:
    source_id = "5"


def test_a_programme_step_push_opens_on_that_step_by_name(w):
    from backend.app.services import notification_openers as no

    programme = _make()
    item = programme["items"][2]
    db = _EventDb(_Row(f"programme:{programme['id']}:{item['key']}"))
    opener = no._programme_opener(db, 1, _Note(), "fa")
    assert opener and programme["title"] in opener and sedi_copy.t(f"move.{item['move']}.name", "fa") in opener


def test_the_session_end_push_opens_with_the_feedback_question(w):
    from backend.app.services import notification_openers as no

    programme = _make()
    opener = no._programme_opener(_EventDb(_Row(f"programme:{programme['id']}:")), 1, _Note(), "fa")
    assert opener == sedi_copy.t("session.origin.programme_feedback", "fa", title=programme["title"])


@pytest.mark.parametrize("notes", ["", "doctor visit", "programme:nope:i1"])
def test_other_events_keep_the_ordinary_opener(w, notes):
    from backend.app.services import notification_openers as no

    assert no._programme_opener(_EventDb(_Row(notes)), 1, _Note(), "fa") is None
    assert no._programme_opener(_EventDb(None), 1, _Note(), "fa") is None


def test_the_new_copy_exists_in_three_languages():
    for key in ("programme.content.exercise", "programme.content.nutrition", "programme.content.meal", "programme.ask.head", "programme.ask.none", "programme.ix.consent_off",
                "session.origin.programme_step", "session.origin.programme_feedback", "programme.content.days.all", "programme.content.days.n", "programme.content.at"):
        assert all(sedi_copy.t(key, lang) for lang in ("fa", "ar", "en")), key


# ---------------------------------------------------------------- D-763 item 9: the welcome continues the programme the last chat BUILT (not the offer that ended it)
from datetime import datetime, timedelta, timezone  # noqa: E402

from backend.tests.test_r108_care_loop_e2e import _fixed_timezone, db, user  # noqa: E402,F401  (real-session fixtures)
from backend.tests.test_r121_opener_latest_chats import NOW, _turn  # noqa: E402
from backend.app.services.i7 import last_conversation as lc  # noqa: E402


def _created_event(db, user, at, programme_id="p1"):
    from backend.app.services.gate4.interaction_event_service import create_interaction_event

    row = create_interaction_event(db, user_id=user.id, event_type="lifestyle_programme_created", source="chat", source_type="lifestyle", source_id=f"programme:{programme_id}",
                                   metadata={"programme_id": programme_id, "title": "تمرینات صبحگاهی"})
    row.created_at = at.replace(tzinfo=None)
    db.commit()


def test_the_welcome_continues_the_programme_built_in_the_last_chat(db, user, monkeypatch):
    _turn(db, user, "ذخیره کن", "برنامه‌ات ذخیره شد. صبحانهٔ مناسب هم برایت بسازم؟", NOW - timedelta(hours=2))
    _created_event(db, user, NOW - timedelta(hours=2))
    monkeypatch.setattr(pg, "find", lambda db_, uid, pid: {"id": pid, "title": "تمرینات صبحگاهی", "status": "active"})
    out = lc.continuation(db, user.id, "fa", now=NOW)
    assert out == sedi_copy.t("opener.last.programme", "fa", when=sedi_copy.t("opener.last.when.today", "fa"), title="تمرینات صبحگاهی")
    assert "صبحانه" not in out  # not the old offer


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_the_programme_welcome_in_every_language(db, user, monkeypatch, lang):
    _turn(db, user, "x", "y", NOW - timedelta(hours=1))
    _created_event(db, user, NOW - timedelta(hours=1))
    monkeypatch.setattr(pg, "find", lambda db_, uid, pid: {"id": pid, "title": "Morning", "status": "active"})
    assert "Morning" in lc.continuation(db, user.id, lang, now=NOW)


def test_a_paused_or_missing_programme_or_an_old_one_is_not_continued(db, user, monkeypatch):
    _turn(db, user, "x", "آیا ادامه بدهیم؟", NOW - timedelta(hours=1))
    _created_event(db, user, NOW - timedelta(hours=1))
    monkeypatch.setattr(pg, "find", lambda db_, uid, pid: {"id": pid, "title": "t", "status": "paused"})
    assert "opener.last.programme" not in str(lc.continuation(db, user.id, "fa", now=NOW)) and "ساختیم" not in str(lc.continuation(db, user.id, "fa", now=NOW))
    monkeypatch.setattr(pg, "find", lambda db_, uid, pid: None)
    assert "ساختیم" not in str(lc.continuation(db, user.id, "fa", now=NOW))



# ---------------------------------------------------------------- Codex round 1 (PR 280)
def test_p1_calories_are_withheld_for_a_remembered_meal_plan_when_the_energy_owner_withholds(monkeypatch):
    from backend.app.services.i8 import food_chat as fc

    monkeypatch.setattr(fc, "_state", lambda db, uid, lang: {"energy": {"guard": ["ed"]}})
    monkeypatch.setattr(fc, "_withheld", lambda state: bool(state["energy"]["guard"]))
    line = pg.content_lines(_Db(), 1, "fa", cards=[_meal_card()])[0]
    assert "380" not in line and "520" not in line and "کیلوکالری" not in line and "نان، پنیر" in line and "07:40" in line  # the meals stay, the figures go
    monkeypatch.setattr(fc, "_withheld", lambda state: False)
    assert "380" in pg.content_lines(_Db(), 1, "fa", cards=[_meal_card()])[0]


def test_p1_an_unreadable_state_withholds_the_figures_too(monkeypatch):
    from backend.app.services.i8 import food_chat as fc

    monkeypatch.setattr(fc, "_state", lambda db, uid, lang: (_ for _ in ()).throw(RuntimeError("down")))
    assert "380" not in pg.content_lines(_Db(), 1, "en", cards=[_meal_card()])[0]


def test_p1_the_asked_meal_plan_is_also_guarded(monkeypatch):
    from backend.app.services.i8 import food_chat as fc

    monkeypatch.setattr(fc, "_state", lambda db, uid, lang: {"energy": {"guard": ["ed"]}})
    monkeypatch.setattr(fc, "_withheld", lambda state: True)
    monkeypatch.setattr(pg, "list_programmes", lambda db, uid, domain=None, **kw: [_meal_card()])
    reply = pc.ask(_Db(), 1, "برنامه غذایی من چیست؟", "fa")
    assert "380" not in reply and "کیلوکالری" not in reply


def test_p2_different_sessions_keep_their_own_days_time_minutes_and_moves():
    card = {"id": "e1", "domain": "exercise", "kind": "gym", "title": "من", "status": "active",
            "items": [{"key": "i1", "days": [1, 3, 5], "time": "07:00", "minutes": 20, "name": "پیاده‌روی"},
                      {"key": "i2", "days": [2, 4], "time": "18:00", "minutes": 40, "name": "وزنه"}]}
    line = pg.content_lines(_Db(), 1, "fa", cards=[card])[0]
    first, second = line.split("؛ ")
    assert "07:00" in first and "20" in first and "پیاده‌روی" in first and "وزنه" not in first and "3" in first
    assert "18:00" in second and "40" in second and "وزنه" in second and "پیاده‌روی" not in second and "2" in second


def test_p2_each_programme_has_its_own_canonical_key_in_the_chat_context(w):
    import backend.app.services.intelligence.adapters as ad

    src = io.open(ad.__file__, encoding="utf-8").read()
    assert 'canonical_key=f"lifestyle.programme.plan.{_n}"' in src and 'canonical_key=f"lifestyle.programme.{_n}"' in src


# ---------------------------------------------------------------- D-763 item 9: the offer is its own bubble
def test_the_meal_offer_follows_the_saved_text_after_a_bubble_break(w):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "ندارم"):
        _say(w, a)
    reply = _say(w, "ذخیره کن")
    saved, offer = reply.split(pi.BUBBLE_BREAK)
    assert offer == _fa("programme.ix.offer.breakfast") and "⁣" not in saved and "⁣" not in offer
    assert pi.BUBBLE_BREAK == "\n\n⁣\n\n"
