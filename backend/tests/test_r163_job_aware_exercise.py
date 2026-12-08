"""R-163 (Javad 2026-12-08): job-aware and pain-aware light/daily exercise. Matrix (R-065): job wording x language, every job's moves exist in the move library,
regional moves per sore area (neck / back / knee / hip / shoulder / joints), the explained proposal (why for your job / your area / daily benefit), the work
question is asked once and never when memory already knows the work, and a sore area is NOT required."""
from __future__ import annotations

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import move_library as ml
from backend.app.services.i8 import programme_interview as pi
from backend.app.services.i8 import programme_job as pj
from backend.tests.test_d731_exercise_interview import Store, store, turn  # noqa: F401  (the same fake store harness)


@pytest.mark.parametrize(
    "text,job",
    [
        ("کارمندم و بیشتر پشت میز و کامپیوتر هستم", "desk"),
        ("برنامه‌نویس هستم", "desk"),
        ("I work at a desk all day", "desk"),
        ("أعمل خلف مكتب وحاسوب", "desk"),
        ("فروشنده‌ام و تمام روز سرپا هستم", "standing"),
        ("I am a teacher", "standing"),
        ("أنا بائع في محل", "standing"),
        ("راننده تاکسی هستم", "driver"),
        ("I drive a truck", "driver"),
        ("سائق تاكسي", "driver"),
        ("کارگر ساختمانی‌ام و کار بدنی سنگین دارم", "heavy"),
        ("I do heavy manual work", "heavy"),
        ("عمل شاق في البناء", "heavy"),
        ("پرستارم و شیفتی کار می‌کنم", "shift"),
        ("I work night shifts as a nurse", "shift"),
        ("أعمل بالورديات", "shift"),
        ("خانه‌دارم", "home"),
        ("I am a housewife", "home"),
        ("ربة منزل", "home"),
    ],
)
def test_job_wording_is_understood(text, job):
    assert pj.job_of(text) == job, text
    assert pj.parse_job(text)[0] == job


def test_any_plain_answer_is_accepted_and_unknown_work_keeps_the_generic_session():
    assert pj.parse_job("نانوایی دارم") == ("general", "نانوایی دارم") or pj.parse_job("نانوایی دارم")[0] in ("standing", "general")
    assert pj.parse_job("فرقی نمی‌کند") == ("general", "")
    assert pj.parse_job("it does not matter") == ("general", "")
    assert pj.parse_job("") is None


def test_every_job_move_is_a_real_library_move():
    for job, moves in pj.JOB_MOVES.items():
        for move_id in moves:
            assert move_id in ml.MOVES, (job, move_id)
    assert set(pj.JOB_MOVES) == {"desk", "standing", "driver", "heavy", "shift", "home"}


@pytest.mark.parametrize("area", ["neck", "back", "knee", "hip", "shoulder", "joints", "ankle", "wrist"])
def test_regional_moves_exist_for_each_sore_area_and_are_gentle(area):
    moves = pj.regional_moves({area})
    assert moves, area
    for move_id in moves:
        assert ml.MOVES[move_id][5] is True, (area, move_id)  # gentle only


def test_a_sensitive_area_removes_the_moves_that_load_it():
    for move_id in pj.regional_moves({"shoulder", "wrist"}, limit_areas={"wrist"}):
        assert "wrist" not in ml.MOVES[move_id][4]


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_why_texts_exist_in_every_language(lang):
    for job in pj.JOB_MOVES:
        assert sedi_copy.t(f"programme.job.why.{job}", lang).strip()
    for why in set(pj.AREA_WHY.values()):
        assert sedi_copy.t(f"programme.area.why.{why}", lang).strip()
    assert sedi_copy.t("programme.daily.benefit", lang).strip()
    assert sedi_copy.t("programme.ix.job", lang).strip()


def _base(**kw):
    a = {"kind": "home", "athlete": "beginner", "goal": "fitness", "days": 7, "minutes": 20, "time": "07:00"}
    a.update(kw)
    return a


def _moves(items):
    return [i.get("move") for i in items if i.get("move")]


def test_a_desk_job_without_any_pain_gets_desk_moves_and_the_minutes_are_filled():
    a = _base(job="desk")
    kind, items, _g = pi.build_exercise(a, "fa")
    moves = _moves(items)
    assert kind == "home" and moves
    assert set(moves) <= set(pj.JOB_MOVES["desk"]), moves
    assert {"chin_tuck", "neck_side_stretch"} & set(moves)
    assert sum(i.get("minutes", 0) for i in items) == 20  # the asked minutes are used
    stretch_days = [i["days"] for i in items if i.get("move") in ("chin_tuck", "neck_side_stretch")]
    assert stretch_days and all(len(d) == 7 for d in stretch_days)  # stretches every chosen day


@pytest.mark.parametrize(
    "text,expect",
    [
        ("گردن درد دارم", {"chin_tuck", "neck_isometric", "neck_side_stretch"}),
        ("زانو درد دارم", {"quad_set", "straight_leg_raise", "heel_slide", "wall_mini_squat", "standing_hamstring_curl"}),
        ("گودی کمر و دیسک کمر دارم", {"pelvic_tilt", "knee_to_chest", "prone_on_elbows"}),
        ("درد مفاصل دارم", {"quad_set", "straight_leg_raise", "heel_slide", "wall_mini_squat", "standing_hamstring_curl", "clamshell", "side_lying_leg_raise", "standing_hip_abduction"}),
        ("درد لگن دارم", {"clamshell", "side_lying_leg_raise", "standing_hip_abduction"}),
    ],
)
def test_a_sore_area_brings_its_own_gentle_moves(text, expect):
    a = _base(limit=True, limit_text=text, clearance="no")
    pi._absorb(text, a, skip=("kind",))
    _kind, items, gentle = pi.build_exercise(a, "fa")
    assert gentle is True
    assert expect & set(_moves(items)), (text, _moves(items))


def test_neck_pain_is_no_longer_the_same_session_as_no_pain():
    plain = _moves(pi.build_exercise(_base(), "fa")[1])
    a = _base(limit=True, limit_text="گردن درد دارم", clearance="no")
    pi._absorb("گردن درد دارم", a, skip=("kind",))
    neck = _moves(pi.build_exercise(a, "fa")[1])
    assert neck != plain and ({"chin_tuck", "neck_isometric", "neck_side_stretch"} & set(neck))


def test_the_proposal_explains_why_for_the_job_the_area_and_daily_movement(store):
    store.draft = {"domain": "exercise", "a": _base(job="desk", limit=True, limit_text="گردن درد دارم", clearance="no", focus=None), "tries": {}, "await": "clearance", "pre": True}
    store.draft["a"].pop("focus")
    reply = pi._propose(object(), 1, store.draft, "fa")
    assert sedi_copy.t("programme.job.why.desk", "fa") in reply
    assert sedi_copy.t("programme.daily.benefit", "fa") not in reply  # R-164: ONE line of why - the long explanation is one question away
    assert store.draft["proposal"]["note"].startswith(sedi_copy.t("programme.job.why.desk", "fa"))  # saved with the programme


def test_a_programme_without_job_or_area_has_no_why_block():
    assert pi._why_block(_base(), "home", "fa") == ""
    assert pi._why_block(_base(job="desk"), "gym", "fa") == ""


def test_the_work_question_is_asked_once_in_the_chat_and_a_plain_answer_moves_on(store):
    first = turn(store, "می‌خواهم یک برنامهٔ ورزشی سبک روزانه برایم آماده کنی.")
    assert first is not None
    seen = [first]
    for text in ("تازه شروع کردم", "تناسب اندام", "هر روز", "۲۰ دقیقه"):
        seen.append(turn(store, text))
    assert sedi_copy.t("programme.ix.job", "fa") in seen  # the work question comes after the minutes (a home session never asks the time of day)
    reply = turn(store, "کارمندم و پشت میز هستم")
    assert store.draft["a"].get("job") == "desk"
    assert reply != sedi_copy.t("programme.ix.job", "fa")  # moved on to the pain question


def test_known_work_in_memory_is_never_asked_again(monkeypatch):
    monkeypatch.setattr(pi.eng, "memory_texts", lambda db, u, wanted: {("work", "occupation"): "راننده تاکسی"})
    draft = {"domain": "exercise", "a": {}, "tries": {}}
    pi._prefill(object(), 1, draft, "fa")  # the real prefill (no fixture replaces it here)
    assert draft["a"].get("job") == "driver"
    answered = {**draft["a"], "kind": "home", "athlete": "beginner", "goal": "fitness", "days": 7, "minutes": 20, "time": "07:00"}
    assert pi._next_slot({"domain": "exercise", "a": answered}) != "job"


def test_a_sore_area_does_not_suppress_the_job_and_every_sore_region_gets_a_move():
    a = _base(job="desk", limit=True, limit_text="گودی کمر و گردن درد دارم", clearance="no")
    pi._absorb("گودی کمر و گردن درد دارم", a, skip=("kind",))
    assert pi._wished_focus(a) == []  # «back» was only implied by the pain word
    kind, items, _g = pi.build_exercise(a, "fa")
    moves = _moves(items)
    assert {"pelvic_tilt", "knee_to_chest", "prone_on_elbows"} & set(moves)  # the back region
    assert {"chin_tuck", "neck_isometric", "neck_side_stretch"} & set(moves)  # the neck region
    assert set(moves) & set(pj.JOB_MOVES["desk"]) - {"chin_tuck", "neck_side_stretch"}  # and a desk-job move too
    assert sum(i.get("minutes", 0) for i in items) == 20
    assert sedi_copy.t("programme.job.why.desk", "fa") in pi._why_block(a, kind, "fa")


def test_a_wished_area_still_wins_over_the_job():
    a = _base(job="desk")
    pi._absorb("می‌خواهم شانه‌هایم را قوی کنم", a, skip=("kind",))
    assert pi._wished_focus(a) == ["shoulders"]
    assert pi._why_block(a, "home", "fa") == ""  # the explicit wish decides the session, no job sentence


@pytest.mark.parametrize(
    "text",
    [
        "فیلم عقب‌کشیدن چانه را نشانم بده",
        "ویدیو کج کردن لگن",
        "لینک تصویری زانو به سینه",
        "show me a video of the chin tuck",
        "how do I do a pelvic tilt",
    ],
)
def test_a_picture_or_video_request_for_a_library_move_is_a_how_to_with_media(text):
    from backend.app.services.i8 import move_library as ml

    assert ml._HOW.search(ml._fold(text)), text
    assert ml.find_moves(text, None, None), text  # the move is recognised, so the how-to answer and its media cards follow


def test_media_words_without_a_move_are_not_a_how_to():
    from backend.app.services.i8 import move_library as ml

    assert not ml.find_moves("یک ویدیو برایم بفرست", None, None)
    assert not ml.find_moves("send me a picture", None, None)


@pytest.mark.parametrize("text", ["فيديو لحركة الحوض", "أرني صورة التمرين", "ویدئوی آموزشی"])
def test_arabic_and_persian_media_words_are_how_to_cues(text):
    from backend.app.services.i8 import move_library as ml

    assert ml._HOW.search(ml._fold(text)), text


def test_a_stored_but_unclassified_occupation_is_an_answered_slot(monkeypatch):
    monkeypatch.setattr(pi.eng, "memory_texts", lambda db, u, wanted: {("work", "occupation"): "I am a dentist"})
    draft = {"domain": "exercise", "a": {}, "tries": {}}
    pi._prefill(object(), 1, draft, "en")
    assert draft["a"].get("job") == "general"  # Codex P2: the work is never asked again just because no regex knows it
    answered = {**draft["a"], "kind": "home", "athlete": "beginner", "goal": "fitness", "days": 7, "minutes": 20, "time": "07:00"}
    assert pi._next_slot({"domain": "exercise", "a": answered}) != "job"


def test_the_saved_programme_keeps_the_whole_explained_note(monkeypatch):
    from backend.app.services.i8 import programmes as pg

    blob = {}
    monkeypatch.setattr(pg, "_stored", lambda db, uid: blob)
    monkeypatch.setattr(pg, "_write", lambda db, uid, b: blob.update(b))
    from datetime import date

    from backend.app.services.i8 import energy_budget as eb
    from backend.app.services.i8 import food_chat as fc
    from backend.app.services.i8 import today as td

    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: date(2026, 12, 7))
    monkeypatch.setattr(fc, "_allergens", lambda db, uid: (True, set()))
    monkeypatch.setattr(eb, "get_profile", lambda db, uid: {"goal": "maintain", "pregnant": None, "ed_signal": False})
    why = (chr(10) * 2).join(sedi_copy.t(k, "fa") for k in ("programme.job.why.desk", "programme.area.why.neck", "programme.area.why.back", "programme.daily.benefit"))
    note = why + chr(10) * 2 + sedi_copy.t("programme.ix.note.limit", "fa")
    assert len(note) > pg.MAX_TEXT  # the old limit would have cut the safety lines off
    items = [{"activity": "stretching", "days": [1, 2, 3], "minutes": 10, "time": "07:00"}]
    programme = pg.create_programme(object(), 1, domain="exercise", kind="home", title="x", items=items, source="chat", note=note)
    assert programme["note"].endswith(sedi_copy.t("programme.ix.note.limit", "fa").strip())
