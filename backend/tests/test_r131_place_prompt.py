"""R-131 am.1 (Javad 2026-12-04, D-608): a physiotherapy request with no confirmed home point -> Sedi asks (once a day) to save it in the profile, and
after it is saved the next short reply runs the precise search. Stateless: derived from recent turns + the place's set_at."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.app import sedi_copy
from backend.app.services.i5 import care_navigation_directory as cn
from backend.app.services.i5 import place_prompt as pp
from backend.app.services.i5.site_readers import NEARNESS_FIRST
from backend.app.services.i6 import user_places as up

NOW = datetime.utcnow()
LIST = "۱. دکتر الف\n۲. دکتر ب"


def _row(reply, age=timedelta(minutes=5), user_message="فیزیوتراپی میخوام"):
    return SimpleNamespace(sedi_response=reply, created_at=NOW - age, user_message=user_message)


@pytest.fixture()
def world(monkeypatch):
    state = {"origin": None, "set_at": None, "rows": []}
    monkeypatch.setattr(up, "user_origin", lambda db, uid, purpose="home": state["origin"])
    monkeypatch.setattr(up, "place_set_at", lambda db, uid, label="home": state["set_at"])
    monkeypatch.setattr(pp, "_recent_rows", lambda db, uid, since=None: state["rows"])
    return state


def _ask(lang="fa"):
    return sedi_copy.t(pp.ASK_KEY, lang)


# --- the ask -------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang, request_text", [("fa", "یه فیزیوتراپی خوب در تهرانپارس معرفی کن"), ("en", "introduce a good physiotherapist in Tehranpars"),
                                                 ("ar", "عرّفني على أخصائي علاج طبيعي جيد في تهرانپارس")])
def test_a_physio_answer_without_a_confirmed_home_gets_the_profile_request(world, lang, request_text):
    out = pp.decorate(object(), 7, LIST, request_text, lang)
    assert out.startswith(LIST) and out.endswith(sedi_copy.t(pp.ASK_KEY, lang))


def test_no_ask_when_the_home_is_already_confirmed(world):
    world["origin"] = (35.7, 51.5)
    assert pp.decorate(object(), 7, LIST, "فیزیوتراپی خوب معرفی کن", "fa") == LIST


def test_no_ask_for_a_non_nearness_request(world):
    assert pp.decorate(object(), 7, LIST, "یه متخصص قلب خوب معرفی کن", "fa") == LIST


def test_no_promise_without_memory_read_consent(world):
    world["rows"] = None
    assert pp.decorate(object(), 7, LIST, "فیزیوتراپی خوب معرفی کن", "fa") == LIST


def test_one_ask_a_day_then_again_after_a_day(world):
    world["rows"] = [_row(LIST + "\n\n" + _ask(), age=timedelta(hours=3))]
    assert pp.decorate(object(), 7, LIST, "فیزیوتراپی خوب معرفی کن", "fa") == LIST
    world["rows"] = [_row(LIST + "\n\n" + _ask(), age=timedelta(hours=30))]
    assert pp.decorate(object(), 7, LIST, "فیزیوتراپی خوب معرفی کن", "fa").endswith(_ask())


def test_a_place_question_stands_alone(world):
    from backend.app.services.i5.care_nav_interview import is_place_question  # noqa: F401

    q = sedi_copy.t("care_nav.interview.place", "fa", area="x") if sedi_copy.has("care_nav.interview.place") else None
    if q and is_place_question(q):
        assert pp.decorate(object(), 7, q, "فیزیوتراپی", "fa") == q


def test_no_user_no_db_no_message_is_a_no_op(world):
    assert pp.decorate(None, 7, LIST, "فیزیوتراپی", "fa") == LIST
    assert pp.decorate(object(), None, LIST, "فیزیوتراپی", "fa") == LIST
    assert pp.decorate(object(), 7, None, "فیزیوتراپی", "fa") is None


# --- the resume ----------------------------------------------------------------------------------------------------------------------------------
def _saved_after_ask(world, *, ask_age=timedelta(hours=2), saved_age=timedelta(minutes=30)):
    world["origin"] = (35.73, 51.53)
    world["set_at"] = NOW - saved_age
    world["rows"] = [_row("باشه", age=timedelta(minutes=40)), _row(LIST + "\n\n" + _ask(), age=ask_age)]


@pytest.mark.parametrize("lang, text", [("fa", "ثبت کردم"), ("en", "done"), ("ar", "سجّلت")])
def test_a_short_reply_after_saving_runs_the_precise_search(world, lang, text):
    _saved_after_ask(world)
    message, resumed = pp.resume(object(), 7, text, lang)
    assert resumed and message == sedi_copy.t(pp.RESUME_REQUEST_KEY, lang)
    req = cn.parse_care_nav_request(message, language=lang)
    assert (req.specialty_or_service or "") in NEARNESS_FIRST        # the rewritten request is the physiotherapy request


def test_the_resumed_answer_says_so_and_is_not_resumed_again(world):
    _saved_after_ask(world)
    out = pp.decorate(object(), 7, LIST, "یک فیزیوتراپی خوب معرفی کن", "fa", resumed=True)
    assert out.startswith(sedi_copy.t(pp.RESUMED_KEY, "fa")) and pp.is_resumed_reply(out)
    world["rows"].insert(0, _row(out, age=timedelta(minutes=1)))
    assert pp.resume(object(), 7, "ممنون", "fa") == ("ممنون", False)


@pytest.mark.parametrize("text", ["How can I improve my sleep", "رژیم غذایی بده", "چطور خوابم بهتر شود", "ما هو علاج الصداع", "what about my diet"])
def test_p2_a_short_new_question_or_request_is_never_rewritten(world, text):
    _saved_after_ask(world)
    assert pp.resume(object(), 7, text, "fa") == (text, False)


def test_p2_the_window_is_applied_before_any_row_cap(monkeypatch):
    """Codex P2: the reader gets the time window (`since`), so ten later chat turns cannot hide Sedi's earlier request."""
    seen = {}
    from backend.app.services.i7 import retention
    from backend.app.services.i6 import consent_service

    monkeypatch.setattr(consent_service, "has_permission_readonly", lambda db, uid, perm: True)
    monkeypatch.setattr(retention, "query_eligible_raw", lambda db, uid, **kw: seen.update(kw) or [])
    since = datetime.utcnow() - timedelta(days=7)
    assert pp._recent_rows(object(), 7, since) == [] and seen["since"] == since and seen["limit"] >= 100


@pytest.mark.parametrize("case", ["no_origin", "saved_before_ask", "ask_too_old", "long_message", "question", "no_ask_at_all", "no_consent"])
def test_resume_never_fires_without_its_conditions(world, case):
    _saved_after_ask(world)
    message = "ثبت کردم"
    if case == "no_origin":
        world["origin"] = None
    elif case == "saved_before_ask":
        world["set_at"] = NOW - timedelta(hours=5)
    elif case == "ask_too_old":
        world["rows"] = [_row(LIST + "\n\n" + _ask(), age=timedelta(days=9))]
    elif case == "long_message":
        message = "ثبت کردم ولی میخوام درباره رژیم غذایی ام هم سوال بپرسم لطفا"
    elif case == "question":
        message = "ثبت کردم؟"
    elif case == "no_ask_at_all":
        world["rows"] = [_row("سلام")]
    elif case == "no_consent":
        world["rows"] = None
    assert pp.resume(object(), 7, message, "fa") == (message, False)


# --- recognising her own words ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_her_own_sentences_are_recognised_even_after_typography(lang):
    from backend.app import typography

    for key, check in ((pp.ASK_KEY, pp.is_ask_reply), (pp.RESUMED_KEY, pp.is_resumed_reply)):
        text = sedi_copy.t(key, lang)
        assert check(text) and check(typography.normalize(text, lang) if hasattr(typography, "normalize") else text)
    assert not pp.is_ask_reply("سلام، حالت چطور است؟") and not pp.is_resumed_reply(None)


def test_catalog_keys_have_three_languages():
    for key in (pp.ASK_KEY, pp.RESUMED_KEY, pp.RESUME_REQUEST_KEY):
        for lang in ("fa", "ar", "en"):
            assert sedi_copy.t(key, lang).strip()
    assert "پروفایل" in sedi_copy.t(pp.ASK_KEY, "fa") and "مکان‌های من" in sedi_copy.t(pp.ASK_KEY, "fa")


def test_place_set_at_is_naive_utc(monkeypatch):
    monkeypatch.setattr(up, "_read_all", lambda db, uid: {"home": {"lat": 35.7, "lon": 51.5, "set_at": "2026-12-04T10:00:00+00:00"}})
    assert up.place_set_at(object(), 7) == datetime(2026, 12, 4, 10, 0)
    monkeypatch.setattr(up, "_read_all", lambda db, uid: {})
    assert up.place_set_at(object(), 7) is None and up.place_set_at(object(), None) is None
