"""R-122 + R-122 am.1 (Javad 2026-11-28, D-554/D-555): Sedi never doubts her own introductions; she detects the FIELD the user needs and
interviews / cares as that field (dentistry: no 115, the nearest 24-hour dental clinic); non-medical services (pool, gym, yoga, trainer,
hydrotherapy, massage, nutrition coach, beauty salon, cosmetics / health-care shops) are recognised and introduced on the SAME I5 path.

Matrix: fields x languages x turn patterns (request / report / answer), plus the pilot sequences."""
from datetime import timedelta

import pytest

from backend.app import sedi_copy
from backend.app.core.conversation.memory import ConversationMemory
from backend.app.services.care_journey import journey
from backend.app.services.i5 import care_navigation_directory as cn
from backend.app.services.i5 import directory_web_lookup as wl
from backend.app.services.i5 import provider_next as pn
from backend.app.services.i5 import specialty_lexicon as sl
from backend.app.services.i7 import last_conversation as lc
from backend.tests.test_r108_care_loop_e2e import _fixed_timezone, db, user  # noqa: F401  (real-session fixtures)
from backend.tests.test_r116_next_five import _names, _readers, _turn, orch  # noqa: F401  (same pages + orchestrator)
from backend.tests.test_r121_opener_latest_chats import NOW, _intro
from backend.tests.test_r121_opener_latest_chats import _turn as _row

_FIRST = "یک متخصص پوست در شیراز معرفی کن"


# --- 1. services are recognised (matrix: service x language), doctors stay doctors --------------------------------------------------------
@pytest.mark.parametrize("message, field", [
    ("یه استخر خوب در تهرانپارس معرفی کن", "swim"), ("مربی شنا برای بچه‌ام سراغ داری؟", "swim"), ("find a swimming pool near Tehranpars", "swim"),
    ("ابحث لي عن مسبح في طهران", "swim"),
    ("باشگاه بدنسازی نزدیک پردیس معرفی کن", "gym"), ("اقترح لي نادي رياضي في دبي", "gym"), ("recommend a gym in Shiraz", "gym"),
    ("کلاس یوگا سراغ داری؟", "yoga"), ("recommend a yoga class in Tehran", "yoga"), ("پیلاتس خوب کجا برم", "yoga"),
    ("یه مربی بدنسازی خصوصی معرفی کن", "trainer"), ("find me a personal trainer in Tehran", "trainer"),
    ("آب درمانی کجا برم", "hydro"), ("یه اسپا خوب در کرج پیدا کن", "hydro"),
    ("ماساژ درمانی خوب معرفی کن", "massage"), ("اقترح لي مكان تدليك في طهران", "massage"),
    ("مربی تغذیه معرفی کن", "nutrition_coach"),
    ("آرایشگاه زنانه خوب در شیراز معرفی کن", "beauty"), ("أين صالون تجميل قريب من الكرج؟", "beauty"), ("find a hair salon near me in Tehran", "beauty"),
    ("فروشگاه لوازم آرایشی نزدیک تهرانپارس معرفی کن", "cosmetics_shop"), ("تجهیزات پزشکی کجا بخرم نزدیک پردیس", "health_shop"),
])
def test_services_are_recognised_as_requests(message, field):
    assert sl.find_service(message) is not None and sl.find_service(message).field == field, message
    assert cn.is_care_navigation_query(message), message
    req = cn.parse_care_nav_request(message, language="fa")
    assert req.entity is cn.CareNavEntity.SERVICE and req.specialty_or_service == sl.find_service(message).canonical


@pytest.mark.parametrize("message", ["متخصص تغذیه معرفی کن", "یه دکتر پوست خوب معرفی کن", "کلینیک فیزیوتراپی و آب درمانی در پردیس", "دندانپزشک خوب معرفی کن"])
def test_doctor_and_physiotherapy_requests_stay_with_the_doctors(message):
    assert sl.find_service(message) is None
    assert cn.parse_care_nav_request(message, language="fa").entity is not cn.CareNavEntity.SERVICE


@pytest.mark.parametrize("message", ["امروز رفتم استخر", "یه آشنا دارم که دکتره", "باشگاه امروز شلوغ بود", "I went to the gym today", "ماساژ خوبی بود"])
def test_a_report_is_not_a_service_request(message):
    assert not (sl.find_service(message) is not None and cn.is_care_navigation_query(message)), message


def test_the_service_search_uses_the_places_own_wording_and_skips_the_booking_sites():
    q = wl.build_query("SERVICE", "استخر و آموزش شنا", "تهران", None, area="تهرانپارس")
    assert q == "استخر و آموزش شنا در تهرانپارس, تهران"
    assert not any("پذیرش۲۴" in v for v in wl._query_variants(q, "SERVICE", "IR"))
    assert "places or providers" in wl._service_instructions("IR") and "healthcare" not in wl._service_instructions("IR")


def test_a_service_list_has_its_own_head_close_and_paging_state():
    ident = cn.VerifiedDirectoryIdentity(directory_record_id=0, entity_type="SERVICE", canonical_name="استخر الف", canonical_directory_key="k",
                                         specialty_or_service="استخر", city="تهران", province=None, address="تهرانپارس", phone="02177000000",
                                         source_system_label="web", record_state="ACTIVE", last_verified_at=None, endorsement_disclaimer="")
    text = cn._serialize_hits_message((ident,), "fa", entity=cn.CareNavEntity.SERVICE)
    assert text.startswith(sedi_copy.t("care_nav.intro.head_service", "fa")) and text.endswith(sedi_copy.t("care_nav.intro.close_service", "fa"))
    req = cn.CareNavRequest(entity=cn.CareNavEntity.SERVICE, specialty_or_service="استخر و آموزش شنا", city="تهران", language="fa")
    assert cn._intro_state(req, (ident,), [])["entity"] == "SERVICE"


# --- 2. the field decides interview, care and urgent line ----------------------------------------------------------------------------------
@pytest.mark.parametrize("message, field", [
    ("دندانپزشک خوب معرفی کن", "dental"), ("a good dentist in Tehran", "dental"), ("طبيب أسنان في طهران", "dental"),
    ("چشم‌پزشک معرفی کن", "eye"), ("متخصص پوست", "skin"), ("ارتوپد خوب", "msk"), ("کلینیک فیزیوتراپی", "msk"), ("روانپزشک", "mind"),
    ("متخصص زنان", "women"), ("متخصص اطفال", "child"), ("متخصص گوش و حلق و بینی", "ent"), ("متخصص تغذیه", "nutrition"),
    ("متخصص قلب در تهرانپارس", "chest"), ("قلبم درد می‌کند", "chest"), ("سلام", "generic"),
])
def test_the_field_of_a_request(message, field):
    assert journey.area_of(message) == field


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_dentistry_never_sends_the_user_to_115(lang):
    care, urgent = sedi_copy.t("journey.care.dental", lang), sedi_copy.t("journey.care.emergency.dental", lang)
    assert "115" not in care + urgent and "۱۱۵" not in care + urgent
    assert ("شبانه‌روزی" in urgent) if lang == "fa" else (("مدار الساعة" in urgent) if lang == "ar" else ("24-hour" in urgent))


def test_the_personal_care_block_ends_with_the_fields_urgent_line(monkeypatch):
    from backend.app.services.care_journey import personal_care as pc

    monkeypatch.setattr(pc, "_call_model", lambda *a, **k: ["با سمت دیگر بجو.", "آب‌نمک ولرم."])
    out = pc.personal_care_block(["دندان عقلم درد می‌کند"], "fa", "dental", "دندانپزشکی")
    assert out.endswith(sedi_copy.t("journey.care.emergency.dental", "fa")) and "۱۱۵" not in out


@pytest.mark.parametrize("message, field", [("دندانپزشک خوب در تهرانپارس معرفی کن", "dental"), ("چشم‌پزشک در پردیس معرفی کن", "eye"),
                                            ("کلینیک فیزیوتراپی در پردیس", "msk")])
def test_a_named_field_gets_its_own_interview_not_the_generic_one(monkeypatch, message, field):
    from backend.app.services.i10 import commitment_followup as cf

    monkeypatch.setattr(journey, "_journey_open", lambda db, uid: True)
    monkeypatch.setattr(cf, "create_journey_followup", lambda *a, **k: object())
    out = journey.intake_message(object(), 1, message, "fa", intake_done=False)
    assert out.endswith(sedi_copy.t(f"journey.interview.{field}", "fa")) and journey.is_interview_reply(out)


@pytest.mark.parametrize("message, expect", [("یه استخر خوب در تهرانپارس معرفی کن", "journey.interview.swim"),
                                             ("آرایشگاه زنانه در شیراز معرفی کن", "journey.interview.beauty"),
                                             ("فروشگاه لوازم آرایشی در تهرانپارس معرفی کن", None)])
def test_a_service_asks_its_own_short_questions_and_a_shop_none(message, expect):
    out = journey.intake_message(object(), 1, message, "fa", intake_done=False)
    if expect is None:
        assert out is None
    else:
        assert out == sedi_copy.t("journey.intake.lead_service", "fa") + "\n\n" + sedi_copy.t(expect, "fa") and journey.is_interview_reply(out)


def test_after_a_service_list_comes_its_practical_tip_without_an_urgent_line():
    out = journey.results_block(object(), 1, "یه استخر خوب در تهرانپارس معرفی کن", "fa")
    assert out == sedi_copy.t("journey.care.swim", "fa") and "اورژانس" not in out
    assert journey.results_block(object(), 1, "فروشگاه لوازم آرایشی در تهرانپارس معرفی کن", "fa") is None


@pytest.mark.parametrize("text, bare", [("دندانپزشک", True), ("متخصص قلب", True), ("a dentist", True), ("یه دندانپزشک خوب", True),
                                        ("دندونم درد میکنه", False), ("به خاطر دندونم", False), ("دندان عقلم از دیروز درد می‌کند", False)])
def test_the_fields_name_alone_is_not_an_explanation(text, bare):
    assert sl.is_bare_field_word(text) is bare
    if bare:
        assert not journey._answers_the_interview(text, "fa")


@pytest.mark.parametrize("specialty, entity, key", [("ارتوپدی", cn.CareNavEntity.SPECIALIST, "care_nav.related.msk"),
                                                    ("تغذیه", cn.CareNavEntity.SPECIALIST, "care_nav.related.nutrition"),
                                                    ("باشگاه ورزشی", cn.CareNavEntity.SERVICE, "care_nav.related.gym"),
                                                    ("فیزیوتراپی", cn.CareNavEntity.SPECIALTY_CENTER, None),
                                                    ("قلب", cn.CareNavEntity.SPECIALIST, None)])
def test_the_related_field_is_named_once_after_the_list(specialty, entity, key):
    line = cn._related_line(cn.CareNavRequest(entity=entity, specialty_or_service=specialty, city="تهران", language="fa"))
    assert line == ("\n\n" + sedi_copy.t(key, "fa") if key else "")


@pytest.mark.parametrize("key", ["care_nav.related.msk", "care_nav.related.mind", "care_nav.related.nutrition", "care_nav.related.gym",
                                 "care_nav.related.trainer"])
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_related_line_quotes_requests_that_really_start_the_search(key, lang):
    """Codex P2 (PR 233): what the line tells the user to write must itself be a find request on the deterministic path."""
    import re

    quoted = re.findall(r"«([^»]+)»", sedi_copy.t(key, lang))
    assert quoted
    for q in quoted:
        assert cn.is_care_navigation_query(q), (lang, q)


@pytest.mark.parametrize("message", ["دندانپزشک نزدیک استخر در تهران معرفی کن", "find a dentist near the gym in Tehran",
                                     "متخصص پوست نزدیک آرایشگاه الف در شیراز معرفی کن"])
def test_p2_a_service_named_as_a_landmark_keeps_the_doctor_request(message):
    assert sl.find_service(message) is None
    assert cn.parse_care_nav_request(message, language="fa").entity is cn.CareNavEntity.SPECIALIST


@pytest.mark.parametrize("message", ["یه استخر خوب در تهرانپارس معرفی کن", "آرایشگاه زنانه خوب در شیراز معرفی کن"])
def test_p2_a_service_miss_points_to_a_map_never_to_doctor_booking_sites(message):
    req = cn.parse_care_nav_request(message, language="fa")
    links = cn.directory_search_links(req)
    assert links and all("google.com/maps" in url for _label, url in links)
    assert "paziresh24" not in cn.no_result_message_for(req) and "doctoreto" not in cn.no_result_message_for(req)


# --- 3. no self-doubt (the pilot reply) + «not yet» -------------------------------------------------------------------------------------------
PILOT = ("اشکالی ندارد، جواد؛ هنوز تماس نگرفتن برای چکاپ مانعی نیست. شماره‌هایی که در پیام‌های قبلی آمده‌اند را تأییدشده فرض نکن، چون بخشی از "
         "اطلاعات ناقص بود. یک گزینه را انتخاب کن و پیش از رفتن، شماره و نشانی مطب را از سامانهٔ معتبر نوبت‌دهی بررسی کن؛ برای چکاپ دوره‌ای هم "
         "متخصص قلب و عروق مناسب است. الان وضعیت چطور است؟")


def test_the_pilot_doubt_sentences_are_removed():
    out = pn.strip_self_doubt(PILOT)
    for bad in ("فرض نکن", "ناقص", "بررسی کن"):
        assert bad not in out
    assert "متخصص قلب و عروق مناسب است" in out


@pytest.mark.parametrize("reply", ["These numbers are not verified, please check them.", "The list may be outdated.",
                                   "هذه الأرقام غير مؤكدة.", "فهرست قبلی ناقص بود و ممکن است به‌روز نباشد."])
def test_doubt_in_every_language_is_detected(reply):
    assert pn._DOUBT.search(reply)


@pytest.mark.parametrize("message", ["تماس نگرفتم", "هنوز نه", "با هیچ‌کدوم تماس نگرفتم", "هنوز وقت نگرفتم", "not yet", "I haven't called them", "لم أتصل بعد"])
def test_not_yet_is_recognised(message):
    assert pn.says_not_yet(message)


@pytest.mark.parametrize("message", ["هیچ‌کدوم مناسب نبودن", "نمی‌خوام تماس بگیرم", "تماس گرفتم", "قرصمو هنوز نخوردم ولی خوبم و امروز کلی کار کردم تا شب"])
def test_not_yet_is_not_confused(message):
    assert not pn.says_not_yet(message)


def test_not_yet_after_an_introduction_shows_the_same_doctors_calmly(db, user, orch):
    first = _turn(orch, user, _FIRST)
    out = _turn(orch, user, "تماس نگرفتم")
    assert _names(out) == _names(first) and out.message.startswith(sedi_copy.t("care_nav.again.not_yet", "fa"))
    assert "GEN" not in out.message


def test_the_doubt_guard_acts_only_inside_the_open_doctor_talk(db, user, orch, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(pn, "_latest_intro", lambda *a, **k: None)
        assert pn.guard_self_doubt(db, user.id, PILOT, "fa", user_message="تماس نگرفتم") == PILOT      # no introduction: untouched
    _turn(orch, user, _FIRST)
    out = pn.guard_self_doubt(db, user.id, PILOT, "fa", user_message="تماس نگرفتم")
    assert "فرض نکن" not in out and "ناقص" not in out
    only_doubt = "شماره‌ها را تأییدشده فرض نکن."
    assert pn.guard_self_doubt(db, user.id, only_doubt, "fa", user_message="تماس گرفتم ولی جواب ندادن") == sedi_copy.t("care_nav.booking.encourage", "fa")
    assert pn.guard_self_doubt(db, user.id, PILOT, "fa", user_message="برای شام چی بخورم؟") == PILOT  # another subject: untouched


# --- 4. the welcome finds the morning introduction after an afternoon pause ---------------------------------------------------------------
def test_the_welcome_finds_the_introduction_after_a_pause(db, user):
    _intro(db, user, NOW - timedelta(hours=7))
    _row(db, user, "تماس نگرفتم", "اشکالی ندارد. با کدام تماس می‌گیری؟", NOW - timedelta(hours=2))
    out = lc.continuation(db, user.id, "fa", now=NOW)
    assert out and "متخصص قلب" in out and "«" not in out



# --- Codex round 2 (PR 233) --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("message, answer", [("یه مربی بدنسازی خصوصی معرفی کن", "سه روز در هفته، در خانه"),
                                             ("find me a personal trainer in Tehran", "Three days a week, at home."),
                                             ("یه استخر خوب در تهرانپارس معرفی کن", "برای پسرم، عصرها بعد از ساعت ۵")])
def test_p2_a_service_interview_answer_is_never_a_symptom_episode(monkeypatch, message, answer):
    stored = []
    monkeypatch.setattr(journey, "_store_episode", lambda db, uid, text: stored.append(text) or True)
    asked = journey.intake_message(object(), 1, message, "fa" if "معرفی" in message else "en", intake_done=False)
    assert journey.is_service_interview_reply(asked)
    assert journey.record_answer(object(), 1, answer, asked) is False and stored == []


def test_p2_a_medical_interview_answer_is_still_recorded(monkeypatch):
    from backend.app.services.i10 import commitment_followup as cf

    stored = []
    monkeypatch.setattr(journey, "_store_episode", lambda db, uid, text: stored.append(text) or True)
    monkeypatch.setattr(journey, "_journey_open", lambda db, uid: True)
    monkeypatch.setattr(cf, "create_journey_followup", lambda *a, **k: object())
    asked = journey.intake_message(object(), 1, "دندانپزشک خوب در تهرانپارس معرفی کن", "fa", intake_done=False)
    assert not journey.is_service_interview_reply(asked)
    assert journey.record_answer(object(), 1, "دندان عقلم از دیروز درد می‌کند", asked) is True and stored


@pytest.mark.parametrize("message", ["یه استخر دیگه معرفی کن", "find me another pool", "یه دندانپزشک دیگه معرفی کن"])
def test_p2_another_service_or_field_after_a_gym_list_is_a_new_search(message):
    state = {"v": 1, "entity": "SERVICE", "specialty": "باشگاه ورزشی", "city": "تهران", "keys": [], "names": []}
    assert pn._names_another_search(message, state)
    assert not pn._names_another_search("یه باشگاه دیگه معرفی کن", state)  # the same service: the next five


# --- Codex round 3 (PR 233; cap reached) -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("message", ["I went to the gym near my house today", "باشگاه نزدیک خونه امروز بسته بود", "استخر نزدیک ما خیلی شلوغه",
                                     "the spa near work was nice"])
def test_p2_a_report_with_near_is_not_a_service_request(message):
    assert not cn.is_care_navigation_query(message), message


@pytest.mark.parametrize("message", ["استخر نزدیک تهرانپارس؟", "یه باشگاه نزدیک خونه می‌خوام", "any gym near me in Tehran?", "أريد نادي رياضي قريب"])
def test_p2_near_with_a_question_or_wish_is_still_a_request(message):
    assert cn.is_care_navigation_query(message), message


def test_p2_the_next_five_of_a_service_skips_the_ones_shown_before_the_limit(monkeypatch):
    names = [f"باشگاه {i}" for i in range(8)]
    rows = [{"name": n, "specialty": "باشگاه", "city": "تهران", "address": f"تهرانپارس، خیابان {i}", "phone": "02177000000",
             "source_url": f"https://club{i}.ir/", "visit_days": [], "rating": "", "rating_count": ""} for i, n in enumerate(names)]
    monkeypatch.setattr(wl, "web_lookup_enabled", lambda: True)
    monkeypatch.setattr(wl, "_take_quota", lambda: True)
    monkeypatch.setattr(wl, "_take_request_budget", lambda: True)
    monkeypatch.setattr(wl, "_call_web_search", lambda *a, **k: [dict(r) for r in rows])
    monkeypatch.setattr(wl, "verify_and_rank", lambda results, **k: results)
    wl._cache.clear()
    first = wl.search_web_providers(entity="SERVICE", specialty="باشگاه ورزشی", city="تهران", province=None, area="تهرانپارس")
    shown = [r["name"] for r in first]
    second = wl.search_web_providers(entity="SERVICE", specialty="باشگاه ورزشی", city="تهران", province=None, area="تهرانپارس", exclude_names=shown)
    assert len(first) == 5 and second and not set(r["name"] for r in second) & set(shown)
    wl._cache.clear()

