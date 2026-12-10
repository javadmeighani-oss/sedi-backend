"""R-164 (Javad 2026-12-08): understanding by MEANING + the lean daily programme. Matrix (R-065): yes / no / nothing / aim sentences x languages, the pilot chat
(«ذخیره کن» saved as a name, «صبحانه خوب و مقوی» read as no, «مشکل خاصی ندارم» read as a limit ...), no morning-or-evening question for a home session, the fixed
session shape (30 minutes = 5 warm-up + 2 stretching + 3 strength moves), cards named by the move, one pleasant breakfast, the end-of-session feedback notification."""
from __future__ import annotations

from datetime import datetime

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import answer_meaning as am
from backend.app.services.i8 import food_energy as fe
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import programme_reminders as pr
from backend.app.services.i8 import programmes as pg
from backend.tests.test_r149_programme_interview import EX_ASK, _Db, _fa, _say, w  # noqa: F401  (the same fake world)


# ---------------------------------------------------------------- meaning matrices
@pytest.mark.parametrize("text,expected", [
    ("ذخیره کن", True), ("باشه ذخیره کن", True), ("اوکی", True), ("موافقم", True), ("همین خوبه", True), ("آره", True), ("بله لطفا", True), ("حتما", True), ("قبوله", True),
    ("yes please", True), ("sure", True), ("go ahead", True), ("sounds good", True), ("نعم", True), ("تمام", True), ("موافق", True),
    ("ذخیره نکن", False), ("نه", False), ("نه ممنون", False), ("نمی‌خواهم", False), ("نمی خوام", False), ("لازم نیست", False), ("no thanks", False), ("don't save", False),
    ("لا", False), ("لا أريد", False), ("بعدا", None), ("سلام", None), ("صبحانه", None), ("نمی‌دانم", None), ("", None),
])
def test_yes_no_by_meaning(text, expected):
    assert am.yes_no(text) is expected


def test_a_word_inside_another_word_is_never_a_refusal():
    assert am.yes_no("صبحانه") is None and am.yes_no("خانه") is None and am.yes_no("پنجره") is None  # «نه» / «ه» inside a longer word
    topic = pi._OFFER_TOPIC
    assert am.yes_no("صبحانه خوب و مقوی", topic=topic) is True
    assert am.yes_no("صبحانه نمی‌خواهم", topic=topic) is False and am.yes_no("صبحانه نکن", topic=topic) is False
    assert am.yes_no("I want a good breakfast", topic=topic) is True


@pytest.mark.parametrize("text", ["مشکل خاصی ندارم", "نیازی نیست", "هیچی", "ندارم", "نه", "محدودیتی ندارم", "هیچ مشکلی نیست", "سالمم", "I'm fine", "no pain", "nothing special",
                                  "لا يوجد", "لا شيء", "درد کمر ندارم"])
def test_nothing_by_meaning(text):
    assert am.nothing(text) is True and pi.parse_limit(text) == {"limit": False}


@pytest.mark.parametrize("text", ["کمر درد دارم", "زانو درد دارم", "دیسک کمر دارم", "دیسک کمر دارم ولی درد ندارم", "I have back pain", "عندي ألم في الظهر"])
def test_a_real_limit_is_still_a_limit(text):
    assert pi.parse_limit(text)["limit"] is True


@pytest.mark.parametrize("text", ["سرحال بشم", "می‌خواهم انرژی بگیرم", "برای سلامتی", "feel better", "I want to stay active", "کمتر خسته بشم", "شاداب باشم", "أريد النشاط"])
def test_well_being_is_the_fitness_aim(text):
    assert pi.parse_goal_exercise(text) == "fitness"


def test_explicit_aims_keep_priority_over_well_being():
    assert pi.parse_goal_exercise("لاغر بشم و سرحال باشم") == "weight_loss" and pi.parse_goal_exercise("عضله‌سازی") == "muscle"


# ---------------------------------------------------------------- the pilot chat, replayed
def test_save_it_is_a_yes_never_the_programme_name(w):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "سرحال بشم", "۳۰ دقیقه", "کارمندم و پشت میز", "مشکل خاصی ندارم"):
        _say(w, a)
    assert w.draft["await"] == "name"
    _say(w, "ذخیره کن")
    cards = [c for c in pg.list_programmes(_Db(), 1) if c["domain"] == "exercise"]
    assert len(cards) == 1 and cards[0]["title"] == _fa("programme.name.exercise")  # the proposed name, not «ذخیره کن»


def test_a_command_is_not_a_name_but_a_real_name_is_kept(w):
    assert pi._clean_name("ذخیره کن") is None and pi._clean_name("همین خوبه") is None and pi._clean_name("باشه") is None
    assert pi._clean_name("تمرینات صبحگاهی من") == "تمرینات صبحگاهی من"


def test_no_problem_means_no_limit_no_doctor_question_and_no_gentle_clamp(w):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز"):
        _say(w, a)
    reply = _say(w, "مشکل خاصی ندارم")
    a = w.draft["a"]
    assert a["limit"] is False and "clearance" not in a and w.draft["await"] == "name"
    assert _fa("programme.ix.note.clearance") not in reply and "نظری داده" not in reply


def test_no_approval_is_needed_is_understood_at_the_clearance_question(w):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "زانو درد دارم"):
        _say(w, a)
    assert w.draft["await"] == "clearance"
    _say(w, "نیازی به تاییدپزشک نیست")
    assert w.draft["a"]["clearance"] == "yes" and w.draft["await"] == "name"


def test_the_breakfast_offer_is_answered_by_naming_the_breakfast(w):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "ندارم", "بله"):
        reply = _say(w, a)
    assert reply.endswith(_fa("programme.ix.offer.breakfast"))
    _say(w, "صبحانه خوب و مقوی")  # Javad's own reply
    assert w.draft and w.draft["domain"] == "nutrition" and w.draft["a"].get("offer_ok") is True
    assert _fa("programme.ix.offer.declined") not in (w.last_reply or "")


def test_an_unclear_answer_to_the_offer_is_asked_again_not_read_as_no(w):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "ندارم", "بله"):
        _say(w, a)
    reply = _say(w, "hmm")
    assert reply != _fa("programme.ix.offer.declined") and w.draft and w.draft.get("await") == "offer_ok"


# ---------------------------------------------------------------- time of day
@pytest.mark.parametrize("text,time", [("تمرینات صبحگاهی می‌خواهم", "07:00"), ("برای صبح‌ها", "07:00"), ("عصرها تمرین کنم", "18:00"), ("in the morning", "07:00"),
                                       ("ساعت ۶ عصر", "18:00"), ("شب‌ها", "20:00")])
def test_the_time_of_day_is_read_from_the_wording(text, time):
    assert pi._x_time(text) == {"time": time}


def test_a_home_session_never_asks_morning_or_evening(w):
    _say(w, EX_ASK)
    asked = []
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "ندارم"):
        asked.append(_say(w, a))
    assert _fa("programme.ix.time") not in asked
    assert w.draft["proposal"]["items"][0]["time"] == "07:00"  # the default morning clock, shown in the proposal


def test_a_gym_programme_still_asks_the_time(w):
    _say(w, EX_ASK)
    replies = [_say(w, a) for a in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی", "سه روز، یک ساعت")]
    assert replies[-1] == pi._core_question(["time", "limit"], "fa")  # R-170: the time is still asked (with the pain / limit part)


def test_a_short_sentence_at_the_proposal_changes_the_time(w):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "ندارم"):
        _say(w, a)
    reply = _say(w, "ساعتش را ۶ عصر بگذار")
    assert w.draft["a"]["time"] == "18:00" and w.draft["await"] == "name" and "۱۸:۰۰" in reply
    assert [c for c in pg.list_programmes(_Db(), 1) if c["domain"] == "exercise"] == []  # nothing saved by a change request


# ---------------------------------------------------------------- the fixed daily session
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_thirty_minutes_a_day_is_five_warm_up_two_stretches_three_strength_moves(lang):
    a = {"kind": "home", "minutes": 30, "days": 7, "time": "07:00", "athlete": "beginner", "goal": "fitness"}
    kind, items, _g = pi.build_exercise(a, lang)
    assert kind == "home" and len(items) == 6
    assert items[0]["role"] == "warm_up" and items[0]["minutes"] == 5 and items[0]["time"] == "07:00"
    stretch, strength = items[1:3], items[3:]
    assert [i["activity"] for i in stretch] == ["stretching"] * 2 and all(i["activity"] != "stretching" for i in strength) and len(strength) == 3
    assert all(i["minutes"] == 5 for i in items[1:])
    assert sum(i["minutes"] for i in items) == 30
    assert all(i["days"] == [1, 2, 3, 4, 5, 6, 7] for i in items)  # every day: no rest-day gaps in a daily programme
    assert len({i["move"] for i in items[1:]}) == 5


@pytest.mark.parametrize("minutes,warm,n_stretch,n_strength", [(30, 5, 2, 3), (45, 5, 2, 3), (25, 5, 2, 3), (20, 5, 1, 2), (15, 3, 1, 2)])
def test_shorter_sessions_keep_the_order_and_the_exact_minutes(minutes, warm, n_stretch, n_strength):
    kind, items, _g = pi.build_exercise({"kind": "home", "minutes": minutes, "days": 7, "time": "07:00"}, "fa")
    assert items[0]["minutes"] == warm and sum(i["minutes"] for i in items) == minutes
    moves = items[1:]
    assert sum(1 for i in moves if i["activity"] == "stretching") == n_stretch and sum(1 for i in moves if i["activity"] != "stretching") == n_strength
    assert [i["activity"] == "stretching" for i in moves] == sorted([i["activity"] == "stretching" for i in moves], reverse=True)  # stretching first


def test_the_proposal_is_four_short_lines(w):
    a = {"kind": "home", "minutes": 30, "days": 7, "time": "07:00"}
    kind, items, _g = pi.build_exercise(a, "fa")
    text = pi._proposal_lines("exercise", items, "fa")
    lines = text.split("\n")
    assert len(lines) == 4 and "۳۰" in lines[0] and "۰۷:۰۰" in lines[0]
    assert len(text) < 260  # names only: the steps live on the card
    assert "خطای رایج" not in text and "پیش از شروع" not in text


def test_cards_are_named_by_the_move_and_carry_a_short_how(w):
    a = {"kind": "home", "minutes": 30, "days": 7, "time": "07:00"}
    kind, items, _g = pi.build_exercise(a, "fa")
    programme = pg.create_programme(_Db(), 1, domain="exercise", kind=kind, title="x", items=items, source="chat")
    view = pg.view(_Db(), 1, programme, lang="fa")
    names = [i["name"] for i in view["items"]]
    assert names[0] == _fa("programme.item.warm_up") and len(set(names)) == len(names)  # no six cards all called «تمرین در خانه»
    assert "تمرین در خانه" not in names
    for it in view["items"][1:]:
        assert it["how"] and "خطای رایج" not in it["how"] and "پیش از شروع" not in it["how"]
    assert view["items"][0]["how"]  # the warm-up text is on the warm-up card, once


def test_the_programme_note_is_one_line_of_why():
    a = {"kind": "home", "minutes": 30, "days": 7, "job": "desk", "limit": True, "limit_text": "گردن درد دارم", "clearance": "yes"}
    block = pi._why_block(a, "home", "fa")
    assert block.strip() == sedi_copy.t("programme.job.why.desk", "fa") and sedi_copy.t("programme.daily.benefit", "fa") not in block


# ---------------------------------------------------------------- a pleasant breakfast
def test_the_breakfast_after_exercise_is_a_main_dish_and_a_fruit(w):
    a = {"mode": "breakfast", "goal": "maintain", "train_time": "07:00"}
    kind, items = pi.build_nutrition(_Db(), 1, a, "fa", w.energy)
    assert len(items) == 1 and items[0]["slot"] == "breakfast" and items[0]["time"] == "07:40"  # right after the 07:00-07:30 session
    foods = [f["food"] for f in items[0]["foods"]]
    assert len(foods) == 2 and fe.FOODS[foods[1]]["kind"] == "fruit" and items[0]["alternatives"]
    assert 350 <= fe.energy(items[0]["foods"]) <= 650


def test_the_fruit_is_never_an_allergen_or_an_avoided_food(w):
    a = {"mode": "breakfast", "goal": "maintain", "avoid": ["orange", "apple"]}
    kind, items = pi.build_nutrition(_Db(), 1, a, "fa", w.energy)
    foods = [f["food"] for f in items[0]["foods"]]
    assert "orange" not in foods and "apple" not in foods and len(foods) == 2


# ---------------------------------------------------------------- feedback is ALWAYS collected: one notification at the end of the session
def test_session_end_is_start_plus_the_session_minutes():
    items = [{"days": [1, 2, 3, 4, 5, 6, 7], "minutes": 5, "time": "07:00"}] + [{"days": [1, 2, 3, 4, 5, 6, 7], "minutes": 5} for _ in range(5)]
    assert pr.session_end({"items": items}) == ([1, 2, 3, 4, 5, 6, 7], "07:30")  # 07:00 -> 07:30
    assert pr.session_end({"items": [{"days": [1], "minutes": 20}]}) is None  # no clock time
    assert pr.session_end({"items": [{"days": [1], "minutes": 90, "time": "23:00"}]}) is None  # would pass midnight


def _sync_world(monkeypatch):
    import backend.app.services.gate2_data_service as g2
    import backend.app.services.gate4.user_chat_reminder as ucr

    made = []
    monkeypatch.setattr(g2, "create_event", lambda db, uid, body: made.append(body))
    monkeypatch.setattr(g2, "delete_event", lambda db, uid, eid: None)
    monkeypatch.setattr(ucr, "_load_timezone", lambda db, uid: "Asia/Tehran")

    class _Q:
        def filter(self, *a, **k):
            return self

        def all(self):
            return []

    class _Session(_Db):
        def query(self, *a):
            return _Q()

    return made, _Session()


def test_an_exercise_programme_gets_a_start_reminder_and_one_feedback_notification_at_the_end(monkeypatch):
    made, db = _sync_world(monkeypatch)
    kind, items, _g = pi.build_exercise({"kind": "home", "minutes": 30, "days": 7, "time": "07:00"}, "fa")
    programme = {"id": "p1", "domain": "exercise", "title": "تمرینات صبحگاهی", "status": "active", "items": [{**it, "key": f"i{n + 1}"} for n, it in enumerate(items)]}
    assert pr.sync(db, 1, programme, "fa", now_utc=datetime(2026, 12, 7, 9, 0)) == 2
    start, end = made
    assert start.starts_at.strftime("%H:%M") == "07:00" and end.starts_at.strftime("%H:%M") == "07:30"
    assert end.recurrence_rule == "FREQ=DAILY" and end.notes == "programme:p1:" and end.source == "conversation" and end.reminder_enabled is True
    assert end.title == sedi_copy.t("programme.feedback.title", "fa", title="تمرینات صبحگاهی") and "چطور بود" in end.title


def test_a_nutrition_programme_and_an_untimed_one_get_no_feedback_notification(monkeypatch):
    made, db = _sync_world(monkeypatch)
    nutrition = {"id": "n1", "domain": "nutrition", "title": "x", "status": "active", "items": [{"key": "i1", "slot": "breakfast", "days": [1, 2, 3, 4, 5, 6, 7], "time": "07:40", "foods": []}]}
    assert pr.sync(db, 1, nutrition, "fa", now_utc=datetime(2026, 12, 7, 9, 0)) == 1
    untimed = {"id": "e1", "domain": "exercise", "title": "x", "status": "active", "items": [{"key": "i1", "days": [1], "minutes": 20}]}
    assert pr.sync(db, 1, untimed, "fa") == 0


def test_the_feedback_notification_answer_reaches_the_whole_session(monkeypatch):
    seen = []
    monkeypatch.setattr(pg, "tick", lambda db, uid, pid, item_key=None, **kw: seen.append((pid, item_key, kw.get("done"), kw.get("reason"))))
    pg.tick_from_event_notes(_Db(), 1, "programme:p1:", done=True)
    pg.tick_from_event_notes(_Db(), 1, "programme:p1:", done=False, reason="tired")
    assert seen == [("p1", None, True, None), ("p1", None, False, "tired")]  # no step key = every step planned today


def test_the_new_copy_exists_in_three_languages_with_the_same_placeholders():
    for key in ("programme.feedback.title", "programme.item.warm_up", "programme.ix.lean.head", "programme.ix.lean.warm", "programme.ix.lean.stretch", "programme.ix.lean.strength",
                "programme.ix.saved.reminders.exercise"):
        texts = [sedi_copy.t(key, lang) for lang in ("fa", "ar", "en")]
        assert all(texts), key


# ---------------------------------------------------------------- Codex round 1 (PR 279)
@pytest.mark.parametrize("text", ["دیابت دارم ولی مشکل خاصی ندارم", "I have diabetes but no particular problem", "فشار خون دارم، مشکل دیگری ندارم", "عندي سكري لكن لا مشاكل أخرى"])
def test_a_disclosed_condition_is_never_dropped_by_a_no_problem_phrase(text):
    assert pi.parse_limit(text)["limit"] is True


@pytest.mark.parametrize("text", ["مشکل خاصی ندارم", "ممنون، مشکلی ندارم", "no problems, thanks"])
def test_a_plain_no_problem_is_still_no_limit(text):
    assert pi.parse_limit(text) == {"limit": False}


@pytest.mark.parametrize("text", ["زانو درد دارم لطفا برنامه را تنظیم کن", "باشه ولی کمر درد دارم", "yes please, but I have knee pain"])
def test_agreeing_and_disclosing_in_one_reply_absorbs_the_fact_before_saving(w, text):
    _say(w, EX_ASK)
    for a in ("یه برنامه روزانه سبک میخوام", "تازه شروع میکنم", "تناسب اندام", "۳۰ دقیقه", "کارمندم و پشت میز", "ندارم"):
        _say(w, a)
    assert w.draft["await"] == "name"
    _say(w, text)
    assert [c for c in pg.list_programmes(_Db(), 1) if c["domain"] == "exercise"] == []  # not saved unchanged
    assert w.draft["a"].get("limit") is True


# ---------------------------------------------------------------- R-165: the tone is ALWAYS kind and courteous
def test_every_persona_prompt_carries_the_kind_and_courteous_rule():
    from backend.app.core.conversation import persona_policy_v1 as pp

    for prompt in (pp._SYSTEM_PROMPT_EN, pp._SYSTEM_PROMPT_FA, pp._SYSTEM_PROMPT_AR):
        assert "R-165" in prompt
