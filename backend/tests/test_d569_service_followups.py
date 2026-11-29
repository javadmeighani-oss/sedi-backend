"""D-569 / D-570 (Javad's pool test 2026-11-29): after a SERVICE introduction every follow-up speaks of places, never doctors; replayed
links carry today's label; and Sedi names her first pick with its real reason (+ the user's remembered time, R-124). Doctors unchanged."""
import pytest

from backend.app import sedi_copy
from backend.app.services.care_journey import preferences as prefs
from backend.app.services.i5 import care_navigation_directory as cn
from backend.app.services.i5 import provider_next as pn
from backend.tests.test_r108_care_loop_e2e import _fixed_timezone, db, user  # noqa: F401  (real-session fixtures)


def _ident(name, address, rating=None, count=None):
    return cn.VerifiedDirectoryIdentity(directory_record_id=0, entity_type="SERVICE", canonical_name=name, canonical_directory_key=name,
                                        specialty_or_service="استخر", city="تهران", province=None, address=address, phone=None,
                                        source_system_label="web", record_state="ACTIVE", last_verified_at=None, endorsement_disclaimer="",
                                        source_url="https://t.me/x", rating_avg=rating, rating_count=count)


def _req(user_id=None, area="تهرانپارس", entity=cn.CareNavEntity.SERVICE, spec="استخر و آموزش شنا"):
    return cn.CareNavRequest(entity=entity, specialty_or_service=spec, city="تهران", area=area, language="fa", authenticated_user_id=user_id)


# --- first pick with its real reason ---------------------------------------------------------------------------------------------------------
def test_the_first_pick_is_named_with_the_area_reason():
    line = cn._service_pick(None, _req(), [_ident("استخر نارسیس", "تهرانپارس، خیابان فرجام"), _ident("استخر ب", "نارمک")])
    assert line == sedi_copy.t("care_nav.service.pick", "fa", name="استخر نارسیس",
                               reason=sedi_copy.t("care_nav.service.reason.area", "fa", area="تهرانپارس"))


def test_the_rating_is_the_reason_when_the_area_is_not_in_the_address():
    line = cn._service_pick(None, _req(), [_ident("استخر الف", "نارمک", rating=4.6, count=120)])
    assert "4.6" in line and "120" in line


def test_the_remembered_time_is_what_to_ask_when_calling(db, user):
    prefs.remember(db, user.id, "swim", {"time": "شب‌ها"})
    line = cn._service_pick(db, _req(user.id), [_ident("استخر نارسیس", "تهرانپارس")])
    assert line.endswith(sedi_copy.t("care_nav.service.ask_time", "fa", time="شب‌ها"))


def test_doctors_get_no_pick_line():
    assert cn._service_pick(None, _req(entity=cn.CareNavEntity.SPECIALIST, spec="قلب"), [_ident("دکتر الف", "تهرانپارس")]) == ""


def test_the_pick_sits_after_the_web_note_and_before_the_close():
    text = cn._serialize_hits_message([_ident("استخر نارسیس", "تهرانپارس")], "fa", entity=cn.CareNavEntity.SERVICE, pick="PICK")
    assert text.index(cn.UNVERIFIED_WEB_NOTE["fa"]) < text.index("PICK") < text.index(sedi_copy.t("care_nav.intro.close_service", "fa"))
    assert pn._bullet_block(text).endswith(cn.UNVERIFIED_WEB_NOTE["fa"])  # a replay keeps the note (Codex P2, PR 236)


# --- every follow-up speaks of places ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["care_nav.again.intro", "care_nav.again.not_yet", "care_nav.again.close", "care_nav.next.intro",
                                 "care_nav.next.none", "care_nav.booking.encourage", "care_nav.no_access.redirect"])
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_service_follow_ups_never_say_doctor(key, lang):
    assert pn._for(key, "SERVICE") == key + "_service" and pn._for(key, "SPECIALIST") == key
    text = sedi_copy.t(pn._for(key, "SERVICE"), lang)
    for word in ("پزشک", "دکتر", "طبيب", "أطباء", "doctor"):
        assert word not in text.lower(), (key, lang, text)


def test_the_service_redirect_quotes_phrases_that_work():
    import re

    for lang in ("fa", "ar", "en"):
        quoted = re.findall(r"«([^»]+)»", sedi_copy.t("care_nav.no_access.redirect_service", lang))
        assert len(quoted) == 2 and pn.wants_next(quoted[0]) and pn.wants_again(quoted[1]), (lang, quoted)


def test_replayed_links_get_todays_label():
    stored = [{"label": "استخر الف — استخر — t.me", "url": "https://t.me/pool_a", "kind": "provider", "link_text": "صفحه‌ی پزشک در t.me"}]
    out = pn._relabel(stored, "SERVICE", "fa")
    assert out[0]["link_text"] == "صفحه در تلگرام"
    doc = pn._relabel([{"url": "https://www.paziresh24.com/dr/a/", "link_text": "x"}], "SPECIALIST", "fa")
    assert doc[0]["link_text"] == sedi_copy.t("care_nav.links.open_on", "fa", site="پذیرش۲۴")


# --- Codex round 1 (PR 236) ----------------------------------------------------------------------------------------------------------------------
def test_p2_no_address_reason_without_an_address():
    no_addr = _ident("استخر الف", None)
    assert cn._service_pick(None, _req(area="پردیس"), [no_addr]) == sedi_copy.t("care_nav.service.pick_plain", "fa", name="استخر الف")
    with_phone = cn.VerifiedDirectoryIdentity(**{**no_addr.__dict__, "phone": "02177000000"})
    assert sedi_copy.t("care_nav.service.reason.phone", "fa") in cn._service_pick(None, _req(area="پردیس"), [with_phone])

