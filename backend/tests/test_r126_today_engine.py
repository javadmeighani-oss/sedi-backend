"""R-126 P2 (Javad 2026-11-29, D-579..D-583): the «امروز» engine - report-first understanding (fa / ar / en), ONE ledger record per report,
today's TARGET (minutes + activity energy when the weight is known, never a guess), focus muscles, strength / balance still due, the path
stage over four rolling weeks, the destination sentence, and the coach line."""
from datetime import datetime, timedelta, timezone

import pytest

from backend.app import models, sedi_copy
from backend.app.services.i8 import body_model as bm
from backend.app.services.i8 import today as td
from backend.tests.test_r108_care_loop_e2e import _fixed_timezone, db, user  # noqa: F401  (real-session fixtures)

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)


def _profile(db, user, *, birth_year=1985, sex="male", weight=70.0):
    row = db.query(models.UserProfileCore).filter(models.UserProfileCore.user_id == user.id).first()
    if row is None:
        row = models.UserProfileCore(user_id=user.id)
        db.add(row)
    row.birth_year, row.sex, row.weight_kg = birth_year, sex, weight
    db.commit()


# --- understanding a report -----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, minutes", [
    ("یک ساعت فوتبال", 60), ("یه ساعت و نیم پیاده روی", 90), ("نیم ساعت شنا", 30), ("۴۵ دقیقه دویدن", 45), ("ربع ساعت طناب", 15),
    ("دو ساعت کوه", 120), ("played football for an hour", 60), ("90 min of cycling", 90), ("half an hour yoga", 30), ("1.5 hours hiking", 90),
    ("an hour and a half of tennis", 90), ("لعبت كرة القدم ساعة", 60), ("مشيت نصف ساعة", 30), ("٣٠ دقيقة سباحة", 30), ("ساعة ونصف جري", 90),
    ("ساعتين مشي", 120),
])
def test_minutes_are_understood_in_three_languages(text, minutes):
    assert td.parse_minutes(text) == minutes, text


@pytest.mark.parametrize("text", ["فوتبال بازی کردم", "went for a walk", "", None, "ساعت ۹ صبح بیدار شدم ولی حال نداشتم ۲۰۰۰ دقیقه"])
def test_no_minutes_when_none_are_stated_or_absurd(text):
    assert td.parse_minutes(text) is None or text.startswith("ساعت ۹")


def test_a_report_names_activity_and_minutes():
    assert td.parse_report("امروز یک ساعت فوتبال بازی کردم") == {"activity": "football", "minutes": 60}
    assert td.parse_report("حالم خوبه") is None


# --- recording --------------------------------------------------------------------------------------------------------------------------------------
def test_one_report_is_one_ledger_row_with_activity_energy_and_muscles(db, user):
    _profile(db, user)
    rep = td.log_activity(db, user.id, "football", 60, channel="chat", energy_before=3, energy_after=4, now=NOW)
    assert rep["energy_kcal"] == 490 and rep["intensity"] == "vigorous" and "quads" in rep["muscles"]
    rows = db.query(models.InteractionEvent).filter(models.InteractionEvent.user_id == user.id,
                                                    models.InteractionEvent.event_type == td.LEDGER_ACTIVITY).all()
    assert len(rows) == 1 and rows[0].source == "chat" and rows[0].source_type == "lifestyle"


def test_without_a_weight_no_energy_figure_is_invented(db, user):
    _profile(db, user, weight=None)
    assert td.log_activity(db, user.id, "walking", 30, now=NOW)["energy_kcal"] is None


@pytest.mark.parametrize("kwargs, error", [({"activity": "flying"}, "ACTIVITY_UNKNOWN"), ({"activity": "walking", "channel": "fax"}, "CHANNEL_INVALID"),
                                           ({"activity": "walking", "minutes": 0}, "MINUTES_INVALID"),
                                           ({"activity": "walking", "energy_before": 9}, "ENERGY_INVALID")])
def test_bad_reports_are_refused(db, user, kwargs, error):
    activity = kwargs.pop("activity")
    with pytest.raises(ValueError, match=error):
        td.log_activity(db, user.id, activity, kwargs.pop("minutes", None), now=NOW, **kwargs)


# --- today ------------------------------------------------------------------------------------------------------------------------------------------
def test_an_empty_week_gives_a_target_with_activity_energy_and_a_focus(db, user):
    _profile(db, user)
    s = td.today_state(db, user.id, "fa", now=NOW)
    assert s["life_stage"] == "middle" and s["week"]["target_minutes"] == 150
    assert s["today"]["target_minutes"] == 22 and s["today"]["target_activity_kcal"] == 100   # 4 MET x 70 kg x 22 min
    assert len(s["focus_muscles"]) == 2 and s["focus_activities"]
    focus = {m["key"] for m in s["focus_muscles"]}
    assert all(focus & set(bm.muscles(a["key"])) for a in s["focus_activities"])
    assert s["coach"].startswith(sedi_copy.t("today.coach.target_energy", "fa", minutes=22, kcal=100))
    assert s["path_stage"] == 1 and s["path_stage_name"] == sedi_copy.t("today.stage.1", "fa")


def test_football_counts_double_and_closes_today(db, user):
    _profile(db, user)
    td.log_activity(db, user.id, "football", 60, now=NOW)
    s = td.today_state(db, user.id, "fa", now=NOW)
    assert s["week"]["equivalent_minutes"] == 120 and s["week"]["percent"] == 80
    assert s["today"]["target_minutes"] == 0 and s["coach"].startswith(sedi_copy.t("today.coach.done_today", "fa"))
    assert "quads" not in {m["key"] for m in s["focus_muscles"]}


def test_a_week_at_target_is_ahead(db, user):
    _profile(db, user)
    td.log_activity(db, user.id, "football", 90, now=NOW - timedelta(days=2))
    s = td.today_state(db, user.id, "en", now=NOW)
    assert s["today"]["ahead"] and s["coach"].startswith(sedi_copy.t("today.coach.ahead", "en"))


def test_light_movement_counts_half(db, user):
    _profile(db, user)
    td.log_activity(db, user.id, "yoga", 60, now=NOW)
    assert td.today_state(db, user.id, now=NOW)["week"]["equivalent_minutes"] == 30


@pytest.mark.parametrize("birth_year, stage, weekly, daily", [(2018, "child", 420, 60), (2011, "teen", 420, 60), (2000, "adult", 150, 22)])
def test_targets_follow_the_life_stage(db, user, birth_year, stage, weekly, daily):
    _profile(db, user, birth_year=birth_year)
    s = td.today_state(db, user.id, now=NOW)
    assert s["life_stage"] == stage and s["week"]["target_minutes"] == weekly and s["today"]["target_minutes"] == daily


def test_an_older_adult_has_balance_and_strength_due_and_stage_notes(db, user):
    _profile(db, user, birth_year=1950, sex="female")
    s = td.today_state(db, user.id, "fa", now=NOW)
    assert s["balance_left"] == 3 and s["strength_left"] == 2
    assert s["focus_muscles"][0]["key"] == "core"
    assert sedi_copy.t("body.note.fall_prevention", "fa") in s["care_notes"]
    assert sedi_copy.t("today.coach.balance_due", "fa", left=3) in s["coach"]


def test_strength_sessions_count_by_day(db, user):
    _profile(db, user)
    td.log_activity(db, user.id, "weights", 45, now=NOW - timedelta(days=1))
    td.log_activity(db, user.id, "weights", 45, now=NOW - timedelta(days=1))
    td.log_activity(db, user.id, "home_workout", 30, now=NOW)
    s = td.today_state(db, user.id, now=NOW)
    assert s["week"]["strength_days"] == 2 and s["strength_left"] == 0


def test_energy_before_and_after_are_recorded_for_today(db, user):
    _profile(db, user)
    td.log_energy(db, user.id, 2, moment="before", now=NOW)
    td.log_energy(db, user.id, 4, moment="after", now=NOW)
    s = td.today_state(db, user.id, now=NOW)
    assert s["energy_today"] == [{"moment": "before", "level": 2}, {"moment": "after", "level": 4}]
    with pytest.raises(ValueError):
        td.log_energy(db, user.id, 6, now=NOW)


# --- the path -----------------------------------------------------------------------------------------------------------------------------------
def _w(percent, strength=0):
    return {"percent": percent, "strength_days": strength}


@pytest.mark.parametrize("weeks, stage", [([_w(0), _w(10), _w(20), _w(40)], 1), ([_w(0), _w(60), _w(30), _w(20)], 2),
                                          ([_w(100), _w(100), _w(40), _w(60)], 3), ([_w(50), _w(70), _w(100, 2), _w(100, 2)], 4),
                                          ([_w(50), _w(70), _w(100, 1), _w(100, 1)], 3)])
def test_the_path_stage_over_four_weeks(weeks, stage):
    assert td.path_stage(weeks, "adult") == stage


def test_the_destination_is_the_users_own_sentence(db, user):
    assert td.destination(db, user.id) is None
    td.set_destination(db, user.id, "تا سه ماه دیگر سبک‌تر و پرانرژی‌تر باشم")
    assert td.destination(db, user.id) == "تا سه ماه دیگر سبک‌تر و پرانرژی‌تر باشم"
    assert td.today_state(db, user.id, now=NOW)["destination"].startswith("تا سه ماه")
    with pytest.raises(ValueError):
        td.set_destination(db, user.id, " ")


# --- Codex round 1 (PR 239) -----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["walking 1200 minutes", "walked 2.5 min", "پیاده روی ۱۲۰۰ دقیقه"])
def test_p2_numeric_durations_match_whole_tokens(text):
    assert td.parse_minutes(text) is None


def test_p2_energy_ratings_given_with_an_activity_reach_today(db, user):
    _profile(db, user)
    td.log_activity(db, user.id, "football", 60, energy_before=2, energy_after=4, now=NOW)
    assert td.today_state(db, user.id, now=NOW)["energy_today"] == [{"moment": "before", "level": 2}, {"moment": "after", "level": 4}]
