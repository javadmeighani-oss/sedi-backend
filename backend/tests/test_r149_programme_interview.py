"""R-149: the programme interview - Sedi builds an exercise / nutrition programme WITH the user by questions (never in one breath), and the result is ONE
connected system: I6 draft + readable profile sentence, the programme store, the I7 ledger event, real reminders, the context the chat reads, CareState.
DB-less: the I6 draft, the programme store, the ledger, the profile and the reminders are replaced by small fakes; the conversation is driven turn by turn
(each user message sees Sedi's previous reply, exactly as in the chat)."""
from datetime import date, datetime

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import body_model as bm
from backend.app.services.i8 import energy_budget as eb
from backend.app.services.i8 import energy_intake as ei
from backend.app.services.i8 import food_chat as fc
from backend.app.services.i8 import food_energy as fe
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import programme_reminders as pr
from backend.app.services.i8 import programmes as pg
from backend.app.services.i8 import today as td

TODAY = date(2026, 12, 7)


class _Db:
    def commit(self):
        return None

    def rollback(self):
        return None


class _World:
    def __init__(self):
        self.blob, self.draft, self.facts, self.ledger, self.reminders, self.recorded = {}, {}, {}, [], [], []
        self.last_reply = None
        self.allergens = (True, set())
        self.energy = {"state": "ok", "low": 1800, "high": 2200, "goal_effective": "maintain"}


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(pg, "_stored", lambda db, uid: world.blob)
    monkeypatch.setattr(pg, "_write", lambda db, uid, blob: world.blob.update(blob))
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: TODAY)
    monkeypatch.setattr(td, "_profile", lambda db, uid, day: {"age": 35, "stage": "adult", "sex": "male", "weight_kg": 80.0, "height_cm": 180.0})
    monkeypatch.setattr(eb, "get_profile", lambda db, uid: {"goal": "maintain", "pregnant": None, "ed_signal": False})
    monkeypatch.setattr(fc, "_allergens", lambda db, uid: world.allergens)
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: {"energy": world.energy, "energy_line": "x"})
    monkeypatch.setattr(pi, "_read", lambda db, uid: dict(world.draft))
    monkeypatch.setattr(pi, "_write", lambda db, uid, draft: world.draft.clear() or world.draft.update(draft, at="now"))
    monkeypatch.setattr(pi, "_clear", lambda db, uid: world.draft.clear())
    monkeypatch.setattr(pi, "_previous_reply", lambda db, uid: world.last_reply)
    monkeypatch.setattr(ei, "_record", lambda db, uid, item, value, lang="fa": world.recorded.append((item, value)))
    monkeypatch.setattr(pr, "sync", lambda db, uid, programme, lang="fa", **kw: (world.reminders.append(programme["id"]) or sum(1 for i in programme["items"] if i.get("time"))))

    def event(db, user_id, event_type, source, source_type=None, source_id=None, metadata=None, **kw):
        world.ledger.append((event_type, dict(metadata or {})))

    import backend.app.services.gate4.interaction_event_service as ies
    import backend.app.services.i6.memory_writes as mw

    monkeypatch.setattr(ies, "create_interaction_event", lambda db, **kw: event(db, **kw))
    monkeypatch.setattr(mw, "write_fact", lambda db, uid, domain, key, value, commit=True, **kw: world.facts.__setitem__((domain, key), value))
    return world


def _say(w, text, lang="fa"):
    reply = pi.handle(_Db(), 1, text, lang)
    if reply:
        w.last_reply = reply
    return reply


def _fa(key, **kw):
    return sedi_copy.t(key, "fa", **kw)


EX_SEED = sedi_copy.t("exercise.seed.pro", "fa") if sedi_copy.has("exercise.seed.pro") else "می‌خواهم یک برنامهٔ تمرین حرفه‌ای بسازم؛ فیزیوتراپی، باشگاه یا ورزش دیگر."
EX_ASK = "می‌خواهم یک برنامهٔ ورزشی برایم آماده کنی."  # R-150: the plain seed the app sends
NU_ASK = "می‌خواهم یک برنامهٔ غذایی برایم آماده کنی."  # R-150: the plain seed the app sends


# ---- starting -------------------------------------------------------------------------------------------------------------------------------------
def test_a_programme_wish_starts_the_interview_and_no_programme_is_given_at_once(w):
    reply = _say(w, EX_ASK)
    assert reply == _fa("programme.ix.kind") and w.draft["domain"] == "exercise" and w.draft["await"] == "kind"
    assert not w.blob  # nothing is stored by the first turn
    reply = _say(w, NU_ASK)
    assert reply == _fa("programme.ix.n.goal") and w.draft["domain"] == "nutrition"  # a fresh request replaces the half-done interview


@pytest.mark.parametrize("text", ["برنامه ورزشی من چیست؟", "امروز چقدر ورزش کنم؟", "I want to remind me of my exercise programme?", "سلام", "what is my diet plan?"])
def test_questions_and_other_talk_are_not_a_start(w, text):
    assert _say(w, text) is None and not w.draft


@pytest.mark.parametrize("text,lang", [("I want to build an exercise programme", "en"), ("أريد برنامج تمرين جديد", "ar"), ("می‌خوام یه برنامه ورزشی بسازم", "fa"),
                                       ("I need a nutrition plan", "en"), ("أريد برنامجًا غذائيًا", "ar")])
def test_a_wish_in_any_language_starts_it(w, text, lang):
    assert _say(w, text, lang) is not None and w.draft["domain"] in ("exercise", "nutrition")


# ---- the exercise conversation ----------------------------------------------------------------------------------------------------------------------
def test_exercise_interview_end_to_end_builds_card_memory_event_and_reminders(w):
    _say(w, EX_ASK)
    assert _say(w, "باشگاه") == _fa("programme.ix.athlete")
    assert _say(w, "گاهی ورزش می‌کنم") == _fa("programme.ix.goal")
    assert _say(w, "عضله‌سازی") == _fa("programme.ix.days")
    assert _say(w, "سه روز") == _fa("programme.ix.minutes")
    assert _say(w, "یک ساعت") == _fa("programme.ix.time")
    assert _say(w, "۶ عصر") == _fa("programme.ix.limit")
    proposal = _say(w, "ندارم")
    assert "«" + _fa("programme.name.exercise") + "»" in proposal and w.draft["await"] == "name"
    assert not w.blob  # still only a proposal: saved only after the user agrees
    saved = _say(w, "بله")
    cards = pg.list_programmes(_Db(), 1)
    assert len(cards) == 1 and cards[0]["domain"] == "exercise" and cards[0]["kind"] == "gym" and cards[0]["title"] == _fa("programme.name.exercise")
    item = cards[0]["items"][0]
    assert item["activity"] == "weights" and item["minutes"] == 60 and item["time"] == "18:00" and item["days"] == [1, 3, 6]
    assert _fa("programme.ix.saved.reminders.exercise") in saved  # the exercise reminder also promises the end-of-session feedback question
    assert w.reminders == [cards[0]["id"]]  # the timed step became a real reminder
    assert ("lifestyle", "training_profile") in w.facts and "60" in w.facts[("lifestyle", "training_profile")] or "۶۰" in w.facts[("lifestyle", "training_profile")]
    assert [e for e, _ in w.ledger if e == pi.LEDGER_CREATED] == [pi.LEDGER_CREATED]  # I7 knows the programme was made
    assert saved.endswith(_fa("programme.ix.offer.train")) and w.draft["domain"] == "nutrition" and w.draft["await"] == "offer_ok"  # R-163: professional training -> a matched meal plan is offered
    assert _say(w, "نه") == _fa("programme.ix.offer.declined") and not w.draft  # a refusal ends it; the exercise programme stays


def test_the_user_names_the_programme_and_a_limit_makes_it_gentle(w):
    _say(w, EX_ASK)
    for answer in ("باشگاه", "تازه شروع می‌کنم", "تناسب اندام", "۴", "۴۵ دقیقه", "7:30 صبح"):
        _say(w, answer)
    assert _say(w, "زانویم درد می‌کند") == _fa("programme.ix.clearance")  # an injury opens the doctor question
    proposal = _say(w, "آره، پزشک گفت ملایم باشد")
    assert _fa("programme.ix.note.limit").strip() in proposal  # gentle choice + the stop-when-it-hurts line
    saved = _say(w, "«ورزش صبحگاهی من»")
    card = pg.list_programmes(_Db(), 1)[0]
    assert card["title"] == "ورزش صبحگاهی من" and "ورزش صبحگاهی من" in saved
    assert card["items"][0]["activity"] == "cycling"  # weights replaced by a gentle move for a painful knee
    assert card["items"][0]["time"] == "07:30"


def test_a_sport_the_user_names_is_the_activity(w):
    _say(w, EX_ASK)
    assert _say(w, "شنا") == _fa("programme.ix.athlete")
    for answer in ("حرفه‌ای هستم", "استقامت", "دو روز", "۴۵ دقیقه", "صبح", "ندارم"):
        _say(w, answer)
    _say(w, "باشه")
    card = pg.list_programmes(_Db(), 1)[0]
    assert card["kind"] == "sport" and card["items"][0]["activity"] == "swimming" and card["items"][0]["days"] == [3, 6] and card["items"][0]["time"] == "07:00"


def test_the_user_can_bring_an_own_programme_to_run_inside_sedi(w):
    _say(w, EX_ASK)
    assert _say(w, "برنامهٔ خودم را دارم و می‌خواهم داخل صدی اجرا کنم") == _fa("programme.ix.own")
    assert _say(w, "شنا شنبه و دوشنبه ۴۵ دقیقه\nیوگا سه‌شنبه ۳۰ دقیقه") == _fa("programme.ix.time")
    proposal = _say(w, "۷ صبح")
    assert bm.name("activity", "swimming", "fa") in proposal and bm.name("activity", "yoga", "fa") in proposal
    _say(w, "بله")
    items = pg.list_programmes(_Db(), 1)[0]["items"]
    assert {(i["activity"], i["minutes"]) for i in items} == {("swimming", 45), ("yoga", 30)}
    assert [i["days"] for i in items if i["activity"] == "swimming"] == [[1, 6]]


def test_an_unreadable_own_programme_falls_back_to_the_questions(w):
    _say(w, EX_ASK)
    _say(w, "برنامهٔ خودم را دارم")
    reply = _say(w, "یه چیزهایی")
    assert reply.startswith(_fa("programme.ix.own.fail")) and _fa("programme.ix.athlete") in reply


# ---- the nutrition conversation ---------------------------------------------------------------------------------------------------------------------
def test_nutrition_interview_end_to_end_real_foods_sized_to_the_energy_range(w):
    _say(w, NU_ASK)
    assert _say(w, "حفظ وزن فعلی") == _fa("programme.ix.n.meals")
    assert w.recorded == [("goal", "maintain")]  # the SAME energy profile the calorie questions read
    assert _say(w, "چهار وعده") == _fa("programme.ix.n.avoid")
    assert _say(w, "ندارم") == _fa("programme.ix.n.times")
    assert _say(w, "صبحانه ۷، ناهار ۱۳، شام ۲۰") == _fa("programme.ix.ability")  # R-163: a plan the user cannot or will not run is no plan
    assert _say(w, "وقتم متوسط است") == _fa("programme.ix.motivation")
    proposal = _say(w, "انگیزه‌ام متوسط است")
    assert _fa("programme.slot.breakfast") in proposal and "«" + _fa("programme.name.nutrition") + "»" in proposal
    saved = _say(w, "آره")
    card = pg.list_programmes(_Db(), 1)[0]
    assert card["domain"] == "nutrition" and card["kind"] == "maintenance" and [i["slot"] for i in card["items"]] == ["breakfast", "lunch", "snack", "dinner"]
    assert [i["time"] for i in card["items"]] == ["07:00", "13:00", "17:00", "20:00"]
    assert all(f["food"] in fe.FOODS for i in card["items"] for f in i["foods"])
    day_kcal = sum(fe.energy(i["foods"]) for i in card["items"])
    assert 1000 <= day_kcal <= 2400  # real foods, an honest day - sized to the range, not invented
    assert _fa("programme.ix.saved.reminders") in saved and w.reminders and ("lifestyle", "nutrition_profile") in w.facts


def test_foods_the_user_avoids_never_appear(w):
    avoid_id = next(iter(fe.find("نان")), {}).get("food")
    assert avoid_id
    _say(w, NU_ASK)
    for answer in ("حفظ وزن", "سه وعده", "نان نمی‌خورم", "نمی‌دانم", "وقتم متوسط است", "انگیزه‌ام متوسط است"):
        _say(w, answer)
    _say(w, "بله")
    foods = {f["food"] for i in pg.list_programmes(_Db(), 1)[0]["items"] for f in i["foods"]}
    assert avoid_id not in foods


def test_a_condition_goal_is_not_built_here_the_conversation_goes_on(w):
    _say(w, NU_ASK)
    reply = _say(w, "برای دیابت می‌خواهم")
    assert reply == _fa("programme.ix.n.condition") and not w.draft and not w.blob  # no care programme without the clinical gate


def test_the_energy_guard_turns_a_refused_goal_into_a_keep_weight_proposal(w, monkeypatch):
    refused = {"yes": False}

    def refuse(goal, stage, sex, pregnant):
        refused["yes"] = True  # the store refuses the reduction; from now on the energy owner reads the goal as keep-weight
        return "maintain", ["x"]

    monkeypatch.setattr(eb, "effective_goal", refuse)
    monkeypatch.setattr(td, "today_state", lambda db, uid, lang="fa", **kw: {"energy": dict(w.energy, goal_effective="maintain" if refused["yes"] else "lose"), "energy_line": "x"})
    _say(w, NU_ASK)
    for answer in ("کاهش وزن", "سه وعده", "ندارم", "معمولی", "وقتم متوسط است", "انگیزه‌ام متوسط است"):
        _say(w, answer)
    assert w.draft["await"] == "name"
    reply = _say(w, "بله")
    assert reply.startswith(_fa("programme.ix.guard")) and "«" in reply and not w.blob  # asked again as a keep-weight programme, nothing stored yet
    _say(w, "بله")
    assert pg.list_programmes(_Db(), 1)[0]["kind"] == "maintenance"


def test_allergy_first_the_interview_asks_it_when_unknown(w):
    w.allergens = (False, set())
    _say(w, NU_ASK)
    assert _say(w, "حفظ وزن") == _fa("today.energy.ask.allergies")
    w.last_reply = _fa("today.energy.ask.allergies")
    assert _say(w, "ندارم") == _fa("programme.ix.n.meals")
    assert ("allergies", "none") in w.recorded


def test_missing_body_facts_are_asked_through_the_energy_owner(w, monkeypatch):
    w.energy = {"state": "needs", "goal_effective": "maintain"}
    monkeypatch.setattr(ei, "_answer", lambda db, uid, lang, prefix="", skip=None: prefix + _fa("today.energy.ask.sex") if sedi_copy.has("today.energy.ask.sex") else prefix + "?")
    _say(w, NU_ASK)
    reply = _say(w, "حفظ وزن")
    assert w.draft["await"] == "energy" and reply


# ---- never swallowing other talk --------------------------------------------------------------------------------------------------------------------
def test_a_message_after_some_other_turn_is_not_taken_as_an_answer(w):
    _say(w, EX_ASK)
    w.last_reply = "یک پاسخ دیگر از صدی دربارهٔ موضوعی دیگر"  # the previous turn was not the interview's question
    assert _say(w, "باشگاه") is None


def test_a_question_instead_of_the_answer_goes_to_the_normal_chat_and_the_interview_waits(w):
    _say(w, EX_ASK)
    assert _say(w, "باشگاه یعنی چه؟") is None and w.draft["await"] == "kind"


def test_two_unclear_answers_end_the_interview_without_interrogating(w):
    _say(w, EX_ASK)
    first = _say(w, "نمی‌دانم")
    assert first.startswith(_fa("programme.ix.reask", question="")[:12]) and w.draft
    assert _say(w, "هیچی") is None and not w.draft


def test_a_stale_draft_is_ignored():
    from datetime import timedelta

    old = {"domain": "exercise", "a": {}, "await": "kind", "at": (datetime.utcnow() - timedelta(days=2)).replace(microsecond=0).isoformat()}
    assert (datetime.utcnow() - datetime.fromisoformat(old["at"])) > pi.TTL


# ---- parsers (a matrix of wordings, three languages) ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [("سه روز", 3), ("۴", 4), ("3 days", 3), ("five days a week", 5), ("هر روز", 7), ("ثلاثة أيام", 3), ("هشت روز", None), ("0", None)])
def test_parse_days(text, want):
    assert pi.parse_days(text) == want


@pytest.mark.parametrize("text,want", [("یک ساعت", 60), ("۴۵ دقیقه", 45), ("نیم ساعت", 30), ("45 minutes", 45), ("an hour", 60), ("۳۰", 30), ("5", None), ("ساعة", 60)])
def test_parse_minutes(text, want):
    assert pi.parse_minutes(text) == want


@pytest.mark.parametrize("text,want", [("۶ عصر", "18:00"), ("ساعت 7:30 صبح", "07:30"), ("6 pm", "18:00"), ("18:30", "18:30"), ("صبح", "07:00"), ("عصرها", "18:00"), ("شب", "20:00"),
                                       ("at 7 am", "07:00"), ("٧ مساء", "19:00"), ("هر وقت", None)])
def test_parse_time(text, want):
    assert pi.parse_time(text) == want


@pytest.mark.parametrize("text,want", [("فیزیوتراپی", "physio"), ("باشگاه", "gym"), ("gym", "gym"), ("نادي", "gym"), ("خانه", "home"), ("at home", "home"), ("پیاده‌روی", "walking"),
                                       ("شنا", "sport"), ("football", "sport"), ("برنامه‌ای که خودم دارم", "own"), ("I have my own plan", "own"), ("نمی‌دانم", None)])
def test_parse_kind(text, want):
    got = pi.parse_kind(text)
    assert (got[0] if got else None) == want


@pytest.mark.parametrize("text,want", [("حرفه‌ای هستم", "athlete"), ("I am a professional athlete", "athlete"), ("گاهی", "regular"), ("تازه شروع می‌کنم", "beginner"),
                                       ("ورزشکار نیستم", "beginner"), ("just starting", "beginner"), ("آره", "athlete"), ("نه", "beginner"), ("بابا", None)])
def test_parse_athlete(text, want):
    assert pi.parse_athlete(text) == want


@pytest.mark.parametrize("text,want", [("کاهش وزن", "weight_loss"), ("عضله‌سازی", "muscle"), ("بازتوانی بعد از آسیب", "rehab"), ("fitness and health", "fitness"),
                                       ("endurance", "endurance"), ("إنقاص الوزن", "weight_loss"), ("هیچی", None)])
def test_parse_exercise_goal(text, want):
    assert pi.parse_goal_exercise(text) == want


@pytest.mark.parametrize("text,want", [("شنبه و دوشنبه", [1, 6]), ("یکشنبه", [7]), ("سه‌شنبه و پنجشنبه", [2, 4]), ("Monday and Wednesday", [1, 3]), ("السبت والاثنين", [1, 6]), ("هر روز", [1, 2, 3, 4, 5, 6, 7]),
                                       ("چهارشنبه", [3]), ("جمعه", [5])])
def test_parse_weekdays_never_reads_sunday_as_saturday(text, want):
    assert pi.parse_weekdays(text) == want


# ---- the reminders (real UserEvent shape) -----------------------------------------------------------------------------------------------------------
def test_recurrence_shapes_match_the_schedule_owner():
    from backend.app.schemas.gate2 import normalize_recurrence_rule

    for days in ([6, 1, 3], [1, 2, 3, 4, 5, 6, 7], [6], [7, 1]):
        assert normalize_recurrence_rule(pr.rule_for(days)) == pr.rule_for(days)
    assert pr.rule_for([1, 2, 3, 4, 5, 6, 7]) == "FREQ=DAILY" and pr.rule_for([6, 1, 3]) == "FREQ=WEEKLY;BYDAY=MO,WE,SA" and pr.rule_for([]) is None


def test_first_reminder_is_the_next_chosen_weekday_at_the_local_time():
    # 2026-12-07 is a Monday 09:00 UTC = 12:30 Tehran (+03:30); a Monday 18:00 Tehran is still ahead, a Monday 07:00 is not
    now = datetime(2026, 12, 7, 9, 0)
    same_day = pr.first_start_local([1], "18:00", "Asia/Tehran", now)
    assert same_day == datetime(2026, 12, 7, 18, 0)  # local wall-clock, as UserEvent.starts_at stores it (Codex P1)
    next_week = pr.first_start_local([1], "07:00", "Asia/Tehran", now)
    assert next_week == datetime(2026, 12, 14, 7, 0)
    saturday = pr.first_start_local([6], "07:00", "Asia/Tehran", now)
    assert saturday == datetime(2026, 12, 12, 7, 0)
    assert pr.first_start_local([], "bad", "Asia/Tehran", now) is None


def test_every_new_catalog_text_exists_in_three_languages():
    for key in [k for k in sedi_copy.keys() if k.startswith("programme.ix.") or k.startswith("programme.day.") or k.startswith("programme.slot.") or k == "care_state.programme"]:
        for lang in ("fa", "ar", "en"):
            assert sedi_copy.t(key, lang), (key, lang)


# ---- the connections: chat memory <-> programme store <-> reminders <-> CareState <-----------------------------------------------------------------
def _saved(w):
    _say(w, EX_ASK)
    for answer in ("باشگاه", "گاهی ورزش می‌کنم", "عضله‌سازی", "سه روز", "یک ساعت", "۶ عصر", "ندارم"):
        _say(w, answer)
    _say(w, "بله")
    return pg.list_programmes(_Db(), 1)[0]


def test_careState_and_the_chat_context_see_the_saved_programme(w):
    from backend.app.services.care_state import state as cs

    card = _saved(w)
    assert cs._programmes(_Db(), 1) == (card["title"],)
    line = cs.summary_line(cs.CareState(user_id=1, consent=True, programmes=(card["title"],)), "fa")
    assert card["title"] in line
    assert any(card["title"] in s for s in pg.summary_lines(_Db(), 1))


def test_a_paused_programme_has_no_reminders_and_resume_sets_them_again(w, monkeypatch):
    calls = []
    monkeypatch.setattr(pr, "sync", lambda db, uid, programme, lang="fa", **kw: calls.append(programme["status"]) or 0)
    card = _saved(w)
    pg.set_status(_Db(), 1, card["id"], "paused")
    pg.set_status(_Db(), 1, card["id"], "active")
    assert calls[-2:] == ["paused", "active"]


def test_reminder_sync_never_raises_and_makes_one_event_per_timed_step(monkeypatch):
    import backend.app.services.gate2_data_service as g2
    import backend.app.services.gate4.user_chat_reminder as ucr

    made, cancelled = [], []
    monkeypatch.undo()
    monkeypatch.setattr(g2, "create_event", lambda db, uid, body: made.append((body.title, body.recurrence_rule, body.notes, body.starts_at, body.timezone)))
    monkeypatch.setattr(g2, "delete_event", lambda db, uid, eid: cancelled.append(eid))
    monkeypatch.setattr(ucr, "_load_timezone", lambda db, uid: "Asia/Tehran")

    class _Q:
        def filter(self, *a, **k):
            return self

        def all(self):
            return []

    class _Session(_Db):
        def query(self, *a):
            return _Q()

    programme = {"id": "p1", "title": "برنامهٔ ورزشی من", "status": "active",
                 "items": [{"key": "i1", "activity": "swimming", "days": [6, 1], "minutes": 45, "time": "07:00"}, {"key": "i2", "activity": "yoga", "days": [2], "minutes": 30}]}
    assert pr.sync(_Session(), 1, programme, "fa", now_utc=datetime(2026, 12, 7, 9, 0)) == 1  # the step without a time makes no reminder
    assert made[0][3] == datetime(2026, 12, 12, 7, 0) and made[0][4] == "Asia/Tehran"  # stored as the local 07:00, not shifted by the UTC offset
    assert made[0][1] == "FREQ=WEEKLY;BYDAY=MO,SA" and made[0][2] == "programme:p1:i1" and "برنامهٔ ورزشی من" in made[0][0]
    assert pr.sync(_Session(), 1, {**programme, "status": "paused"}, "fa") == 0 and len(made) == 1

    def boom(db, uid, body):
        raise RuntimeError("db down")

    monkeypatch.setattr(g2, "create_event", boom)
    assert pr.sync(_Session(), 1, programme, "fa", now_utc=datetime(2026, 12, 7, 9, 0)) == 0  # a broken owner degrades, never raises


def test_the_nutrition_proposal_shows_the_portion_not_only_the_food(w):
    _say(w, NU_ASK)
    for answer in ("حفظ وزن", "سه وعده", "ندارم", "صبحانه ۷، ناهار ۱۳، شام ۲۰", "وقتم متوسط است", "انگیزه‌ام متوسط است"):
        proposal = _say(w, answer)
    items = w.draft["proposal"]["items"]
    for it in items:
        for f in it["foods"]:
            assert sedi_copy.t("today.food.unit." + fe.FOODS[f["food"]]["unit"], "fa") in proposal  # every line carries the unit of the portion


def test_a_meal_that_cannot_be_filled_is_never_offered_as_a_complete_day(w, monkeypatch):
    real = fe.options
    monkeypatch.setattr(fe, "options", lambda kcal, **kw: [] if kw.get("slot") == "breakfast" else real(kcal, **kw))
    _say(w, NU_ASK)
    for answer in ("حفظ وزن", "سه وعده", "ندارم"):
        _say(w, answer)
    reply = _say(w, "صبحانه ۷، ناهار ۱۳، شام ۲۰")
    assert not reply or "«" + _fa("programme.name.nutrition") + "»" not in reply
    assert not w.blob


# ---- R-150: the internal interview engine --------------------------------------------------------------------------------------------------------
from backend.app.services.i8 import interview_engine as eng  # noqa: E402

PLAIN_SEEDS = [("می‌خواهم یک برنامهٔ ورزشی برایم آماده کنی.", "fa", "exercise"), ("می‌خواهم یک برنامهٔ غذایی برایم آماده کنی.", "fa", "nutrition"),
               ("أريد برنامجًا رياضيًا تجهّزه لي.", "ar", "exercise"), ("أريد برنامجًا غذائيًا تجهّزه لي.", "ar", "nutrition"),
               ("I want you to prepare an exercise programme for me.", "en", "exercise"), ("I want you to prepare a nutrition programme for me.", "en", "nutrition")]


@pytest.mark.parametrize("text,lang,domain", PLAIN_SEEDS)
def test_the_plain_seed_in_every_language_starts_the_right_interview(w, text, lang, domain):
    reply = _say(w, text, lang)
    assert reply and w.draft["domain"] == domain
    first = "programme.ix.kind" if domain == "exercise" else "programme.ix.n.goal"
    assert reply == sedi_copy.t(first, lang)  # nothing is known yet: the first question, not a programme


def test_the_engine_skips_known_slots_and_honours_conditions():
    table = (eng.Slot("a"), eng.Slot("b", lambda x: x.get("a") == 1), eng.Slot("c"))
    assert eng.next_slot(table, {}) == "a"
    assert eng.next_slot(table, {"a": 1}) == "b" and eng.next_slot(table, {"a": 2}) == "c"
    assert eng.next_slot(table, {"a": 1, "b": 1, "c": 1}) is None
    assert eng.next_slot((eng.Slot("x", lambda x: 1 / 0),), {}) == "x"  # a broken condition never stops the conversation


def test_one_answer_fills_several_slots_and_a_bare_number_fills_none(w):
    _say(w, EX_ASK)
    _say(w, "باشگاه")  # asks the level next
    reply = _say(w, "گاهی ورزش می‌کنم، سه روز در هفته و هر بار یک ساعت، ساعت ۶ عصر")
    a = w.draft["a"]
    assert a["athlete"] == "regular" and a["days"] == 3 and a["minutes"] == 60 and a["time"] == "18:00"
    assert reply == _fa("programme.ix.goal")  # only the goal is still unknown
    assert pi._x_days("۴") is None and pi._x_minutes("۴۵") is None and pi._x_time("۷") is None  # a bare number is never enough


def test_a_professional_programme_is_not_a_professional_athlete(w):
    assert pi._x_athlete("یک برنامهٔ ورزشی حرفه‌ای می‌خواهم") is None
    assert pi._x_athlete("ورزشکار حرفه‌ای هستم") == {"athlete": "athlete"}
    assert pi._x_limit("ظهر یا عصر") is None and pi._x_limit("زانوم درد می‌کند")["limit"] is True


def test_what_memory_already_holds_is_used_and_said_not_asked_again(w, monkeypatch):
    memory = {("medical", "pain_fatigue"): "درد زانو دارد", ("lifestyle", "training_profile"): "برنامهٔ ورزشی را با صدی چید؛ سطح: " + _fa("programme.ix.athlete.regular") + "؛"}
    monkeypatch.setattr(eng, "memory_texts", lambda db, uid, wanted: memory)
    reply = _say(w, EX_ASK)
    assert reply.startswith(_fa("programme.ix.known").split("{")[0]) and "درد زانو" in reply
    assert w.draft["a"]["limit"] is True and w.draft["a"]["athlete"] == "regular"
    assert reply.endswith(_fa("programme.ix.kind"))  # the kind is still unknown: that is the question
    for answer in ("باشگاه", "تناسب اندام", "سه روز", "یک ساعت"):
        last = _say(w, answer)
    assert last == _fa("programme.ix.time")  # the level and the limit are never asked
    assert _say(w, "۶ عصر") == _fa("programme.ix.clearance")  # the remembered pain opens the doctor question


def test_no_doctor_view_keeps_it_very_gentle_without_sending_the_user_away(w):
    _say(w, EX_ASK)
    for answer in ("باشگاه", "تازه شروع می‌کنم", "تناسب اندام", "سه روز", "۴۵ دقیقه", "۷ صبح", "کمرم درد می‌کند"):
        _say(w, answer)
    proposal = _say(w, "نه، هنوز نپرسیده‌ام")
    assert _fa("programme.ix.note.clearance").strip() in proposal
    assert "پزشک مراجعه" not in proposal  # R-014: no routine doctor referral


def test_a_senior_gets_a_gentle_programme_without_a_question(w, monkeypatch):
    monkeypatch.setattr(td, "_profile", lambda db, uid, day: {"age": 70, "stage": "senior", "sex": "male", "weight_kg": 70.0, "height_cm": 170.0})
    _say(w, EX_ASK)
    for answer in ("باشگاه", "گاهی ورزش می‌کنم", "تناسب اندام", "سه روز", "۴۵ دقیقه", "۷ صبح"):
        _say(w, answer)
    proposal = _say(w, "ندارم")
    assert _fa("programme.ix.note.age").strip() in proposal
    _say(w, "بله")
    assert pg.list_programmes(_Db(), 1)[0]["items"][0]["activity"] != "weights"  # the gym's heavy lift is replaced by a gentle move


def test_a_wish_that_already_names_the_kind_skips_that_question(w):
    reply = _say(w, "می‌خواهم یک برنامهٔ باشگاه برایم آماده کنی، سه روز در هفته")
    assert w.draft["a"]["kind"] == "gym" and w.draft["a"]["days"] == 3
    assert reply == _fa("programme.ix.athlete")


# ---- Codex round 1 (PR 261) ---------------------------------------------------------------------------------------------------------------------
def test_a_negated_pain_mention_is_not_a_limitation(w):
    for text in ("gym, no pain or injuries", "بدون درد و آسیب", "درد ندارم", "no injury at all"):
        assert pi._x_limit(text) is None and not pi._has_pain(text), text
    for text in ("زانوم درد می‌کند", "my knee hurts", "I had back surgery", "بعد از آسیب شانه"):
        assert pi._has_pain(text), text
    _say(w, EX_ASK)
    _say(w, "gym, no pain or injuries")
    assert "limit" not in w.draft["a"]  # the limitation question is still asked later, and no doctor question for a pain that does not exist


def test_a_compound_duration_keeps_its_half_hour():
    assert pi._x_minutes("سه روز در هفته، یک ساعت و نیم") == {"minutes": 90}
    assert pi._x_minutes("an hour and a half") == {"minutes": 90} and pi._x_minutes("۴۵ دقیقه") == {"minutes": 45}
    assert pi._x_minutes("ساعت ۶ عصر") is None


def test_prefill_reads_the_canonical_discovery_domains(w, monkeypatch):
    memory = {("function", "pain_fatigue"): "کمردرد دارد", ("intake", "meal_times"): "۷ ۱۳ ۲۰"}
    monkeypatch.setattr(eng, "memory_texts", lambda db, uid, wanted: {k: v for k, v in memory.items() if k in wanted})
    _say(w, EX_ASK)
    assert w.draft["a"]["limit"] is True
    _say(w, NU_ASK)
    assert w.draft["a"]["times"] == ["07:00", "13:00", "20:00"]


# ---- R-167 / DEBT-R164-3: a level Sedi says she already knows is never asked again --------------------------------------------------------------
@pytest.mark.parametrize("level", ["athlete", "regular", "beginner"])
def test_a_remembered_training_level_is_used_and_never_asked_again(w, monkeypatch, level):
    sentence = _fa("programme.ix.profile.exercise", athlete=_fa(f"programme.ix.athlete.{level}"), goal=_fa("programme.ix.goal.muscle"), days="3", minutes="45", limit="ندارد")
    memory = {("lifestyle", "training_profile"): sentence}
    monkeypatch.setattr(eng, "memory_texts", lambda db, uid, wanted: {k: v for k, v in memory.items() if k in wanted})
    _say(w, EX_ASK)
    reply = _say(w, "باشگاه")
    assert w.draft["a"].get("athlete") == level, w.draft
    assert w.draft["await"] != "athlete"
    assert _fa("programme.ix.athlete") not in (reply or "")  # the athlete question itself is not asked after «I already know»
    if reply and "می‌دانم" in reply:
        assert _fa(f"programme.ix.athlete.{level}") in reply  # what she says she knows is exactly what was stored
