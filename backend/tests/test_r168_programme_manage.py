"""R-168 (Javad 2026-12-09): the chat manages an EXISTING programme - delete (soft, «bring it back»), rename, pause / resume, change the time / days, edit as a conversation -
and a stale interview draft never hijacks a message. DB-less: the programme store, the I6 draft / pending state, the ledger and the reminders are small fakes."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import programme_manage as pmg
from backend.app.services.i8 import programme_reminders as pr
from backend.app.services.i8 import programmes as pg
from backend.app.services.i8 import today as td

TODAY = date(2026, 12, 9)


class _Db:
    def commit(self):
        return None

    def rollback(self):
        return None


def _exercise(pid="p1", title="تمرینات صبحگاهی", time="07:00"):
    return {"id": pid, "domain": "exercise", "kind": "home", "title": title, "status": "active", "created_day": "2026-12-01", "skips": [],
            "created_at": "2026-12-01T00:00:00", "updated_at": "2026-12-05T00:00:00", "feedback": [],
            "items": [{"key": "i1", "activity": "stretching", "days": [1, 3, 5], "minutes": 5, "time": time},
                      {"key": "i2", "activity": "home_workout", "days": [1, 3, 5], "minutes": 15, "time": None}]}


def _nutrition(pid="m1", title="غذای سالم"):
    return {"id": pid, "domain": "nutrition", "kind": "maintenance", "title": title, "status": "active", "created_day": "2026-12-01", "skips": [],
            "created_at": "2026-12-02T00:00:00", "updated_at": "2026-12-08T00:00:00", "feedback": [],
            "items": [{"key": "i1", "slot": "breakfast", "days": [1, 2, 3], "time": "08:00", "foods": []},
                      {"key": "i2", "slot": "dinner", "days": [1, 2, 3], "time": "20:00", "foods": []}]}


class _World:
    def __init__(self):
        self.blob = {"v": 1, "items": []}
        self.draft, self.pending, self.ledger, self.synced = {}, {}, [], []


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(pg, "_stored", lambda db, uid: world.blob)
    monkeypatch.setattr(pg, "_write", lambda db, uid, blob: world.blob.update(blob))
    monkeypatch.setattr(pg, "_event", lambda db, uid, event_type, source_id, meta, channel: world.ledger.append((meta.get("action"), meta.get("programme_id"))))
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: TODAY)
    monkeypatch.setattr(pr, "sync", lambda db, uid, programme, lang="fa", **kw: world.synced.append((programme["id"], programme["status"])) or 0)
    monkeypatch.setattr(pi, "_read", lambda db, uid: dict(world.draft))
    monkeypatch.setattr(pi, "_write", lambda db, uid, draft: world.draft.clear() or world.draft.update(draft, at="now"))
    monkeypatch.setattr(pi, "_clear", lambda db, uid: world.draft.clear())
    monkeypatch.setattr(pmg, "_read_pending", lambda db, uid: dict(world.pending))
    monkeypatch.setattr(pmg, "_write_pending", lambda db, uid, data: world.pending.clear() or world.pending.update(data, at="now"))
    monkeypatch.setattr(pmg, "_clear_pending", lambda db, uid: world.pending.clear())
    return world


def _put(w, *cards):
    w.blob = {"v": 1, "items": [dict(c) for c in cards]}


def _say(text, lang="fa"):
    return pmg.handle(_Db(), 1, text, lang)


def _card(w, pid):
    return next(p for p in w.blob["items"] if p["id"] == pid)


def _t(key, lang="fa", **kw):
    return sedi_copy.t(key, lang, **kw)


# ---- delete ----------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,lang", [
    ("برنامه را پاک کن", "fa"), ("برنامه‌ام رو حذف کن", "fa"), ("این برنامه رو دور بریز", "fa"), ("برنامه تمرینم رو پاکش کن", "fa"),
    ("میتونی برنامه رو حذف کنی؟", "fa"), ("delete my plan", "en"), ("please remove the programme", "en"), ("احذف البرنامج", "ar"),
])
def test_a_delete_sentence_deletes_the_only_programme_softly(w, text, lang):
    _put(w, _exercise())
    reply = _say(text, lang)
    assert reply == _t("programme.manage.deleted", lang, title="تمرینات صبحگاهی")
    card = _card(w, "p1")
    assert card["status"] == "archived" and card["deleted_at"]  # soft: the card and its history stay
    assert ("archived", "p1") in w.ledger and ("p1", "archived") in w.synced  # the I7 timeline row and the reminders follow


def test_delete_with_two_programmes_asks_once_then_understands_a_number(w):
    _put(w, _exercise(), _nutrition())
    reply = _say("برنامه را پاک کن")
    assert reply.startswith(_t("programme.manage.which", names="").split("\n")[0]) and w.pending["action"] == "delete"
    assert "1)" in reply and "2)" in reply
    names = reply.splitlines()
    second = next(l for l in names if l.startswith("2)"))[3:]
    done = _say("2")
    assert done == _t("programme.manage.deleted", title=second) and not w.pending
    assert [p["title"] for p in w.blob["items"] if p["status"] == "archived"] == [second]


def test_the_domain_word_picks_the_target_without_asking(w):
    _put(w, _exercise(), _nutrition())
    reply = _say("برنامه غذایی را حذف کن")
    assert reply == _t("programme.manage.deleted", title="غذای سالم") and _card(w, "m1")["status"] == "archived" and _card(w, "p1")["status"] == "active"


def test_the_name_picks_the_target(w):
    _put(w, _exercise(title="تمرینات صبحگاهی"), _exercise("p2", title="تمرین خانگی فیزیو"))
    reply = _say("برنامه صبحگاهی را پاک کن")
    assert reply == _t("programme.manage.deleted", title="تمرینات صبحگاهی") and _card(w, "p2")["status"] == "active"


def test_this_one_means_the_programme_touched_last(w):
    _put(w, _exercise(), _nutrition())  # the nutrition card has the newer updated_at
    reply = _say("همین برنامه را پاک کن")
    assert reply == _t("programme.manage.deleted", title="غذای سالم")


def test_a_wrong_answer_to_which_lets_the_message_flow_on(w):
    _put(w, _exercise(), _nutrition())
    _say("برنامه را پاک کن")
    assert _say("امروز هوا خوب است") is None and not w.pending
    assert all(p["status"] == "active" for p in w.blob["items"])


def test_nothing_to_delete_is_said_kindly(w):
    assert _say("برنامه را پاک کن") == _t("programme.manage.none")


def test_delete_and_build_another_starts_the_new_interview_in_the_same_reply(w):
    _put(w, _exercise())
    reply = _say("برنامه ورزشی را پاک کن و می‌خواهم یک برنامه ورزشی جدید بسازی")
    assert reply.startswith(_t("programme.manage.deleted", title="تمرینات صبحگاهی")) and _card(w, "p1")["status"] == "archived"
    assert w.draft.get("domain") == "exercise"  # the interview of the new one is open


# ---- restore ---------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,lang", [("برگردانش", "fa"), ("پشیمان شدم، برنامه را برگردان", "fa"), ("bring it back", "en"), ("restore my programme", "en"), ("أعد البرنامج", "ar")])
def test_a_deleted_programme_comes_back_with_its_history(w, text, lang):
    _put(w, _exercise())
    _say("برنامه را پاک کن")
    reply = _say(text, lang)
    assert reply == _t("programme.manage.restored", lang, title="تمرینات صبحگاهی")
    assert _card(w, "p1")["status"] == "active" and "deleted_at" not in _card(w, "p1")


def test_restore_words_alone_are_no_request_when_nothing_was_deleted(w):
    _put(w, _exercise())
    assert _say("این متن را برگردان به انگلیسی") is None
    assert _say("برگردانش") is None


# ---- rename ----------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,lang,name", [
    ("اسم برنامه را «تمرین صبح» بگذار", "fa", "تمرین صبح"), ("اسم برنامه رو به ورزش روزانه تغییر بده", "fa", "ورزش روزانه"),
    ("اسمش رو ورزش روزانه بذار", "fa", "ورزش روزانه"), ("rename the programme to Morning Flow", "en", "Morning Flow"),
])
def test_rename_with_the_new_name_in_the_sentence(w, text, lang, name):
    _put(w, _exercise())
    assert _say(text, lang) == _t("programme.manage.renamed", lang, title=name) and _card(w, "p1")["title"] == name
    assert ("renamed", "p1") in w.ledger


def test_rename_without_a_name_asks_and_the_next_message_is_the_name(w):
    _put(w, _exercise())
    assert _say("اسم برنامه را عوض کن") == _t("programme.manage.rename.ask", title="تمرینات صبحگاهی")
    assert _say("ورزش صبحانه") == _t("programme.manage.renamed", title="ورزش صبحانه") and _card(w, "p1")["title"] == "ورزش صبحانه"


def test_rename_to_a_taken_name_is_refused_kindly(w):
    _put(w, _exercise(title="صبحگاهی"), _exercise("p2", title="عصرگاهی"))
    assert _say("اسم برنامه عصرگاهی را «صبحگاهی» بگذار") == _t("programme.manage.rename.taken", title="صبحگاهی") and _card(w, "p2")["title"] == "عصرگاهی"


def test_the_name_slot_of_a_new_interview_is_not_a_rename(w):
    _put(w, _exercise())
    w.draft.update({"domain": "exercise", "await": "name", "a": {}, "at": "now"})
    assert _say("اسم برنامه را صبحگاهی بگذار") is None and _card(w, "p1")["title"] == "تمرینات صبحگاهی"


# ---- pause / resume --------------------------------------------------------------------------------------------------------------------------------
def test_pause_then_resume(w):
    _put(w, _exercise())
    assert _say("برنامه را موقتاً متوقف کن") == _t("programme.manage.paused", title="تمرینات صبحگاهی") and _card(w, "p1")["status"] == "paused"
    assert _say("برنامه را ادامه بده") == _t("programme.manage.resumed", title="تمرینات صبحگاهی") and _card(w, "p1")["status"] == "active"
    assert [s for _i, s in w.synced] == ["paused", "active"]


# ---- change the time / days ------------------------------------------------------------------------------------------------------------------------
def test_a_new_time_moves_the_timed_step_and_resyncs_the_reminders(w):
    _put(w, _exercise())
    reply = _say("ساعت برنامه را ۶:۳۰ صبح تغییر بده")
    assert reply == _t("programme.manage.time.changed", title="تمرینات صبحگاهی", time="06:30")
    assert _card(w, "p1")["items"][0]["time"] == "06:30" and _card(w, "p1")["items"][1]["time"] is None and ("p1", "active") in w.synced


def test_new_days_apply_to_every_step(w):
    _put(w, _exercise())
    reply = _say("روزهای برنامه را فقط شنبه و دوشنبه کن")
    days = _t("programme.manage.weekdays").split("|")
    assert reply == _t("programme.manage.days.changed", title="تمرینات صبحگاهی", days="، ".join([days[0], days[5]]))
    assert [it["days"] for it in _card(w, "p1")["items"]] == [[1, 6], [1, 6]]


def test_a_meal_time_change_names_the_meal(w):
    _put(w, _nutrition())
    reply = _say("ساعت صبحانه برنامه غذایی را ۹ صبح کن")
    assert reply == _t("programme.manage.time.changed", title="غذای سالم", time="09:00")
    items = _card(w, "m1")["items"]
    assert items[0]["time"] == "09:00" and items[1]["time"] == "20:00"


def test_a_time_change_on_a_programme_with_several_times_asks_which(w):
    _put(w, _nutrition())
    assert _say("ساعت برنامه غذایی را ۹ صبح کن") == _t("programme.manage.time.which")
    assert [it["time"] for it in _card(w, "m1")["items"]] == ["08:00", "20:00"]


# ---- edit as a conversation ------------------------------------------------------------------------------------------------------------------------
def test_edit_asks_what_to_change_and_an_unclear_answer_rebuilds_with_the_user(w, monkeypatch):
    _put(w, _exercise())
    assert _say("برنامه را اصلاح کنیم") == _t("programme.manage.edit.ask", title="تمرینات صبحگاهی") and w.pending["action"] == "edit"
    started = []

    def begin(db, uid, domain, text, lang, bundle=None):
        started.append(domain)
        w.draft.update({"domain": domain, "await": "kind", "a": {}, "at": "now"})
        return "QUESTION"

    monkeypatch.setattr(pi, "_begin", begin)
    reply = _say("حرکات سخت تر باشه")
    assert started == ["exercise"] and w.draft.get("replaces") == "p1"
    assert reply.endswith("QUESTION") and reply.startswith(_t("programme.manage.rebuild"))


def test_edit_answered_with_a_time_is_applied(w):
    _put(w, _exercise())
    _say("برنامه را ویرایش کنیم")
    assert _say("ساعتش را ۷ و نیم صبح کن") == _t("programme.manage.time.changed", title="تمرینات صبحگاهی", time="07:30")


# ---- never a hijack --------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "برنامه ورزشی من چیست؟", "امروز چه تمرینی دارم", "سلام صدی", "برنامه را دوست دارم", "دیروز برنامه را انجام دادم", "این عکس را حذف کن", "یک پیام را پاک کن",
    "what is my plan?", "how do I delete a file", "باید تمرین کنم", "برنامه‌ام چطور است؟",
])
def test_ordinary_talk_is_left_alone(w, text):
    _put(w, _exercise())
    assert _say(text) is None and _card(w, "p1")["status"] == "active"


def test_a_failed_change_says_so(w, monkeypatch):
    _put(w, _exercise())

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(pg, "_replace", boom)
    assert _say("برنامه را پاک کن") == _t("programme.manage.failed")


# ---- the owner (programmes.py) ---------------------------------------------------------------------------------------------------------------------
def test_owner_rename_delete_restore_and_retime(w):
    _put(w, _exercise())
    db = _Db()
    assert pg.rename(db, 1, "p1", "  نام تازه ")["title"] == "نام تازه"
    with pytest.raises(pg.ProgrammeError):
        pg.rename(db, 1, "p1", "   ")
    with pytest.raises(pg.ProgrammeError):
        pg.rename(db, 1, "nope", "x")
    with pytest.raises(pg.ProgrammeError):
        pg.retime(db, 1, "p1", time="25:99")
    with pytest.raises(pg.ProgrammeError):
        pg.retime(db, 1, "p1", days=[9])
    with pytest.raises(pg.ProgrammeError):
        pg.retime(db, 1, "p1")
    pg.delete(db, 1, "p1")
    assert pg.list_programmes(db, 1, now=datetime(2026, 12, 9)) == []  # a deleted programme is in no list
    assert pg.deleted_recently(db, 1)["id"] == "p1"
    pg.restore(db, 1, "p1")
    assert _card(w, "p1")["status"] == "active" and pg.deleted_recently(db, 1) is None


def test_owner_deleted_recently_forgets_after_a_day(w):
    _put(w, _exercise())
    pg.delete(_Db(), 1, "p1", now=datetime.utcnow() - timedelta(hours=30))
    assert pg.deleted_recently(_Db(), 1) is None


# ---- interview draft hygiene ----------------------------------------------------------------------------------------------------------------------
def test_an_interview_draft_left_for_hours_is_stale():
    assert pi.IDLE <= timedelta(hours=4) and pi.IDLE < pi.TTL


def test_offer_answered_by_a_long_unrelated_sentence_drops_the_offer(w, monkeypatch):
    w.draft.update({"domain": "nutrition", "await": "offer_ok", "a": {"mode": "breakfast"}, "tries": {}, "at": "now"})
    monkeypatch.setattr(pi, "_asked", lambda reply: True)  # the previous Sedi turn was the offer
    reply = pi.handle(_Db(), 1, "راستی دیروز با دوستانم رفتیم کوه و خیلی خوش گذشت و عکس گرفتیم", "fa")
    assert reply is None and not w.draft


# ---- no false action claim (the model never claims what the manager did not do) -----------------------------------------------------------------------
from backend.app.services.intelligence import grounding_guard as gg  # noqa: E402


@pytest.mark.parametrize("reply,lang", [
    ("باشه، برنامه را کنار می‌گذارم.", "fa"), ("برنامه‌ات را پاک کردم.", "fa"), ("اسم برنامه را عوض کردم.", "fa"),
    ("I deleted your programme.", "en"), ("Done, I have removed the plan.", "en"), ("I'll set the programme aside.", "en"), ("حذفت البرنامج.", "ar"),
])
def test_a_false_programme_action_claim_is_replaced_by_how_to_ask(reply, lang):
    assert gg.strip_unverified_programme_claims(reply, lang) == sedi_copy.t("programme.manage.not_done", lang)


def test_other_sentences_stay_and_denials_are_accurate():
    mixed = "برنامه را پاک کردم. امروز یک پیاده‌روی سبک خوب است."
    assert gg.strip_unverified_programme_claims(mixed, "fa") == "امروز یک پیاده‌روی سبک خوب است."
    assert gg.strip_unverified_programme_claims("I have not changed the plan yet.", "en") == "I have not changed the plan yet."
    assert gg.strip_unverified_programme_claims("Walking after dinner helps digestion.", "en") == "Walking after dinner helps digestion."


# ---- the exported file carries ALL done work -----------------------------------------------------------------------------------------------------------
from backend.app.services.status_report import builder, pdf, programme_report  # noqa: E402


def _history_world(w, monkeypatch, rows, skips=()):
    card = _exercise()
    card["created_day"] = "2026-12-01"  # a Tuesday; today is Wednesday 2026-12-09 (Mon/Wed/Fri programme)
    card["skips"] = [dict(s) for s in skips]
    _put(w, card)
    monkeypatch.setattr(pg, "_done_rows", lambda db, uid, p, a, b: [dict(r, _day=date.fromisoformat(r["day"])) for r in rows if a <= date.fromisoformat(r["day"]) <= b])
    monkeypatch.setattr(builder, "_has_read_consent", lambda db, uid: True)
    monkeypatch.setattr(pg, "view", lambda db, uid, programme, **kw: {**programme, "week": {}, "month": {}, "items": programme["items"]})
    monkeypatch.setattr(pg, "content_lines", lambda db, uid, lang=None, cards=None: ["plan"])
    return card


def test_history_lists_every_planned_day_since_the_programme_was_made(w, monkeypatch):
    card = _history_world(w, monkeypatch, rows=[
        {"day": "2026-12-02", "item": "i1", "minutes": 5, "energy_kcal": 12}, {"day": "2026-12-02", "item": "i2", "minutes": 15, "energy_kcal": 80},
        {"day": "2026-12-04", "item": "i1", "minutes": 5, "energy_kcal": 12},
        {"day": "2026-12-05", "item": "i2", "minutes": 20, "energy_kcal": 100},  # a Saturday: done on a day it was not planned
    ], skips=[{"day": "2026-12-04", "item": "i2", "reason": "tired"}])
    days = pg.history(_Db(), 1, card, today=TODAY)
    assert [d["day"] for d in days] == ["2026-12-02", "2026-12-04", "2026-12-05", "2026-12-07", "2026-12-09"]
    by_day = {d["day"]: {e["item"]: e for e in d["entries"]} for d in days}
    assert by_day["2026-12-02"]["i2"]["state"] == "done" and by_day["2026-12-02"]["i2"]["minutes"] == 15 and by_day["2026-12-02"]["i2"]["kcal"] == 80
    assert by_day["2026-12-04"]["i2"]["state"] == "skipped" and by_day["2026-12-04"]["i2"]["reason"] == "tired"
    assert by_day["2026-12-05"]["i2"]["state"] == "done"  # unplanned but done: kept
    assert by_day["2026-12-07"]["i1"]["state"] == "missed" and by_day["2026-12-09"]["i1"]["state"] == "today"


def test_the_programme_file_has_the_whole_history_in_every_language(w, monkeypatch):
    card = _history_world(w, monkeypatch, rows=[{"day": "2026-12-02", "item": "i2", "minutes": 15, "energy_kcal": 80}],
                          skips=[{"day": "2026-12-04", "item": "i1", "reason": "pain"}])
    for lang in ("fa", "ar", "en"):
        report = programme_report.build(_Db(), 1, "p1", lang)
        section = next(s for s in report["sections"] if s["key"] == "programme_history")
        texts = [ln["text"] for ln in section["lines"]]
        assert section["title"] == sedi_copy.t("report.section.programme_history", lang)
        assert "2026-12-02" in texts[0] and "2026-12-09" in texts[0]  # the summary spans the whole record (first planned day to today)
        assert any("2026-12-02" in t and "15" in t and "80" in t for t in texts)  # a done step carries minutes and energy
        assert any("2026-12-04" in t and sedi_copy.t("report.history.reason.pain", lang) in t for t in texts)  # a not-done step carries its reason
        assert all(len(t) < 400 for t in texts)
        assert pdf.render(report).startswith(b"%PDF")  # the file really renders with the history in it


def test_history_counts_in_the_summary_are_exact(w, monkeypatch):
    card = _history_world(w, monkeypatch, rows=[{"day": "2026-12-02", "item": "i1", "minutes": 5}], skips=[{"day": "2026-12-02", "item": "i2", "reason": "no_time"}])
    report = programme_report.build(_Db(), 1, "p1", "en")
    head = next(s for s in report["sections"] if s["key"] == "programme_history")["lines"][0]["text"]
    # 8 planned steps (Mon/Wed/Fri x 2 items): 1 done, 1 skipped, 2 are today's (not yet missed), 4 unrecorded
    assert "1 session(s) done" in head and "1 not done with a reason" in head and "4 left unrecorded" in head


# ---- Codex round 1 -------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,lang", [
    ("برنامه را حذف نکن", "fa"), ("برنامه رو پاک نکن لطفا", "fa"), ("نمی‌خوام برنامه رو پاک کنی", "fa"), ("هرگز برنامه را دور نریز", "fa"),
    ("don't delete my plan", "en"), ("do not remove the programme", "en"), ("never cancel my programme", "en"), ("لا تحذف البرنامج", "ar"),
    ("اسم برنامه را عوض نکن", "fa"), ("برنامه را متوقف نکن", "fa"), ("don't pause the plan", "en"),
])
def test_a_negated_command_never_runs(w, text, lang):
    _put(w, _exercise())
    assert _say(text, lang) is None and _card(w, "p1")["status"] == "active" and _card(w, "p1")["title"] == "تمرینات صبحگاهی"


def test_choosing_among_programmes_for_a_rename_renames_the_chosen_one_with_the_name_from_the_sentence(w):
    _put(w, _exercise(title="صبحگاهی"), _exercise("p2", title="عصرگاهی"))
    reply = _say("rename the programme to Morning Flow", "en")
    assert reply.startswith(_t("programme.manage.which", "en", names="").split("\n")[0]) and w.pending["stage"] == "which"
    assert _say("2", "en") == _t("programme.manage.renamed", "en", title="Morning Flow")
    titles = {p["id"]: p["title"] for p in w.blob["items"]}
    assert titles["p2"] == "Morning Flow" or titles["p1"] == "Morning Flow"
    assert "2" not in titles.values()  # never the literal «2» as a title


def test_choosing_among_programmes_for_an_edit_edits_the_chosen_one(w):
    _put(w, _exercise(title="صبحگاهی"), _exercise("p2", title="عصرگاهی"))
    _say("ساعت برنامه را ۶:۳۰ تغییر بده")
    assert w.pending["stage"] == "which"
    ids = list(w.pending["ids"])
    assert _say("2") == _t("programme.manage.time.changed", title=_card(w, ids[1])["title"], time="06:30")
    assert _card(w, ids[1])["items"][0]["time"] == "06:30" and _card(w, ids[0])["items"][0]["time"] == "07:00"


def test_the_meal_answer_completes_the_time_change_that_was_asked_for(w):
    _put(w, _nutrition())
    assert _say("ساعت برنامه غذایی را ۹ صبح کن") == _t("programme.manage.time.which")
    assert w.pending["stage"] == "slot" and w.pending["time"] == "09:00"
    assert _say("صبحانه") == _t("programme.manage.time.changed", title="غذای سالم", time="09:00")
    assert [it["time"] for it in _card(w, "m1")["items"]] == ["09:00", "20:00"]


def test_an_old_clock_time_answer_also_completes_it_and_other_words_do_not(w):
    _put(w, _nutrition())
    _say("ساعت برنامه غذایی را ۹ صبح کن")
    assert _say("امروز هوا خوب است") is None and not w.pending
    _say("ساعت برنامه غذایی را ۹ صبح کن")
    assert _say("ساعت ۲۰ را") == _t("programme.manage.time.changed", title="غذای سالم", time="09:00")
    assert [it["time"] for it in _card(w, "m1")["items"]] == ["08:00", "09:00"]
