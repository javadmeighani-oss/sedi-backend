"""D-572 / D-573 (Javad's gym test 2026-11-29): a card per place even from one listing page, at most five; working days (not «visit
days») for places; no place for the other gender when the profile says the user's sex; the gym goal / «no injury» understood at once."""
import pytest

from backend.app import models, sedi_copy
from backend.app.services.care_journey import preferences as prefs
from backend.app.services.i5 import care_navigation_directory as cn
from backend.app.services.i5 import provider_links as pl
from backend.tests.test_r108_care_loop_e2e import _fixed_timezone, db, user  # noqa: F401  (real-session fixtures)


def _gym(name, spec="باشگاه بدنسازی", url="https://behtarino.com/list/gyms-tehranpars", days=()):
    return cn.VerifiedDirectoryIdentity(directory_record_id=0, entity_type="SERVICE", canonical_name=name, canonical_directory_key=name,
                                        specialty_or_service=spec, city="تهران", province=None, address="تهرانپارس، فلکه سوم", phone="02177000000",
                                        source_system_label="web", record_state="ACTIVE", last_verified_at=None, endorsement_disclaimer="",
                                        source_url=url, visit_days=tuple(days))


def _req(user_id=None, spec="باشگاه ورزشی"):
    return cn.CareNavRequest(entity=cn.CareNavEntity.SERVICE, specialty_or_service=spec, city="تهران", area="تهرانپارس", language="fa",
                             authenticated_user_id=user_id)


def test_places_from_one_listing_page_each_get_a_card():
    links = pl.links_for_identities([_gym("باشگاه الف"), _gym("باشگاه ب"), _gym("باشگاه ج")], "fa", service=True)
    assert [l["title"].split(" — ")[0] for l in links] == ["باشگاه الف", "باشگاه ب", "باشگاه ج"]


def test_service_lines_say_working_days():
    text = cn._serialize_hits_message([_gym("باشگاه الف", days=("شنبه", "یکشنبه"))], "fa", entity=cn.CareNavEntity.SERVICE)
    assert "روزهای کاری طبق صفحه" in text and "ویزیت" not in text
    doctor = cn._serialize_hits_message([_gym("دکتر الف", days=("شنبه",))], "fa", entity=cn.CareNavEntity.SPECIALIST)
    assert sedi_copy.t("care_nav.hit.days", "fa", days="شنبه") in doctor


def _set_sex(db, user, sex):
    row = db.query(models.UserProfileCore).filter(models.UserProfileCore.user_id == user.id).first()
    if row is None:
        row = models.UserProfileCore(user_id=user.id)
        db.add(row)
    row.sex = sex
    db.commit()


@pytest.mark.parametrize("sex, kept", [("male", ["باشگاه مختلط", "باشگاه مهران آقایان"]), ("female", ["باشگاه مختلط", "باشگاه برنا بانوان"])])
def test_a_place_for_the_other_gender_is_left_out(db, user, sex, kept):
    _set_sex(db, user, sex)
    places = [_gym("باشگاه برنا بانوان"), _gym("باشگاه مختلط"), _gym("باشگاه مهران آقایان")]
    assert sorted(i.canonical_name for i in cn._service_fit(db, _req(user.id), places)) == sorted(kept)


def test_unknown_sex_or_an_explicit_ask_keeps_everything(db, user):
    places = [_gym("باشگاه برنا بانوان"), _gym("باشگاه مهران آقایان")]
    assert len(cn._service_fit(db, _req(user.id), places)) == 2                       # no sex in the profile
    _set_sex(db, user, "male")
    assert len(cn._service_fit(db, _req(user.id, spec="باشگاه بانوان"), places)) == 2  # he asked for it himself


@pytest.mark.parametrize("answer, expected", [
    ("بدنم سالم است. میخوام عضله سازی کنم", {"goal": "عضله‌سازی", "injury": "آسیب یا بیماری خاصی ندارد"}),
    ("برای کاهش وزن میخوام", {"goal": "کاهش وزن"}),
    ("فقط تناسب اندام، مشکلی ندارم", {"goal": "تناسب اندام", "injury": "آسیب یا بیماری خاصی ندارد"}),
])
def test_the_gym_goal_and_no_injury_are_understood(answer, expected):
    got = prefs.cues("gym", answer, "fa")
    for slot, value in expected.items():
        assert got.get(slot) == value, got


# --- Codex round 1 (PR 237) ----------------------------------------------------------------------------------------------------------------------
def test_p2_an_explicit_gender_request_survives_parsing(db, user):
    _set_sex(db, user, "male")
    req = cn.parse_care_nav_request("یه باشگاه بانوان خوب در تهرانپارس معرفی کن", language="fa")
    req = cn.CareNavRequest(**{**req.__dict__, "authenticated_user_id": user.id})
    assert "women" in req.qualifiers
    assert len(cn._service_fit(db, req, [_gym("باشگاه برنا بانوان"), _gym("باشگاه مختلط")])) == 2


def test_p2_a_place_for_both_genders_is_kept(db, user):
    _set_sex(db, user, "male")
    kept = cn._service_fit(db, _req(user.id), [_gym("باشگاه بانوان و آقایان پارس"), _gym("Gym for men and women")])
    assert len(kept) == 2


@pytest.mark.parametrize("answer", ["بدنم سالم نیست، زانوم آسیب دیده", "I am not healthy; I have a knee injury"])
def test_p2_a_negated_health_statement_is_not_no_injury(answer):
    assert "injury" not in prefs.cues("gym", answer, "en" if answer.isascii() else "fa")


# --- Codex round 2 (PR 237) ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer, goal", [("برای کاهش وزن باشگاه بدنسازی میخوام", "کاهش وزن"), ("باشگاه بدنسازی برای تناسب اندام", "تناسب اندام"),
                                          ("میخوام عضله سازی کنم", "عضله‌سازی")])
def test_p2_the_gym_kind_is_not_the_goal(answer, goal):
    assert prefs.cues("gym", answer, "fa").get("goal") == goal


# --- Codex round 3 (PR 237, cap) -----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer, lang", [("آسیب ندارم ولی دیابت دارم", "fa"), ("I have no injuries, but I have diabetes", "en")])
def test_p2_a_stated_condition_is_never_no_injury(answer, lang):
    assert "injury" not in prefs.cues("gym", answer, lang)


@pytest.mark.parametrize("answer, lang, goal", [("برای کاهش وزن میخوام، درد عضله دارم", "fa", "کاهش وزن"),
                                                ("I want to lose weight; I have muscle pain", "en", "losing weight"),
                                                ("I want to build muscle", "en", "building muscle")])
def test_p2_a_muscle_mention_is_not_a_muscle_goal(answer, lang, goal):
    assert prefs.cues("gym", answer, lang).get("goal") == goal

