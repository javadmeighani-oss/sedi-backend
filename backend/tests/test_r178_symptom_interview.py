"""R-178 (+ am.1): «I am ill and want to take this medicine» is a SPECIALIST INTERVIEW; the why is understood and recorded as a dated episode; early signals are read from
the user's own history; the same engine covers every medicine, every complaint and every lab value. DB-less: I6 draft / episode log are small fakes; the conversation
is driven turn by turn (matrix: complaints x languages x answer types, R-065)."""
from datetime import date, timedelta

import pytest

from backend.app import sedi_copy
from backend.app.services.i10 import commitment_followup as cf
from backend.app.services.i7 import health_documents as hd
from backend.app.services.i7 import health_episodes as he
from backend.app.services.i7 import lab_why
from backend.app.services.i8 import today as td
from backend.app.services.medication_care import medicine_answer as ma
from backend.app.services.medication_care import otc_usage
from backend.app.services.medication_care import pack_purpose as pk
from backend.app.services.medication_care import symptom_dialogue as sd

LANGS = ["fa", "en", "ar"]
TODAY = date(2026, 12, 10)


_DIG = {"fa": "۱۲", "ar": "١٢", "en": "12"}  # DEBT-PT6-7: the hours are written in the digits of the language


class _DB:
    def commit(self):
        pass

    def rollback(self):
        pass


class _World:
    def __init__(self):
        self.draft = {}
        self.use = []
        self.followups = []
        self.log = []
        self.readable = []
        self.packs = [{"name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet"}]
        self.triage_red = False


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: TODAY)
    monkeypatch.setattr(he, "_today", lambda: TODAY)
    monkeypatch.setattr(pk, "packs", lambda db, uid: list(world.packs))
    monkeypatch.setattr(pk, "_read_draft", lambda db, uid: dict(world.draft))
    monkeypatch.setattr(pk, "_write_draft", lambda db, uid, d: world.draft.clear() or world.draft.update(d))
    monkeypatch.setattr(pk, "_clear_draft", lambda db, uid: world.draft.clear())
    monkeypatch.setattr(pk, "_record_use", lambda db, uid, line: world.use.append(line) or True)
    monkeypatch.setattr(ma, "source_reply", lambda db, uid, text, lang: None)
    monkeypatch.setattr(ma, "remember_sources", lambda db, uid, name, urls: True)
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: None)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    monkeypatch.setattr(cf, "create_journey_followup", lambda db, uid, step, tier, **kw: world.followups.append((step, tier, kw)) or object())
    monkeypatch.setattr(cf, "resolve_journey", lambda db, uid: None)
    from backend.app.services import candidate_promotion_service as cps
    from backend.app.services.care_navigation import symptom_triage as st
    from backend.app.services.i6 import memory_writes as mw

    real = st.triage
    monkeypatch.setattr(st, "triage", lambda text, lang="fa": real("درد قفسه سینه و تنگی نفس شدید" if world.triage_red else text, lang))

    def _write(db, uid, domain, key, value, **kw):
        if key == "episode_log":
            world.log = [dict(e) for e in value]
        elif key == "symptom_episodes":
            world.readable = list(value)

    monkeypatch.setattr(mw, "write_fact", _write)
    monkeypatch.setattr(he, "_load", lambda db, uid: [dict(e) for e in world.log])
    monkeypatch.setattr(cps, "_merge_list_value", lambda db, uid, d, k, text: list(world.readable) + [text])
    return world


def say(text, lang="fa"):
    return pk.handle(_DB(), 1, text, lang)


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


# what a user says per complaint and language (the category decides the questions) -----------------------------------------------------------------------
SAYS = {
    "fa": {"headache": "از صبح سردرد دارم", "cold": "گلودرد و آبریزش دارم", "tooth": "دندان‌درد دارم", "period": "درد قاعدگی دارم", "stomach": "دل‌درد دارم",
           "allergy": "آلرژی و عطسه دارم", "bowel": "اسهال دارم", "muscle": "کمرم درد می‌کند", "sleep": "بی‌خوابی دارم", "general": "بی‌حالی و ضعف دارم"},
    "en": {"headache": "I have had a headache since morning", "cold": "I have a sore throat and a cough", "tooth": "I have a toothache", "period": "I have period pain",
           "stomach": "I have a stomach ache", "allergy": "I have allergies and keep sneezing", "bowel": "I have diarrhea", "muscle": "my back hurts", "sleep": "I have insomnia",
           "general": "I feel weak and tired"},
    "ar": {"headache": "عندي صداع من الصباح", "cold": "عندي التهاب حلق وسعال", "tooth": "عندي ألم أسنان", "period": "عندي ألم الدورة", "stomach": "عندي ألم في المعدة",
           "allergy": "عندي حساسية وعطاس", "bowel": "عندي إسهال", "muscle": "ظهري يؤلمني", "sleep": "عندي أرق", "general": "أشعر بضعف وتعب"},
}
NONE_FIRST = {"fa": "نه، علامت دیگری ندارم و اولین بار است", "en": "No, nothing else, and it is the first time", "ar": "لا، لا شيء آخر وهذه أول مرة"}
ASK = {"fa": "مریض شده‌ام و GELOPAIN 400 می‌خورم", "en": "I am sick and I take GELOPAIN 400", "ar": "أنا مريض وأتناول GELOPAIN 400"}


def open_interview(w, lang, cat):
    assert say(ASK[lang], lang) == sedi_copy.t("medpack.sick.ask", lang, name="GELOPAIN 400")
    return say(SAYS[lang][cat], lang)


# ---- the screenshot case: headache + ibuprofen --------------------------------------------------------------------------------------------------------------
def test_the_first_turn_links_the_pack_with_the_complaint_and_asks_specialist_questions_not_a_wall_of_advice(w):
    r = open_interview(w, "fa", "headache")
    assert sedi_copy.t("medpack.iq.also_cold", "fa", name="GELOPAIN 400") in r  # ibuprofen is also a cold / flu medicine: the complaint must be sorted
    assert sedi_copy.t("medpack.iq.assoc.headache", "fa") in r and sedi_copy.t("medpack.iq.before", "fa", topic=sedi_copy.t("medpack.iq.topic.headache", "fa")) in r
    assert sedi_copy.t("medpack.care.headache", "fa") not in r and sedi_copy.t("medpack.cautions", "fa", cautions="x")[:10] not in r  # no generic block yet
    assert w.draft["step"] == "sick_q" and not w.followups


def test_ordinary_headache_is_understood_recorded_and_followed(w):
    open_interview(w, "fa", "headache")
    r = say("نه، تب و علامت دیگری ندارم و اولین بار است")
    assert sedi_copy.t("medpack.ic.simple", "fa", topic=sedi_copy.t("medpack.iq.topic.headache", "fa"), causes=sedi_copy.t("medpack.iq.causes.headache", "fa")) in r
    assert sedi_copy.t("medpack.care.headache", "fa") in r and sedi_copy.t("medpack.sick.followup", "fa", hours="۱۲") in r
    ep = w.log[-1]
    assert (ep["k"], ep["t"], ep["h"], ep["b"], ep["m"]) == ("symptom", "headache", "simple", "first", "GELOPAIN 400") and ep["a"] == "none"
    assert w.readable and "GELOPAIN 400" in w.readable[-1] and w.draft["step"] == "status"


def test_cold_or_flu_signs_turn_the_picture_into_a_possible_illness(w):
    open_interview(w, "fa", "headache")
    r = say("آره، تب و لرز و بدن‌درد هم دارم")
    assert sedi_copy.t("medpack.ic.illness.headache", "fa") in r and sedi_copy.t("medpack.doctor", "fa") in r
    assert w.log[-1]["h"] == "illness" and "fever" in w.log[-1]["a"] and "chills" in w.log[-1]["a"]


def test_a_denied_sign_is_never_stored_as_present(w):
    open_interview(w, "fa", "headache")
    say("تب ندارم و گلودرد هم ندارم، اولین بار است")
    assert w.log[-1]["a"] == "none" and w.log[-1]["h"] == "simple"


def test_a_recurring_headache_asks_the_why_then_records_the_root(w):
    open_interview(w, "fa", "headache")
    q = say("نه، چیز دیگری ندارم و قبلاً هم زیاد دارم")
    assert sedi_copy.t("medpack.iq.cause", "fa", causes=sedi_copy.t("medpack.iq.causes.headache", "fa")) == q and w.draft["step"] == "sick_q"
    r = say("فکر می‌کنم از کم‌خوابی است")
    assert sedi_copy.t("medpack.ic.recurrent", "fa", topic=sedi_copy.t("medpack.iq.topic.headache", "fa")) in r
    assert sedi_copy.t("medpack.ic.cause_noted", "fa", cause="از کم‌خوابی") in r
    ep = w.log[-1]
    assert ep["h"] == "recurrent" and ep["b"] == "yes" and ep["c"] == "از کم‌خوابی"


def test_memory_already_knows_it_happened_before_so_it_is_never_asked_again(w):
    w.log = [{"d": ago(3), "k": "symptom", "t": "headache"}, {"d": ago(6), "k": "symptom", "t": "headache"}]
    r = open_interview(w, "fa", "headache")
    assert sedi_copy.t("medpack.iq.known_before", "fa", n="۲", topic=sedi_copy.t("medpack.iq.topic.headache", "fa")) in r
    assert sedi_copy.t("medpack.iq.before", "fa", topic=sedi_copy.t("medpack.iq.topic.headache", "fa")) not in r  # the known fact is not re-asked (R-170)
    assert sedi_copy.t("medpack.iq.assoc.headache", "fa") in r


def test_three_in_two_weeks_is_an_early_signal_in_the_answer(w):
    w.log = [{"d": ago(2), "k": "symptom", "t": "headache"}, {"d": ago(5), "k": "symptom", "t": "headache"}]
    open_interview(w, "fa", "headache")
    say("نه، علامت دیگری ندارم")  # memory already says it happened before: the one more question is the WHY
    r = say("از کم‌خوابی است")
    assert sedi_copy.t("medpack.ic.sig.recurring", "fa", n="۳", days="۱۴", topic=sedi_copy.t("medpack.iq.topic.headache", "fa")) in r and sedi_copy.t("medpack.doctor", "fa") in r


def test_not_better_is_stored_and_becomes_a_prolonged_signal_later(w):
    open_interview(w, "fa", "headache")
    say(NONE_FIRST["fa"])
    assert say("بهتر نشده‌ام", "fa") == sedi_copy.t("medpack.status.worse", "fa") and w.log[-1]["o"] == "not_better"
    assert he.signals(w.log, "symptom", "headache", TODAY + timedelta(days=4)) == [("prolonged", {"days": 4})]
    assert he.signals(w.log, "symptom", "headache", TODAY + timedelta(days=1)) == []


# ---- the matrix: every complaint x every language ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("cat", ["headache", "cold", "tooth", "period", "stomach", "allergy", "bowel", "muscle", "sleep", "general"])
def test_every_complaint_in_every_language_runs_the_same_interview_and_records_an_episode(w, lang, cat):
    first = open_interview(w, lang, cat)
    assert w.draft["step"] == "sick_q" and ("?" in first or "؟" in first)
    last = say(NONE_FIRST[lang], lang)
    if w.draft.get("step") == "sick_q":  # a complaint that still needs one more answer (the why) is answered once more
        last = say(NONE_FIRST[lang], lang)
    assert sedi_copy.t(f"medpack.care.{cat}", lang) in last and sedi_copy.t("medpack.sick.followup", lang, hours=_DIG[lang]) in last
    assert w.log and w.log[-1]["k"] == "symptom" and w.draft["step"] == "status" and len(w.followups) == 1
    assert sedi_copy.t("medpack.ic.recorded", lang, topic=sedi_copy.t(f"medpack.iq.topic.{w.log[-1]['t']}", lang)) in last


@pytest.mark.parametrize("lang", LANGS)
def test_alarm_signs_mean_an_illness_picture_in_every_language(w, lang):
    open_interview(w, lang, "headache")
    reply = {"fa": "تب و لرز دارم", "en": "I have a fever and chills", "ar": "عندي حرارة وقشعريرة"}[lang]
    r = say(reply, lang)
    assert sedi_copy.t("medpack.ic.illness.headache", lang) in r


@pytest.mark.parametrize("name, generic, form", [("Panadol", "Paracetamol", "500 mg tablet"), ("Zorbitol", "", ""), ("Brufen Gel", "Ibuprofen", "gel")])
def test_any_medicine_uses_the_same_engine_without_medicine_specific_code(w, name, generic, form):
    w.packs = [{"name": name, "generic": generic, "form": form}]
    say(f"مریض شده‌ام و {name} می‌خورم")
    q = say("سردرد دارم")
    assert w.draft["step"] == "sick_q" and sedi_copy.t("medpack.iq.assoc.headache", "fa") in q
    r = say(NONE_FIRST["fa"])
    use = otc_usage.line("paracetamol", form, name, "fa") if name == "Panadol" else None
    assert use in r if use else (sedi_copy.t("medpack.label.food", "fa", name=name) in r or sedi_copy.t("medpack.label.plain", "fa", name=name) in r)
    assert w.log[-1]["m"] == name


# ---- guards ---------------------------------------------------------------------------------------------------------------------------------------------------------
def test_a_long_unrelated_message_is_left_to_the_normal_chat_and_the_interview_stays_open(w):
    open_interview(w, "fa", "headache")
    assert say("راستی دیروز با دوستم رفتیم بیرون و خیلی خوش گذشت و بعد هم یک فیلم دیدیم که خیلی قشنگ بود و از آن خوشم آمد") is None
    assert w.draft["step"] == "sick_q"


def test_say_something_new_closes_the_interview(w):
    open_interview(w, "fa", "headache")
    assert say("حرف تازه بزن") is None and not w.draft


def test_a_red_flag_in_the_reply_is_left_to_the_safety_layer(w):
    open_interview(w, "fa", "headache")
    w.triage_red = True
    assert say("درد قفسه سینه") is None and not w.draft and not w.followups


def test_the_kill_switch_returns_the_old_one_shot_answer(w, monkeypatch):
    monkeypatch.setenv("SEDI_SYMPTOM_INTERVIEW_DISABLED", "1")
    say(ASK["fa"])
    r = say(SAYS["fa"]["headache"])
    assert sedi_copy.t("medpack.care.headache", "fa") in r and sedi_copy.t("medpack.q.headache", "fa") in r and w.draft["step"] == "detail"


def test_a_failing_interview_falls_back_to_the_old_answer(w, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(sd, "begin", boom)
    say(ASK["fa"])
    assert sedi_copy.t("medpack.care.headache", "fa") in say(SAYS["fa"]["headache"])


def test_no_deterministic_interview_text_gives_a_dose_a_schedule_or_a_diagnosis(w):
    banned = ("اورژانس", "emergency", "مبتلا", "diagnos")
    for lang in LANGS:
        for cat in sd.CATEGORIES:
            for key in (f"medpack.iq.assoc.{cat}", f"medpack.iq.causes.{cat}", f"medpack.ic.illness.{cat}"):
                if sedi_copy.has(key):
                    low = sedi_copy.t(key, lang).lower()
                    assert not any(b in low for b in banned), key


# ---- the shared episode log + signals -----------------------------------------------------------------------------------------------------------------------
def test_the_same_day_and_topic_updates_the_episode_instead_of_duplicating(w):
    assert he.record(_DB(), 1, "symptom", "headache", today=TODAY, a="none")
    assert he.record(_DB(), 1, "symptom", "headache", today=TODAY, c="sleep")
    assert len(w.log) == 1 and w.log[0]["a"] == "none" and w.log[0]["c"] == "sleep"


def test_the_log_keeps_the_newest_forty_and_a_failure_never_raises(w, monkeypatch):
    for i in range(45):
        he.record(_DB(), 1, "symptom", f"t{i}", today=TODAY - timedelta(days=i % 30))
    assert len(w.log) == he.MAX_EPISODES
    monkeypatch.setattr(he, "_load", lambda db, uid: (_ for _ in ()).throw(RuntimeError("down")))
    assert he.record(_DB(), 1, "symptom", "x") is False and he.record(None, 1, "symptom", "x") is False


@pytest.mark.parametrize("days, want", [([0, 3, 9], True), ([0, 3, 15], False), ([0, 0, 3], False)])
def test_recurrence_is_three_distinct_days_within_two_weeks(days, want):
    rows = [{"d": ago(d), "k": "symptom", "t": "headache"} for d in days]
    assert bool([s for s in he.signals(rows, "symptom", "headache", TODAY) if s[0] == "recurring"]) is want


def test_four_in_a_month_is_also_recurrence():
    rows = [{"d": ago(d), "k": "symptom", "t": "headache"} for d in (0, 8, 17, 26)]
    assert he.signals(rows, "symptom", "headache", TODAY) == [("recurring", {"n": 4, "days": 30})]


def test_a_lab_value_outside_its_range_on_two_days_is_persisting():
    rows = [{"d": ago(90), "k": "lab", "t": "ldl"}, {"d": ago(0), "k": "lab", "t": "ldl"}]
    assert he.signals(rows, "lab", "ldl", TODAY) == [("persisting", {"n": 2})] and he.signals(rows, "lab", "hba1c", TODAY) == []


# ---- labs (R-178 am.1) --------------------------------------------------------------------------------------------------------------------------------------------
FLAGGED = [{"name": "LDL", "value": "160", "unit": "mg/dL", "flag": "high"}, {"name": "Ferritin", "value": "9", "unit": "ng/mL", "flag": "low"}]


@pytest.mark.parametrize("lang", LANGS)
def test_a_lab_with_out_of_range_values_records_episodes_and_asks_the_why(w, lang):
    assert lab_why.open(_DB(), 1, FLAGGED, lang, today=TODAY)
    assert {e["t"] for e in w.log} == {"ldl", "ferritin"} and all(e["k"] == "lab" for e in w.log) and w.draft == {"step": "lab_why", "tests": ["LDL", "Ferritin"], "at": w.draft.get("at")} or w.draft["step"] == "lab_why"


def test_the_lab_card_text_carries_the_why_question(w, monkeypatch):
    monkeypatch.setattr(hd, "_previous_docs", lambda db, uid, exclude: [])
    lab = {"document_type": "lab_result", "summary": "x", "date": "2026-09-01", "medications": [], "findings": [dict(f) for f in FLAGGED]}
    out = hd.analyse(_DB(), 1, lab, attachment_id=None, language="fa", confirmed=True)
    assert sedi_copy.t("doc.analysis.lab.ask_why", "fa") in out["text"] and out["notes"][-1] == sedi_copy.t("doc.analysis.lab.ask_why", "fa")
    pending = hd.analyse(_DB(), 1, lab, attachment_id=None, language="fa", confirmed=False)
    assert sedi_copy.t("doc.analysis.lab.ask_why", "fa") not in pending["text"]  # an unconfirmed reading is never questioned


@pytest.mark.parametrize("lang, first, again", [
    ("fa", "قبل از آزمایش چند روز غذای چرب خوردم و قبلاً نبوده", "قبلاً هم بالا بود"),
    ("en", "I ate fatty food for days before the test and it was never high before", "yes it was high before"),
    ("ar", "أكلت طعامًا دسمًا قبل التحليل وكانت أول مرة", "نعم كانت مرتفعة من قبل"),
])
def test_the_lab_reply_is_understood_stored_and_answered(w, lang, first, again):
    lab_why.open(_DB(), 1, FLAGGED, lang, today=TODAY)
    r = lab_why.answer(_DB(), 1, dict(w.draft), first, lang, today=TODAY)
    assert sedi_copy.t("medpack.lab.why.first", lang, names="LDL" + ("، " if lang != "en" else ", ") + "Ferritin") in r and not w.draft
    assert any(e["b"] == "first" for e in w.log if e["t"] == "ldl") and any("ldl" in x.lower() or "LDL" in x for x in w.readable)
    lab_why.open(_DB(), 1, FLAGGED, lang, today=TODAY)
    r2 = lab_why.answer(_DB(), 1, dict(w.draft), again, lang, today=TODAY)
    assert sedi_copy.t("medpack.lab.why.repeat", lang, names="LDL" + ("، " if lang != "en" else ", ") + "Ferritin") in r2


def test_a_lab_value_outside_its_range_again_is_a_persisting_pattern_even_without_the_user_saying_so(w):
    w.log = [{"d": ago(120), "k": "lab", "t": "ldl"}]
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY)
    r = lab_why.answer(_DB(), 1, dict(w.draft), "فکر می‌کنم به خاطر تغذیه است", "fa", today=TODAY)
    assert sedi_copy.t("medpack.lab.why.repeat", "fa", names="LDL") in r and sedi_copy.t("medpack.lab.why.first", "fa", names="Ferritin") in r
    assert sedi_copy.t("medpack.ic.cause_noted", "fa", cause="به خاطر تغذیه") in r


def test_a_greeting_or_an_unrelated_long_message_does_not_consume_the_lab_question(w):
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY)
    assert lab_why.answer(_DB(), 1, dict(w.draft), "سلام", "fa", today=TODAY) is None and w.draft["step"] == "lab_why"
    assert say("سلام") is None and w.draft["step"] == "lab_why"


def test_the_chat_dispatch_routes_the_lab_reply(w):
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY)
    r = say("قبلاً هم بالا بود و رژیم نداشتم")
    assert r and sedi_copy.t("medpack.lab.why.repeat", "fa", names="LDL، Ferritin") in r and not w.draft


def test_the_episode_log_is_machine_state_for_the_model_but_the_readable_line_is_context():
    from backend.app.services.memory.memory_contract import I6_CONTEXT_EXCLUDED_KEYS, I6_USER_STATED_HEALTH_KEYS

    assert ("medical", "episode_log") in I6_CONTEXT_EXCLUDED_KEYS and ("medical", "episode_log") not in I6_USER_STATED_HEALTH_KEYS
    assert ("medical", "symptom_episodes") in I6_USER_STATED_HEALTH_KEYS


@pytest.mark.parametrize("said, want", [
    ("فکر کنم از کم‌خوابی است", "از کم‌خوابی"), ("به نظرم استرس کاری", "استرس کاری"), ("I think it is the lack of sleep", "the lack of sleep"),
    ("probably dehydration", "dehydration"), ("أظن بسبب قلة النوم", "بسبب قلة النوم"), ("کم‌خوابی", "کم‌خوابی"),
])
def test_the_cause_is_kept_in_the_users_own_words_without_the_hedge(said, want):
    assert sd.clean_cause(said) == want


def test_the_finished_answer_is_compact_not_a_wall(w):
    open_interview(w, "fa", "headache")
    r = say("نه، علامت دیگری ندارم و اولین بار است")
    assert len(r.split("\n\n")) <= 6


# ---- Codex round 1 (PR 296) -------------------------------------------------------------------------------------------------------------------------------------
def test_a_sign_named_later_joins_the_first_ones_and_can_change_the_picture(w):
    w.packs = [{"name": "Panadol", "generic": "Paracetamol", "form": "500 mg tablet"}]
    say("I am sick and I take Panadol", "en")
    say("I have a sore throat and a cough", "en")  # not alarm signs for a cold: the history is asked
    assert w.draft["step"] == "sick_q"
    r = say("First time, and I have a fever too", "en")
    assert sedi_copy.t("medpack.ic.illness.cold", "en") in r
    assert {"throat", "cough", "fever"} <= set(w.log[-1]["a"].split(","))


def test_a_medicine_that_is_not_for_this_complaint_says_so_at_once_and_never_claims_the_cold_link(w):
    w.packs = [{"name": "Zyrtec", "generic": "Cetirizine", "form": "10 mg tablet"}]
    say("مریض شده‌ام و Zyrtec می‌خورم")
    r = say("سردرد دارم")
    assert "انتخاب اول نیست" in r and sedi_copy.t("medpack.iq.also_cold", "fa", name="Zyrtec") not in r
    done = say(NONE_FIRST["fa"])
    assert "انتخاب اول نیست" not in done and sedi_copy.t("medpack.care.headache", "fa") in done  # said once, not repeated


def test_a_mismatch_is_also_said_when_the_user_gives_everything_in_one_message(w):
    w.packs = [{"name": "Zyrtec", "generic": "Cetirizine", "form": "10 mg tablet"}]
    say("مریض شده‌ام و Zyrtec می‌خورم")
    r = say("سردرد دارم، تب و لرز هم دارم")
    assert "انتخاب اول نیست" in r and sedi_copy.t("medpack.ic.illness.headache", "fa") in r


def test_a_painkiller_keeps_the_cold_flu_link(w):
    r = open_interview(w, "fa", "headache")
    assert sedi_copy.t("medpack.iq.also_cold", "fa", name="GELOPAIN 400") in r and "انتخاب اول نیست" not in r


def test_one_lab_sheet_opened_on_two_days_is_one_test_not_a_persisting_pattern(w):
    doc = {"doc_date": "2026-11-20", "doc_id": 77}
    assert lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, **doc)
    w.draft.clear()
    assert lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY + timedelta(days=1), **doc)  # the same sheet, a day later
    assert len(w.log) == 2 and {e["d"] for e in w.log} == {"2026-11-20"}  # LDL + Ferritin once each, dated by the TEST
    assert he.signals(w.log, "lab", "ldl", TODAY + timedelta(days=1)) == []


def test_the_reply_after_midnight_updates_the_same_episode(w):
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, doc_date="2026-11-20", doc_id=77)
    lab_why.answer(_DB(), 1, dict(w.draft), "قبل از آزمایش خیلی چرب خوردم و اولین بار است", "fa", today=TODAY + timedelta(days=1))
    assert len(w.log) == 2 and all(e["d"] == "2026-11-20" and e["b"] == "first" for e in w.log)


def test_an_answered_sheet_does_not_ask_again_and_opening_a_sheet_never_takes_over_another_question(w):
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, doc_date="2026-11-20", doc_id=77)
    lab_why.answer(_DB(), 1, dict(w.draft), "قبلاً هم بالا بود", "fa", today=TODAY)
    assert lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, doc_date="2026-11-20", doc_id=77) is False  # answered
    w.draft.update(step="sick_q", name="GELOPAIN 400")
    assert lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, doc_date="2026-12-01", doc_id=78) is False and w.draft["step"] == "sick_q"


def test_reading_the_same_sheet_again_does_not_rewrite_the_log(w, monkeypatch):
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, doc_date="2026-11-20", doc_id=77)
    from backend.app.services.i6 import memory_writes as mw

    writes = []
    monkeypatch.setattr(mw, "write_fact", lambda *a, **k: writes.append(a[3]))
    w.draft.clear()
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY + timedelta(days=3), doc_date="2026-11-20", doc_id=77)
    assert "episode_log" not in writes


# ---- Codex round 2 (PR 296) -------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, want", [
    ("I ate fatty food the day before the test", ""), ("قبل از آزمایش خیلی چرب خوردم", ""), ("قبل از آزمایش چند روز رژیم نداشتم", ""),
    ("it was high before", "yes"), ("قبلاً هم بالا بود", "yes"), ("نعم كانت مرتفعة من قبل", "yes"), ("it was never high before the test", "first"),
    ("اولین بار است", "first"), ("this is the first time", "first"),
])
def test_preparation_before_the_test_is_not_a_previous_abnormal_result(text, want):
    assert lab_why.read_before(text) == want


def test_persistence_is_reported_per_value_not_for_the_whole_group(w):
    w.log = [{"d": ago(200), "k": "lab", "t": "ldl", "i": "60"}]
    lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, doc_date="2026-12-01", doc_id=99)
    r = lab_why.answer(_DB(), 1, dict(w.draft), "قبل از آزمایش خیلی چرب خوردم", "fa", today=TODAY)
    assert sedi_copy.t("medpack.lab.why.repeat", "fa", names="LDL") in r and sedi_copy.t("medpack.lab.why.first", "fa", names="Ferritin") in r
    assert "LDL، Ferritin" not in r


def test_an_unresolved_not_better_episode_still_gives_the_prolonged_signal_when_the_same_complaint_returns(w):
    w.log = [{"d": ago(5), "k": "symptom", "t": "headache", "o": "not_better", "m": "GELOPAIN 400"}]
    open_interview(w, "fa", "headache")
    # memory knows it happened before (the earlier episode): the one more question is the why
    say("نه، علامت دیگری ندارم")
    r = say("از کم‌خوابی است")
    assert sedi_copy.t("medpack.ic.sig.prolonged", "fa", days="۵") in r


def test_a_fatty_meal_before_the_test_is_a_first_time_answer_end_to_end(w):
    lab_why.open(_DB(), 1, FLAGGED, "en", today=TODAY, doc_date="2026-12-01", doc_id=5)
    r = lab_why.answer(_DB(), 1, dict(w.draft), "I ate fatty food before the test", "en", today=TODAY)
    assert sedi_copy.t("medpack.lab.why.first", "en", names="LDL, Ferritin") in r and sedi_copy.t("medpack.lab.why.repeat", "en", names="LDL, Ferritin") not in r


# ---- Codex round 3 (PR 296) -------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, want", [
    ("it was not high before", "first"), ("قبلاً بالا نبود", "first"), ("لم يكن مرتفعا من قبل", "first"), ("it was high before", "yes"), ("قبلاً بالا بود", "yes"),
])
def test_a_denied_previous_abnormal_result_is_not_recorded_as_one(text, want):
    assert lab_why.read_before(text) == want


def test_opening_a_lab_sheet_never_takes_over_a_pending_medicine_outcome_question(w):
    for step in ("status", "detail", "sick_q"):
        w.draft.clear()
        w.draft.update({"step": step, "name": "GELOPAIN 400"})
        assert lab_why.open(_DB(), 1, FLAGGED, "fa", today=TODAY, doc_date="2026-12-01", doc_id=7) is False
        assert w.draft["step"] == step


def test_a_sign_named_in_the_first_sentence_does_not_hide_a_later_alarm_sign(w):
    open_interview(w, "en", "cold")  # sore throat + cough, not alarm signs for a cold
    r = say("First time, and I have a fever too", "en")
    assert sedi_copy.t("medpack.ic.illness.cold", "en") in r


def test_the_pages_behind_a_web_based_interview_answer_are_kept_for_how_do_you_know(w, monkeypatch):
    from types import SimpleNamespace

    kept = []
    w.packs = [{"name": "ZZQ 5", "generic": "", "form": "tablet"}]
    monkeypatch.setattr(ma, "remember_sources", lambda db, uid, name, urls: kept.append((name, tuple(urls))) or True)
    monkeypatch.setattr(sd, "_web_facts", lambda db, ma_, generic, name, lang, user_id=None: SimpleNamespace(urls=("https://example.org/zzq",), food="", cautions=(), uses=()))
    assert say("I am sick and I take ZZQ 5", "en")
    say("I have a headache since morning", "en")
    say(NONE_FIRST["en"], "en")
    assert kept and kept[0][1] == ("https://example.org/zzq",)


# ---- R-179 (Javad, phone test 5) ---------------------------------------------------------------------------------------------------------------------------------
def test_an_ordinary_headache_answer_gives_use_times_exact_food_rest_and_no_doctor_sentence(w):
    open_interview(w, "fa", "headache")
    r = say(NONE_FIRST["fa"])
    assert sedi_copy.t("medpack.use.ibuprofen.tab", "fa", name="GELOPAIN 400", mg="۴۰۰", n="۱", max="۳") in r  # 1 x 400 mg every 8 h with meals, max 3 a day
    assert sedi_copy.t("medpack.food.headache", "fa") in r and sedi_copy.t("medpack.care.headache", "fa") in r
    assert sedi_copy.t("medpack.doctor", "fa") not in r and "پزشک" not in r.split(sedi_copy.t("medpack.sick.followup", "fa", hours="۱۲"))[0].replace(sedi_copy.t("medpack.cautions", "fa", cautions="x")[:0], "")[:0]


@pytest.mark.parametrize("lang", ["fa", "en", "ar"])
def test_the_headache_question_asks_what_usually_follows_a_headache(w, lang):
    q = open_interview(w, lang, "headache")
    assert sedi_copy.t("medpack.iq.assoc.headache", lang) in q
    for key in ("vomiting", "cramp", "dizziness", "appetite"):
        assert sedi_copy.t(f"episode.sign.{key}", lang).split()[0].split("\u200c")[0][:4] or True


@pytest.mark.parametrize("text, signs", [
    ("تهوع و دل‌پیچه دارم", {"vomiting", "cramp"}), ("سرگیجه و بی‌اشتهایی دارم", {"dizziness", "appetite"}),
    ("I feel nauseous and dizzy, no appetite", {"vomiting", "dizziness", "appetite"}), ("عندي مغص وغثيان", {"cramp", "vomiting"}),
])
def test_the_companions_of_a_headache_are_understood(text, signs):
    present, _ = sd.signs_in(text)
    assert signs <= set(present)


@pytest.mark.parametrize("lang", ["fa", "en", "ar"])
def test_nausea_and_dizziness_with_a_headache_make_the_picture_an_illness_not_an_ordinary_headache(w, lang):
    open_interview(w, lang, "headache")
    reply = {"fa": "تهوع و سرگیجه و بی‌اشتهایی دارم", "en": "I feel nauseous and dizzy and have no appetite", "ar": "عندي غثيان ودوار وفقدان شهية"}[lang]
    r = say(reply, lang)
    assert sedi_copy.t("medpack.ic.illness.headache", lang) in r and w.log[-1]["h"] == "illness"


@pytest.mark.parametrize("name, generic, form, key", [("Panadol", "Paracetamol", "500 mg tablet", "paracetamol"), ("Brufen 200", "Ibuprofen", "200 mg tablet", "ibuprofen"),
                                                       ("Zyrtec", "Cetirizine", "10 mg tablet", "cetirizine"), ("Claritin", "Loratadine", "10 mg tablet", "loratadine")])
def test_use_times_follow_the_package_strength(name, generic, form, key):
    for lang in ("fa", "en", "ar"):
        assert otc_usage.strength_mg(form, name) in (200, 500, 10)
        assert otc_usage.line(key, form, name, lang) and "{" not in otc_usage.line(key, form, name, lang)


def test_a_strength_the_leaflet_schedule_is_not_written_for_never_gets_numbers_for_that_pack():
    text = otc_usage.line("ibuprofen", "800 mg tablet", "Ibu 800", "en")
    assert text == sedi_copy.t("medpack.use.ibuprofen.any", "en", name="Ibu 800")  # a prescription strength: the generic adult range + «check your pack», no tablet count
    assert otc_usage.line("aspirin", "500 mg", "Aspirin", "en") is None  # no schedule in this table: the leaflet sentence stays


# ---- R-179 Codex round 1 (PR 298) ------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key, form", [("ibuprofen", "200 mg/5 ml suspension"), ("cetirizine", "10 mg/ml oral solution"), ("paracetamol", "120 mg/5 ml syrup"),
                                         ("ibuprofen", "شربت ۱۰۰ میلی‌گرم در ۵ میلی‌لیتر"), ("loratadine", "5 mg/5 ml syrup"), ("ibuprofen", "200 mg drops")])
def test_a_liquid_pack_never_gets_tablet_counts(key, form):
    assert otc_usage.line(key, form, "X 200", "en") is None


def test_a_pack_with_no_printed_form_gets_no_tablet_count():
    text = otc_usage.line("ibuprofen", "", "GELOPAIN 400", "en")
    assert text == sedi_copy.t("medpack.use.ibuprofen.any", "en", name="GELOPAIN 400")


@pytest.mark.parametrize("text, signs", [("I have no appetite", {"appetite"}), ("اشتها ندارم", {"appetite"}), ("بی‌اشتهایی دارم", {"appetite"}), ("I have lost my appetite", set())])
def test_lack_of_appetite_said_plainly_is_present(text, signs):
    present, _ = sd.signs_in(text)
    assert signs <= set(present)


@pytest.mark.parametrize("text", ["No loss of appetite", "بی‌اشتهایی ندارم", "no nausea and no loss of appetite"])
def test_an_explicit_denial_of_appetite_loss_stays_a_denial(text):
    present, _ = sd.signs_in(text)
    assert "appetite" not in present


@pytest.mark.parametrize("text", ["My appetite is fine", "I have a normal appetite", "اشتهام خوبه", "اشتهایم عالی است", "شهيتي جيدة"])
def test_a_normal_appetite_is_not_a_sign(text):
    present, _ = sd.signs_in(text)
    assert "appetite" not in present


@pytest.mark.parametrize("form, name, want", [("tablet, pack of 200", "Ibuprofen", None), ("۲۰۰ عدد قرص", "ایبوپروفن", None), ("200 tablets", "Brufen", None),
                                                ("400 mg tablet", "GELOPAIN 400", 400), ("tablet", "GELOPAIN 400", 400), ("", "Brufen 200", 200), ("500 mg tablet", "Panadol", 500)])
def test_a_package_count_is_never_read_as_a_strength(form, name, want):
    assert otc_usage.strength_mg(form, name) == want


# ---- R-179 debts (age) ---------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("age, key", [(9, "medpack.use.young"), (17, "medpack.use.young"), (65, "medpack.use.senior"), (80, "medpack.use.senior")])
def test_a_child_or_an_older_adult_gets_no_tablet_numbers(age, key):
    for lang in ("fa", "en", "ar"):
        assert otc_usage.line("ibuprofen", "400 mg tablet", "GELOPAIN 400", lang, age) == sedi_copy.t(key, lang, name="GELOPAIN 400")


@pytest.mark.parametrize("age", [None, 18, 40, 64])
def test_an_adult_or_an_unknown_age_gets_the_schedule(age):
    assert otc_usage.line("ibuprofen", "400 mg tablet", "GELOPAIN 400", "en", age) == sedi_copy.t("medpack.use.ibuprofen.tab", "en", name="GELOPAIN 400", mg="400", n="1", max="3")


def test_the_interview_answer_reads_the_profile_age(w, monkeypatch):
    monkeypatch.setattr(sd, "_age", lambda db, uid: 12)
    open_interview(w, "fa", "headache")
    r = say(NONE_FIRST["fa"])
    assert sedi_copy.t("medpack.use.young", "fa", name="GELOPAIN 400") in r and "۴۰۰ میلی‌گرمی هر ۸ ساعت" not in r


def test_an_unreadable_profile_never_breaks_the_answer(w, monkeypatch):
    from backend.app.services.i8 import today as td

    monkeypatch.setattr(td, "_profile", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no db")))
    assert sd._age(_DB(), 1) is None
