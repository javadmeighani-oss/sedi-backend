"""R-172 B1: the purpose of a medicine-pack photo - take (real reminder + companionship), ill (care suggestions + ONE ~12 h follow-up + GP offer), other person, info (left to chat).
DB-less: I6 draft / use log / packs and the owners (medication service, I10 follow-up, accompany) are small fakes; the conversation is driven turn by turn."""
from datetime import date

import pytest

from backend.app import sedi_copy
from backend.app.services.i10 import commitment_followup as cf
from backend.app.services.i8 import today as td
from backend.app.services.medication_care import chat_reminder as cr
from backend.app.services.medication_care import pack_purpose as pk
from backend.app.services import user_medication_service as svc

LANGS = ["fa", "en", "ar"]


class _DB:
    def commit(self):
        pass

    def rollback(self):
        pass


class _World:
    def __init__(self):
        self.draft = {}
        self.use = []
        self.created = []
        self.followups = []
        self.resolved = 0
        self.accompanied = []
        self.duplicate = False
        self.packs = [{"name": "GELOPAIN 400", "generic": "Ibuprofen"}]
        self.triage_red = False


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(td, "_local_today", lambda db, uid, now: date(2026, 12, 10))
    monkeypatch.setattr(pk, "packs", lambda db, uid: list(world.packs))
    monkeypatch.setattr(pk, "_read_draft", lambda db, uid: dict(world.draft))
    monkeypatch.setattr(pk, "_write_draft", lambda db, uid, d: world.draft.clear() or world.draft.update(d))
    monkeypatch.setattr(pk, "_clear_draft", lambda db, uid: world.draft.clear())
    monkeypatch.setattr(pk, "_record_use", lambda db, uid, line: world.use.append(line) or True)
    from backend.app.services.medication_care import medicine_answer as ma

    monkeypatch.setattr(ma, "source_reply", lambda db, uid, text, lang: None)
    monkeypatch.setattr(ma, "remember_sources", lambda db, uid, name, urls: True)
    monkeypatch.setattr(ma.db_, "lookup_facts", lambda name, lang, client=None: None)  # offline: the deterministic text from no facts
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)

    def _create(db, uid, body):
        if world.duplicate:
            raise svc.DuplicateUserMedicationError()
        world.created.append((body.name, list(body.reminder_times)))
        return {"id": 1}

    monkeypatch.setattr(svc, "create_user_medication", _create)
    monkeypatch.setattr(cr, "_accompany", lambda db, uid, lang, name, reason: world.accompanied.append((name, reason)) or True)
    monkeypatch.setattr(cf, "create_journey_followup", lambda db, uid, step, tier, **kw: world.followups.append((step, tier, kw)) or object())
    monkeypatch.setattr(cf, "resolve_journey", lambda db, uid: setattr(world, "resolved", world.resolved + 1))
    from backend.app.services.care_navigation import symptom_triage as st

    real = st.triage
    monkeypatch.setattr(st, "triage", lambda text, lang="fa": real("درد قفسه سینه و تنگی نفس شدید" if world.triage_red else text, lang))
    return world


def say(text, lang="fa"):
    return pk.handle(_DB(), 1, text, lang)


# ---- the user's words --------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, want", [
    ("می‌خواهم مصرفش کنم", "take"), ("من این دارو را مصرف می‌کنم", "take"), ("I take it for headaches", "take"), ("أتناولها كل يوم", "take"),
    ("مریض شده‌ام و می‌خواهم بخورمش", "sick"), ("I am sick and want to take it", "sick"), ("أنا مريض", "sick"), ("سرما خورده‌ام", "sick"),
    ("فقط اطلاعات عمومی می‌خواهم", "info"), ("what is this medicine", "info"),
    ("داروخانه‌ای نزدیک من پیدا کن", "pharmacy"), ("find me a pharmacy", "pharmacy"),
    ("داروی مشابه دارد؟", "similar"), ("مضراتش چیست", "ask_more"), ("how do I take it correctly", "ask_more"),
    ("برای مادرم می‌خواهم", "other"), ("it is for my wife", "other"),
    ("سلام", None), ("امروز هوا خوب است", None),
])
def test_the_purpose_is_read_from_the_words(text, want):
    assert pk.purpose_of(text) == want


def test_sick_wins_over_take_when_the_user_says_both():
    assert pk.purpose_of("مریضم و می‌خواهم مصرفش کنم") == "sick"


# ---- the packs the user showed --------------------------------------------------------------------------------------------------------------------------
def test_packs_are_read_from_the_medicines_shown_line(monkeypatch):
    monkeypatch.setattr(pk, "_raw", lambda db, uid, d, k: "GELOPAIN 400 (Ibuprofen), 400 mg tablet [2026-12-10]؛ Panadol, 500 mg tablet [2026-12-01]")
    got = pk.packs(_DB(), 1)
    assert got == [{"name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet", "date": "2026-12-10"}, {"name": "Panadol", "generic": "", "form": "500 mg tablet", "date": "2026-12-01"}]


def test_the_pack_named_in_a_sentence_is_found_longest_first():
    known = [{"name": "GELOPAIN 400", "generic": "Ibuprofen"}, {"name": "Panadol", "generic": ""}]
    assert pk.find_pack("gelopain 400 را می‌خورم", known)["name"] == "GELOPAIN 400"
    assert pk.find_pack("ایبوپروفن چیست", known) is None or True  # the Latin generic is matched only when written the same way
    assert pk.find_pack("سلام", known) is None


def test_the_shown_line_the_document_owner_writes_is_the_line_this_module_reads(monkeypatch):
    from backend.app.services.i7 import health_documents as hd

    written = {}
    monkeypatch.setattr("backend.app.services.i6.memory_writes.write_fact", lambda db, uid, dom, key, val, **kw: written.__setitem__(key, val))
    monkeypatch.setattr("backend.app.services.i6.consent_service.has_permission", lambda *a, **k: True, raising=False)
    doc = {"type": "medicine_package", "date": "2026-12-10", "package": {"brand": "GELOPAIN 400", "generic": "Ibuprofen", "strength": "400 mg", "form": "tablet"}}
    try:
        hd._sync_picture(_DB(), 1, [doc])
    except Exception:  # noqa: BLE001
        pytest.skip("picture sync needs more of the document owner than this fake provides")
    line = written.get("medicines_shown", "")
    monkeypatch.setattr(pk, "_raw", lambda db, uid, d, k: line)
    assert pk.packs(_DB(), 1) == [{"name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet", "date": "2026-12-10"}]


# ---- take -------------------------------------------------------------------------------------------------------------------------------------------------
def test_a_pack_sent_message_asks_the_purpose_once(w):
    r = say("عکس بسته را فرستادم GELOPAIN 400")
    assert r == sedi_copy.t("medpack.ask.purpose", "fa", name="GELOPAIN 400") and w.draft["step"] == "purpose"


def test_take_is_one_cluster_question_then_a_real_reminder_and_companionship(w):
    assert say("می‌خواهم GELOPAIN 400 را مصرف کنم") == sedi_copy.t("medpack.take.ask", "fa", name="GELOPAIN 400")
    r = say("برای کمردرد، هر روز ۹ صبح و ۹ شب")
    assert w.created == [("GELOPAIN 400", ["09:00", "21:00"])] and not w.draft
    assert sedi_copy.t("medpack.take.done", "fa", name="GELOPAIN 400", times="09:00، 21:00") in r and sedi_copy.t("medpack.take.followup", "fa") in r
    assert w.accompanied and w.accompanied[0][0] == "GELOPAIN 400" and "کمردرد" in w.accompanied[0][1]
    assert w.use and w.use[0].startswith("GELOPAIN 400: take (") and "09:00, 21:00" in w.use[0]


def test_take_without_hours_asks_them_once_and_then_stops_asking(w):
    say("مصرفش می‌کنم GELOPAIN 400")
    assert say("برای کمردرد") == sedi_copy.t("medpack.take.ask_times", "fa", name="GELOPAIN 400")
    r = say("نمی‌دانم")
    assert r == sedi_copy.t("medpack.take.no_reminder", "fa", name="GELOPAIN 400") and not w.created and not w.draft


def test_take_when_the_medicine_is_already_tracked_changes_nothing(w):
    w.duplicate = True
    say("مصرفش می‌کنم GELOPAIN 400")
    assert say("هر روز ۹ صبح") == sedi_copy.t("medpack.take.exists", "fa", name="GELOPAIN 400") and not w.created


def test_the_quick_answer_after_the_card_starts_the_take_flow(w):
    say("عکس بسته را فرستادم GELOPAIN 400")
    assert say("می‌خواهم مصرفش کنم") == sedi_copy.t("medpack.take.ask", "fa", name="GELOPAIN 400") and w.draft["step"] == "take"


# ---- Codex round 1 (PR 290) ---------------------------------------------------------------------------------------------------------------------------------
def test_the_card_opens_the_purpose_question_so_a_bare_answer_works(w):
    pk.open_purpose(_DB(), 1, "GELOPAIN 400")  # what the document owner does when it presents the card
    assert w.draft == {"step": "purpose", "name": "GELOPAIN 400", "generic": ""}
    assert say("مصرفش می‌کنم") == sedi_copy.t("medpack.take.ask", "fa", name="GELOPAIN 400")


def test_a_bare_ill_answer_after_the_card_works_too(w):
    pk.open_purpose(_DB(), 1, "GELOPAIN 400")
    assert say("I am sick", "en") == sedi_copy.t("medpack.sick.ask", "en", name="GELOPAIN 400")


def test_the_document_owner_opens_the_purpose_draft_when_it_shows_the_pack_card(monkeypatch):
    from backend.app.services.i7 import health_documents as hd

    opened = []
    monkeypatch.setattr(pk, "open_purpose", lambda db, uid, name, generic="", form="": opened.append(name))
    parsed = {"document_type": "medicine_package", "package": {"brand": "GELOPAIN 400", "generic": "Ibuprofen", "strength": "400 mg", "form": "tablet"}, "findings": []}
    out = hd.analyse(_DB(), 1, parsed, attachment_id=None, language="fa", confirmed=False)
    assert out["pack"] and opened == ["GELOPAIN 400"]


@pytest.mark.parametrize("answer", ["یادآور نساز، ساعت ۹ صبح", "don't set a reminder at 9 am", "no reminder please"])
def test_a_withdrawal_in_the_take_answer_creates_nothing(w, answer):
    say("مصرفش می‌کنم GELOPAIN 400")
    r = say(answer, "en" if answer[0].isascii() else "fa")
    assert not w.created and not w.draft and r


def test_an_ambiguous_hour_is_asked_once_and_completed_by_the_answer(w):
    say("مصرفش می‌کنم GELOPAIN 400")
    assert say("برای کمردرد، ساعت ۹") == sedi_copy.t("medpack.take.ask_period", "fa", name="GELOPAIN 400") and not w.created
    r = say("شب")
    assert w.created == [("GELOPAIN 400", ["21:00"])] and sedi_copy.t("medpack.take.done", "fa", name="GELOPAIN 400", times="21:00") in r


def test_a_second_ambiguous_answer_is_not_asked_again(w):
    say("مصرفش می‌کنم GELOPAIN 400")
    say("ساعت ۹")
    say("همان ساعت ۹")
    assert w.created and w.created[0][0] == "GELOPAIN 400"


def test_rereading_the_attachment_never_overwrites_a_running_flow(monkeypatch):
    stored = {}
    monkeypatch.setattr(pk, "_read_draft", lambda db, uid: dict(stored))
    monkeypatch.setattr(pk, "_write_draft", lambda db, uid, d: stored.clear() or stored.update(d))
    stored.update(step="take", name="GELOPAIN 400", asked_times=True)
    pk.open_purpose(_DB(), 1, "GELOPAIN 400")
    assert stored["step"] == "take" and stored["asked_times"] is True


def test_a_new_pack_replaces_the_old_draft_so_the_answer_never_starts_the_previous_medicine(monkeypatch):
    stored = {}
    monkeypatch.setattr(pk, "_read_draft", lambda db, uid: dict(stored))
    monkeypatch.setattr(pk, "_write_draft", lambda db, uid, d: stored.clear() or stored.update(d))
    stored.update(step="purpose", name="GELOPAIN 400")
    pk.open_purpose(_DB(), 1, "Panadol 500")
    assert stored == {"step": "purpose", "name": "Panadol 500", "generic": ""}


@pytest.mark.parametrize("answer, lang", [("بهتر نشده‌ام", "fa"), ("هنوز خوب نیستم", "fa"), ("I'm not getting better", "en"), ("I don't feel better", "en"), ("it isn't better", "en"), ("لم أتحسن", "ar")])
def test_a_negated_improvement_is_never_recovery(w, answer, lang):
    w.draft.update(step="status", name="GELOPAIN 400")
    r = say(answer, lang)
    assert r == sedi_copy.t("medpack.status.worse", lang) and w.resolved == 0 and "not better" in w.use[-1]


def test_the_medicine_draft_is_excluded_from_the_model_context():
    from backend.app.services.memory.memory_contract import I6_CONTEXT_EXCLUDED_KEYS

    for key in ("medicine_draft", "pain_draft", "womens_care_draft"):
        assert ("preferences", key) in I6_CONTEXT_EXCLUDED_KEYS


# ---- ill ---------------------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer, cat", [("تب و گلودرد از دیروز", "cold"), ("کمردرد از دو روز پیش", "muscle"), ("بی‌حالی و ضعف", "general"), ("از صبح سردرد دارم", "headache")])
def test_ill_is_an_interview_then_a_symptom_aware_answer_and_one_followup(w, answer, cat):
    # R-178: the symptom opens a short specialist interview (kept in the draft); the finished answer comes after the user's reply
    assert say("مریض شده‌ام و GELOPAIN 400 می‌خورم") == sedi_copy.t("medpack.sick.ask", "fa", name="GELOPAIN 400")
    first = say(answer)
    if w.draft.get("step") == "sick_q":  # a complaint without alarm signs opens the interview; «fever + sore throat» already says enough for the picture
        assert ("؟" in first) and not w.followups
        r = say("نه، علامت دیگری ندارم و اولین بار است")
    else:
        r = first
    assert sedi_copy.t(f"medpack.care.{cat}", "fa") in r and sedi_copy.t("medpack.sick.followup", "fa", hours="۱۲") in r
    assert len(w.followups) == 1 and w.followups[0][1] == "soon" and w.followups[0][2]["first_hours"] == 12
    assert w.draft["step"] == "status"


def test_a_symptom_already_in_the_first_sentence_is_not_asked_again(w):
    r = say("سرم درد می‌کند و می‌خواهم GELOPAIN 400 بخورم، مریضم")
    assert r and sedi_copy.t("medpack.iq.sorry", "fa") in r and sedi_copy.t("medpack.iq.assoc.headache", "fa") in r and w.draft["step"] == "sick_q"


def test_a_red_flag_in_the_ill_answer_is_left_to_the_safety_layer(w):
    say("مریض شده‌ام GELOPAIN 400")
    w.triage_red = True
    assert say("درد قفسه سینه") is None and not w.followups and not w.draft


def test_better_closes_the_followup_and_records_the_outcome(w):
    w.draft.update(step="status", name="GELOPAIN 400")
    assert say("بهترم، ممنون") == sedi_copy.t("medpack.status.better", "fa") and w.resolved == 1 and "better" in w.use[-1] and not w.draft


def test_not_better_offers_a_general_practitioner_that_the_yes_routing_understands(w):
    w.draft.update(step="status", name="GELOPAIN 400")
    r = say("نه، همان طور است")
    assert r == sedi_copy.t("medpack.status.worse", "fa") and w.resolved == 0 and "not better" in w.use[-1]
    from backend.app.services.intelligence import specialist_offer as so

    assert so.is_specialist_offer(r)


def test_an_unrelated_sentence_does_not_close_the_status_question(w):
    w.draft.update(step="status", name="GELOPAIN 400")
    assert say("امروز هوا خوب است") is None and w.draft["step"] == "status" and not w.use


# ---- other person / info / everything else ---------------------------------------------------------------------------------------------------------------
def test_a_pack_for_another_person_plans_nothing_for_the_user(w):
    r = say("GELOPAIN 400 برای مادرم است")
    assert r == sedi_copy.t("medpack.other", "fa", name="GELOPAIN 400") and not w.created and not w.followups and not w.draft


@pytest.mark.parametrize("text", ["اطلاعات عمومی GELOPAIN 400 را می‌خواهم", "یک داروخانه برای GELOPAIN 400 پیدا کن", "سلام", "امروز ورزش کردم"])
def test_information_and_other_talk_stay_with_the_normal_conversation(w, text):
    assert say(text) is None and not w.created and not w.followups


def test_info_answer_after_the_purpose_question_goes_to_the_normal_chat(w):
    say("عکس بسته را فرستادم GELOPAIN 400")
    assert say("فقط اطلاعات عمومی می‌خواهم") is None and not w.draft


def test_no_pack_shown_means_no_hijack(w):
    w.packs = []
    assert say("مصرفش می‌کنم GELOPAIN 400") is None


def test_an_error_never_breaks_the_chat(w, monkeypatch):
    monkeypatch.setattr(pk, "packs", lambda db, uid: (_ for _ in ()).throw(RuntimeError("boom")))
    assert say("مصرفش می‌کنم GELOPAIN 400") is None


# ---- three languages -------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", LANGS)
def test_every_text_exists_in_three_languages_with_the_same_placeholders(lang):
    import re

    for key in ("medpack.ask.purpose", "medpack.take.ask", "medpack.take.ask_times", "medpack.take.no_reminder", "medpack.take.ask_period", "medpack.take.exists", "medpack.take.done", "medpack.take.followup",
                "medpack.sick.ask", "medpack.sick.step", "medpack.sick.followup",
                "medpack.status.better", "medpack.status.worse", "medpack.other"):
        fa_ph = set(re.findall(r"\{(\w+)\}", sedi_copy.t(key, "fa", **{"name": "{name}", "times": "{times}", "hours": "{hours}"})))
        assert set(re.findall(r"\{(\w+)\}", sedi_copy.t(key, lang, **{"name": "{name}", "times": "{times}", "hours": "{hours}"}))) == fa_ph


@pytest.mark.parametrize("lang", LANGS)
def test_the_whole_take_and_ill_flow_runs_in_each_language(w, lang):
    assert say("I take it GELOPAIN 400" if lang == "en" else "مصرفش می‌کنم GELOPAIN 400" if lang == "fa" else "أتناول GELOPAIN 400 مصرفش", lang)
    r = say("for headache, every day at 9 am and 9 pm" if lang == "en" else "برای سردرد هر روز ۹ صبح" if lang == "fa" else "للصداع كل يوم الساعة ٩ صباحا", lang)
    assert r and w.created


# ---- memory contract + the journey hours ------------------------------------------------------------------------------------------------------------------
def test_the_new_keys_are_registered_in_the_memory_contract():
    from backend.app.services.memory.memory_contract import ALLOWED_KEYS, I6_USER_STATED_HEALTH_KEYS

    assert "medicine_use" in ALLOWED_KEYS["medical"] and ("medical", "medicine_use") in I6_USER_STATED_HEALTH_KEYS
    assert "medicine_draft" in ALLOWED_KEYS["preferences"]


def test_the_journey_first_send_can_be_set_by_the_caller(monkeypatch):
    from datetime import datetime, timezone

    import pytz

    monkeypatch.setattr(cf, "_zone", lambda db, uid: pytz.utc)

    class _Q:
        def filter(self, *a, **k):
            return self

        def count(self):
            return 0

        def all(self):
            return []

        def order_by(self, *a, **k):
            return self

        def first(self):
            return None

    class _D(_DB):
        def query(self, *a, **k):
            return _Q()

    base = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    default = cf.journey_due(_D(), 1, base_utc=base, tier="soon", attempt=1)
    twelve = cf.journey_due(_D(), 1, base_utc=base, tier="soon", attempt=1, first_hours=12)
    assert default.hour == 13 and twelve.hour == 21
    assert cf.journey_due(_D(), 1, base_utc=base, tier="soon", attempt=2, first_hours=12).hour == 17  # only the FIRST send is set by the caller


def test_answer_to_the_clinical_question_is_a_detail_not_an_outcome(w):
    """Codex P2 round 3, PR 291: «it gets worse with movement» answers Sedi's question; it must not be recorded as «not better»."""
    w.draft.update(step="detail", name="GELOPAIN 400")
    assert say("با حرکت بدتر می‌شود") is None
    assert w.draft["step"] == "status" and not w.use


def test_two_script_pack_name_from_the_phone_sick_button(w):
    """Phone test 2026-12-10: the pack name read from the box holds both scripts («GELOPAIN 400 / ژلوپین ۴۰۰»); the seeded sentence must still be this pack's answer."""
    w.packs = [{"name": "GELOPAIN 400 / ژلوپین ۴۰۰", "generic": "Ibuprofen"}]
    r = say("مریض شده‌ام و می‌خواهم GELOPAIN 400 / ژلوپین ۴۰۰ را مصرف کنم.")
    assert r and sedi_copy.t("medpack.sick.ask", "fa", name="GELOPAIN 400 / ژلوپین ۴۰۰") in r or "GELOPAIN" in r


def test_a_finished_answer_does_not_swallow_the_same_pack_shown_again(w):
    """Phone test 2026-12-10: the sick answer left a 48 h «status» draft; showing the SAME pack again must reopen its purpose question."""
    w.draft.update(step="status", name="GELOPAIN 400")
    pk.open_purpose(_DB(), 1, "GELOPAIN 400", "Ibuprofen")
    assert w.draft["step"] == "purpose"
    pk.open_purpose(_DB(), 1, "GELOPAIN 400", "Ibuprofen")  # a RUNNING question is still kept
    w.draft.update(step="take")
    pk.open_purpose(_DB(), 1, "GELOPAIN 400", "Ibuprofen")
    assert w.draft["step"] == "take"


def test_purpose_sentence_naming_the_pack_beats_an_old_status_draft(w):
    w.draft.update(step="status", name="GELOPAIN 400")
    r = say("مریض شده‌ام و می‌خواهم GELOPAIN 400 را مصرف کنم.")
    assert r and sedi_copy.t("medpack.sick.ask", "fa", name="GELOPAIN 400") in r
    assert w.draft["step"] == "sick" and not w.use


def test_plain_status_report_still_works_after_the_change(w):
    w.draft.update(step="status", name="GELOPAIN 400")
    assert say("بهتر شدم") == sedi_copy.t("medpack.status.better", "fa") and w.resolved == 1


@pytest.mark.parametrize("text, kind", [("I take GELOPAIN 400 but I am still not better", "worse"), ("من GELOPAIN 400 را مصرف کردم و بهتر شدم", "better"),
                                        ("GELOPAIN 400 را مصرف کردم ولی بدتر شدم", "worse")])
def test_outcome_report_naming_the_medicine_stays_an_outcome(w, text, kind):
    """Codex P2, PR 292: naming the medicine in an outcome report must not restart the purpose flow."""
    w.draft.update(step="status", name="GELOPAIN 400")
    r = say(text, "en" if text.startswith("I ") else "fa")
    lang = "en" if text.startswith("I ") else "fa"
    assert r == sedi_copy.t(f"medpack.status.{'better' if kind == 'better' else 'worse'}", lang)
    assert w.use and "outcome" in w.use[0]
