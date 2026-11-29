"""R-124 + R-124 am.1 (Javad 2026-11-29, D-563..D-566): Sedi understands each answer in the context of her question and remembers it - ON
the existing pipeline (I6 fact preferences.service_preferences, stated-facts + LLM extractor, CareState), so the known is never asked again.

Matrix: answers x languages x fields, the memory writes, the interview asking only the missing, the deterministic-path pipeline, and the
D-563 fixes (service link label, opener wording, no card-less result)."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from backend.app import sedi_copy
from backend.app.services.care_journey import journey
from backend.app.services.care_journey import preferences as prefs
from backend.app.services.i5 import care_navigation_directory as cn
from backend.app.services.i5 import provider_links as pl
from backend.app.services.knowledge import llm_memory_extractor_v2 as ex
from backend.app.services.knowledge.stated_facts_extractor_v1 import extract_stated_facts
from backend.tests.test_r108_care_loop_e2e import _fixed_timezone, db, user  # noqa: F401  (real-session fixtures)
from backend.tests.test_r116_next_five import _readers, _turn  # noqa: F401


@pytest.fixture
def orch2(db):
    from backend.app.services.intelligence.orchestrator import IntelligenceOrchestrator

    return IntelligenceOrchestrator(db=db, legacy_generator=lambda *a, **k: {"message": "GEN", "detected_name": None}, structured_mode=False)


# --- 1. understanding plain answers (deterministic cues; the LLM extractor covers the rest) ------------------------------------------------
@pytest.mark.parametrize("field, answer, lang, expected", [
    ("swim", "من مجرد هستم. شبا باشه", "fa", {"for_whom": "برای خودت", "time": "شب‌ها"}),
    ("swim", "برای پسرم، صبح‌ها، با خانواده", "fa", {"for_whom": "برای فرزندت", "time": "صبح‌ها", "company": "با خانواده"}),
    ("swim", "شنا بلدم، فقط استخر، تنها میرم", "fa", {"skill": "شنا بلد است", "mode": "فقط استخر", "company": "تنها"}),
    ("swim", "بلد نیستم، آموزش می‌خوام، با دوستام", "fa", {"skill": "می‌خواهد شنا یاد بگیرد", "mode": "آموزش شنا", "company": "با دوستانت"}),
    ("swim", "for myself, at night, alone", "en", {"for_whom": "for yourself", "time": "at night", "company": "alone"}),
    ("swim", "لنفسي، في الليل، مع أصدقائي", "ar", {"for_whom": "لنفسك", "time": "في الليل", "company": "مع أصدقائك"}),
    ("beauty", "سالن زنانه لطفا", "fa", {"salon": "سالن زنانه"}),
])
def test_plain_answers_are_understood(field, answer, lang, expected):
    got = prefs.cues(field, answer, lang)
    for slot, value in expected.items():
        assert got.get(slot) == value, (slot, got)


@pytest.mark.parametrize("text, value", [("من مجرد هستم", "مجرد است"), ("مجردم و تنها زندگی نمی‌کنم", "مجرد است"), ("I'm single", "single"),
                                         ("من متأهل هستم", "متأهل است"), ("بچه ندارم", "فرزند ندارد"), ("I have no kids", "no children")])
def test_marital_status_and_children_are_stated_facts(text, value):
    facts = [f for f in extract_stated_facts(text) if f.fact_key == "household_context"]
    assert facts and facts[0].fact_value == value


@pytest.mark.parametrize("text", ["من مجرد نیستم", "دوستم مجرد است", "مجرد بودن سخت است"])
def test_no_marital_fact_from_a_negation_or_someone_else(text):
    assert not [f for f in extract_stated_facts(text) if f.fact_key == "household_context"]


# --- 2. one I6 fact, merged, read back, used by CareState -------------------------------------------------------------------------------------
def test_preferences_are_merged_read_back_and_in_care_state(db, user):
    from backend.app.services.care_state import get_care_state

    assert prefs.remember(db, user.id, "swim", {"for_whom": "برای خودت", "time": "شب‌ها"})
    assert prefs.remember(db, user.id, "swim", {"company": "تنها", "time": "عصرها"})
    assert prefs.read(db, user.id)["swim"] == {"for_whom": "برای خودت", "time": "عصرها", "company": "تنها"}
    assert not prefs.remember(db, user.id, "swim", {"unknown_slot": "x"})       # only the table's slots
    state = get_care_state(db, user.id)
    assert dict(dict(state.preferences)["swim"])["company"] == "تنها"


# --- 3. the interview asks only what is missing; nothing missing = no question -----------------------------------------------------------------
_POOL = "یه استخر خوب تو تهرانپارس تهران معرفی کن"


def test_nothing_known_asks_the_full_interview(db, user):
    out = journey.intake_message(db, user.id, _POOL, "fa", intake_done=False)
    assert out.endswith(sedi_copy.t("journey.interview.swim", "fa"))


def test_some_known_says_so_and_asks_only_the_rest(db, user):
    prefs.remember(db, user.id, "swim", {"for_whom": "برای خودت", "time": "شب‌ها"})
    out = journey.intake_message(db, user.id, _POOL, "fa", intake_done=False)
    assert "یادم هست: برای خودت، شب‌ها." in out and journey.is_interview_reply(out)
    assert sedi_copy.t("journey.slot.swim.skill", "fa") in out and sedi_copy.t("journey.slot.swim.company", "fa") in out
    assert sedi_copy.t("journey.slot.swim.for_whom", "fa") not in out and sedi_copy.t("journey.slot.swim.time", "fa") not in out


def test_everything_known_asks_nothing_and_the_list_ends_with_what_she_remembers(db, user):
    prefs.remember(db, user.id, "swim", {"for_whom": "برای خودت", "skill": "شنا بلد است", "mode": "فقط استخر", "time": "شب‌ها", "company": "تنها"})
    assert journey.intake_message(db, user.id, _POOL, "fa", intake_done=False) is None
    block = journey.results_block(db, user.id, _POOL, "fa")
    assert block.startswith("یادم هست: برای خودت، شنا بلد است، فقط استخر، شب‌ها، تنها.")


def test_a_single_user_is_not_asked_whether_it_is_for_a_child(db, user):
    from backend.app.services.i6.memory_writes import write_fact

    write_fact(db, user.id, "social", "household_context", "مجرد است")
    assert prefs.known(db, user.id, "swim", "fa") == {"for_whom": "برای خودت"}


def test_the_answer_to_a_service_interview_is_remembered(db, user):
    asked = journey.intake_message(db, user.id, _POOL, "fa", intake_done=False)
    journey.record_answer(db, user.id, "من مجرد هستم. شبا باشه", asked)
    assert prefs.read(db, user.id)["swim"] == {"for_whom": "برای خودت", "time": "شب‌ها"}


# --- 4. the LLM extractor reads the answer with Sedi's question and fills the slots ----------------------------------------------------------------
def test_llm_preferences_are_validated():
    raw = json.dumps({"facts": [], "events": [], "preferences": [
        {"field": "swim", "slot": "company", "value": "با دوستانم", "evidence": "با دوستانم"},
        {"field": "swim", "slot": "colour", "value": "آبی", "evidence": "آبی"},                 # unknown slot
        {"field": "rocket", "slot": "time", "value": "شب", "evidence": "شب"},                  # unknown field
        {"field": "swim", "slot": "time", "value": "شب", "evidence": "صبح زود"},             # quote not in the message
    ]}, ensure_ascii=False)
    assert ex.parse_preferences(raw, "معمولا با دوستانم میرم") == {"swim": {"company": "با دوستانم"}}


def test_a_short_answer_to_a_question_is_worth_extracting():
    assert not ex._worth_extracting("شبا")
    assert ex._worth_extracting("شبا", answers_a_question=True)


def test_the_llm_pass_stores_preferences(db, user):
    raw = json.dumps({"facts": [], "events": [], "preferences": [
        {"field": "swim", "slot": "skill", "value": "تازه شنا یاد گرفته", "evidence": "تازه یاد گرفتم"}]}, ensure_ascii=False)
    ex.run_llm_extraction(db, user.id, "تازه یاد گرفتم شنا کنم", "fa", llm_call=lambda m: raw)
    assert prefs.read(db, user.id)["swim"]["skill"] == "تازه شنا یاد گرفته"


# --- 5. a deterministic turn goes through the same memory pipeline (the pilot sequence) --------------------------------------------------------
def test_the_pool_interview_answer_is_remembered_and_not_asked_again(db, user, orch2, monkeypatch):
    monkeypatch.setattr(ex, "schedule_llm_extraction", lambda *a, **k: False)   # the background pass has its own tests
    first = _turn(orch2, user, _POOL)
    assert journey.is_interview_reply(first.message)
    _turn(orch2, user, "من مجرد هستم. شبا باشه")
    assert prefs.read(db, user.id).get("swim", {}).get("time") == "شب‌ها"
    again = _turn(orch2, user, "باز هم یه استخر خوب تو تهرانپارس تهران معرفی کن")
    assert "یادم هست" in again.message and sedi_copy.t("journey.slot.swim.time", "fa") not in again.message


# --- 6. D-563 fixes ----------------------------------------------------------------------------------------------------------------------------------
def _ident(name, url):
    return cn.VerifiedDirectoryIdentity(directory_record_id=0, entity_type="SERVICE", canonical_name=name, canonical_directory_key="k",
                                        specialty_or_service="استخر", city="تهران", province=None, address="تهرانپارس", phone=None,
                                        source_system_label="web", record_state="ACTIVE", last_verified_at=None, endorsement_disclaimer="",
                                        source_url=url)


def test_a_service_card_says_page_on_the_site_never_doctor_page():
    links = pl.links_for_identities([_ident("استخر الف", "https://t.me/pool_a")], "fa", service=True)
    assert links[0]["link_text"] == "صفحه در تلگرام"
    doctor = pl.links_for_identities([_ident("دکتر ب", "https://www.paziresh24.com/dr/b/")], "fa")
    assert doctor[0]["link_text"] == sedi_copy.t("care_nav.links.open_on", "fa", site="پذیرش۲۴")


def test_the_welcome_names_the_service_without_specialist(db, user):
    from backend.app.services.i7 import last_conversation as lc
    from backend.tests.test_r121_opener_latest_chats import _turn as _row
    from backend.app.services.i7 import governed_raw

    now = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)
    intro = "این‌ها را برایت پیدا کردم:\n• استخر الف — استخر"
    _row(db, user, "یه استخر خوب تو تهرانپارس تهران معرفی کن", intro, now - timedelta(hours=1))
    governed_raw.attach_provider_intro(db, user_id=user.id, sedi_response=intro, state={
        "v": 1, "entity": "SERVICE", "specialty": "استخر و آموزش شنا", "city": "تهران", "area": "تهرانپارس", "names": ["استخر الف"] * 4,
        "keys": [], "shown": 4})
    db.commit()
    out = lc.continuation(db, user.id, "fa", now=now)
    assert out and "۴ استخر و آموزش شنا" in out and "متخصص" not in out


def test_a_result_without_a_safe_link_is_not_introduced(monkeypatch):
    rows = [{"name": "استخر امن", "source_url": "https://pool.ir/a", "address": "تهرانپارس", "city": "تهران", "phone": None, "trusted": False},
            {"name": "استخر ناامن", "source_url": "http://pool.ir/b", "address": "تهرانپارس", "city": "تهران", "phone": None, "trusted": False}]
    monkeypatch.setattr(cn._web_lookup, "search_web_providers", lambda **k: [dict(r) for r in rows])
    req = cn.CareNavRequest(entity=cn.CareNavEntity.SERVICE, specialty_or_service="استخر و آموزش شنا", city="تهران", language="fa")
    names = [i.canonical_name for i in cn._web_identities(req)]
    assert names == ["استخر امن"]


# --- Codex round 1 (PR 235) ----------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("field, answer, lang, expected, absent", [
    ("swim", "بچه ندارم، برای خودم می‌خوام", "fa", {"for_whom": "برای خودت"}, {}),
    ("swim", "I cannot go at night; mornings only", "en", {"time": "in the morning"}, {}),
    ("swim", "شب نمی‌تونم، صبح‌ها خوبه", "fa", {"time": "صبح‌ها"}, {}),
    ("swim", "شنا بلد نیستم", "fa", {"skill": "می‌خواهد شنا یاد بگیرد"}, {}),
    ("swim", "تنها نمیرم، با دوستام میرم", "fa", {"company": "با دوستانت"}, {}),
    ("nutrition_coach", "کلاس آنلاین می‌خوام", "fa", {"mode": "آنلاین"}, {}),
    ("nutrition_coach", "حضوری بهتره", "fa", {"mode": "حضوری"}, {}),
    ("swim", "آموزش می‌خوام", "fa", {"mode": "آموزش شنا"}, {}),
    ("swim", "تنها نمی‌رم", "fa", {}, {"company"}),
])
def test_p2_negations_and_field_scoped_cues(field, answer, lang, expected, absent):
    got = prefs.cues(field, answer, lang)
    for slot, value in expected.items():
        assert got.get(slot) == value, (slot, got)
    for slot in absent:
        assert slot not in got, got



# --- Codex round 2 (PR 235, P1) ------------------------------------------------------------------------------------------------------------------
def test_p1_no_stored_turn_is_read_as_context_without_memory_read_consent(db, user, monkeypatch):
    from backend.app.core.conversation.memory import ConversationMemory
    from backend.app.services.i6 import consent_service

    ConversationMemory(db).save_conversation(user.id, "یه استخر معرفی کن", "برای خودت می‌خواهی یا برای فرزندت؟", "fa")
    assert ex._previous_sedi_reply(db, user.id, "برای خودم") == "برای خودت می‌خواهی یا برای فرزندت؟"
    real = consent_service.has_permission_readonly
    monkeypatch.setattr(consent_service, "has_permission_readonly",
                        lambda db_, uid, perm: False if perm == consent_service.PERM_READ else real(db_, uid, perm))
    assert ex._previous_sedi_reply(db, user.id, "برای خودم") is None
    seen = []
    ex.run_llm_extraction(db, user.id, "برای خودم", "fa", llm_call=lambda m: seen.append(m) or '{"facts":[],"events":[]}')
    assert seen == ["برای خودم"]  # the model got the message only - no stored turn


# --- Codex round 3 (PR 235) ----------------------------------------------------------------------------------------------------------------------
def test_p2_without_memory_read_nothing_is_merged_so_nothing_is_lost(db, user, monkeypatch):
    from backend.app.services.i6 import consent_service

    assert prefs.remember(db, user.id, "swim", {"time": "شب‌ها"})
    real = consent_service.has_permission_readonly
    monkeypatch.setattr(consent_service, "has_permission_readonly",
                        lambda db_, uid, perm: False if perm == consent_service.PERM_READ else real(db_, uid, perm))
    assert prefs.remember(db, user.id, "beauty", {"salon": "سالن زنانه"}) is False
    monkeypatch.setattr(consent_service, "has_permission_readonly", real)
    assert prefs.read(db, user.id) == {"swim": {"time": "شب‌ها"}}  # the pool preference survives
