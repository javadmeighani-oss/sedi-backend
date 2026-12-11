"""R-172 B2: the answer to the user's OWN question about a medicine pack (usage / harms / similar) - rules decide, catalog speaks, doctor stressed,
nothing invented, web facts only for a medicine the reviewed registry does not know. DB-less (I6 packs / draft are fakes)."""
import pytest

from backend.app import sedi_copy
from backend.app.services.medication_care import drug_brief as db_
from backend.app.services.medication_care import medicine_answer as ma
from backend.app.services.medication_care import medicine_question as mq
from backend.app.services.medication_care import pack_purpose as pk

LANGS = ["fa", "en", "ar"]


class _DB:
    def commit(self):
        pass

    def rollback(self):
        pass


class _World:
    def __init__(self):
        self.packs = [{"name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet"}]
        self.draft = {}
        self.use = []
        self.facts = None
        self.stored = []
        self.remembered = []
        self.searches = 0


@pytest.fixture()
def w(monkeypatch):
    world = _World()
    monkeypatch.setattr(pk, "packs", lambda db, uid: list(world.packs))
    monkeypatch.setattr(pk, "_read_draft", lambda db, uid: dict(world.draft))
    monkeypatch.setattr(pk, "_write_draft", lambda db, uid, d: world.draft.clear() or world.draft.update(d))
    monkeypatch.setattr(pk, "_clear_draft", lambda db, uid: world.draft.clear())
    monkeypatch.setattr(pk, "_record_use", lambda db, uid, line: world.use.append(line) or True)
    monkeypatch.setattr(ma, "source_reply", lambda db, uid, text, lang: None)
    monkeypatch.setattr(ma, "remember_sources", lambda db, uid, name, urls: world.remembered.append((name, tuple(urls))) or True)
    monkeypatch.setattr(ma, "_store_web_facts", lambda db, generic, name, lang, facts, user_id=None, reason="": world.stored.append((generic, name, user_id, reason)))
    monkeypatch.setattr(mq, "_age", lambda db, uid: 35)
    monkeypatch.setattr(pk, "_today", lambda db, uid: __import__("datetime").date(2026, 12, 11))

    def _lookup(name, lang, client=None):
        world.searches += 1
        return world.facts

    monkeypatch.setattr(db_, "lookup_facts", _lookup)
    return world


def say(text, lang="fa"):
    return pk.handle(_DB(), 1, text, lang)


def _facts(**kw):
    base = dict(generic_name="x", drug_class="", uses=("pain relief",), cautions=("a stomach ulcer", "kidney disease"), food="with_food",
                hosts=("nhs.uk", "medlineplus.gov"), urls=("https://www.nhs.uk/x", "https://medlineplus.gov/x"), two_source=True, on_date="2026-12-11")
    base.update(kw)
    return db_.Facts(**base)


Q_HOW = {"fa": "نحوه مصرف GELOPAIN 400 چطور است", "en": "how do I take GELOPAIN 400", "ar": "كيف اتناول GELOPAIN 400"}
Q_HARM = {"fa": "مضرات GELOPAIN 400 چیست", "en": "what are the side effects of GELOPAIN 400", "ar": "ما هي اضرار GELOPAIN 400"}
Q_SIM = {"fa": "داروی مشابه GELOPAIN 400 چیست", "en": "any similar medicine to GELOPAIN 400", "ar": "هل يوجد دواء مماثل GELOPAIN 400"}


@pytest.mark.parametrize("lang", LANGS)
def test_usage_question_gives_the_use_times_of_the_pack_and_stresses_the_doctor(w, lang):
    r = say(Q_HOW[lang], lang)
    assert r.startswith(sedi_copy.t("medpack.use.ibuprofen.tab", lang, name="GELOPAIN 400", mg=mq.otc_usage._num(400, lang), n=mq.otc_usage._num(1, lang),
                                    max=mq.otc_usage._num(3, lang)))
    assert sedi_copy.t("medq.doctor", lang) in r
    assert sedi_copy.t("medq.harm.leaflet", lang, name="GELOPAIN 400") not in r  # usage alone does not append the harms
    assert w.searches == 0  # a registry medicine never triggers a web search


@pytest.mark.parametrize("lang", LANGS)
def test_harm_question_gives_the_registry_cautions_then_the_leaflet_pointer(w, lang):
    r = say(Q_HARM[lang], lang)
    entry = mq.otc_knowledge.find("Ibuprofen", "GELOPAIN 400")
    assert sedi_copy.t("medpack.cautions", lang, cautions=entry.text("care", lang)) in r
    assert sedi_copy.t("medq.harm.leaflet", lang, name="GELOPAIN 400") in r and sedi_copy.t("medq.doctor", lang) in r
    assert "mg" not in r.split(sedi_copy.t("medq.doctor", lang))[0] and w.searches == 0


@pytest.mark.parametrize("lang", LANGS)
def test_a_bare_ask_more_gives_usage_and_precautions_together(w, lang):
    r = say({"fa": "بیشتر درباره نحوه مصرف و مضرات GELOPAIN 400 بگو", "en": "tell me how to take and the side effects of GELOPAIN 400",
             "ar": "كيف اتناول واضرار GELOPAIN 400"}[lang], lang)
    assert sedi_copy.t("medq.harm.leaflet", lang, name="GELOPAIN 400") in r and sedi_copy.t("medpack.use.ibuprofen.tab", lang, name="GELOPAIN 400",
                                                                                             mg=mq.otc_usage._num(400, lang), n=mq.otc_usage._num(1, lang), max=mq.otc_usage._num(3, lang)) in r


@pytest.mark.parametrize("lang", LANGS)
def test_similar_names_the_ingredient_and_other_registry_options_never_a_switch(w, lang):
    r = say(Q_SIM[lang], lang)
    entry = mq.otc_knowledge.find("Ibuprofen", "GELOPAIN 400")
    assert mq.display(entry, lang) in r and sedi_copy.t("medq.doctor", lang) in r
    others = [e for e in mq.otc_knowledge.all_entries() if e.kind == "med" and e.key != "ibuprofen" and set(e.suits) & set(entry.suits)]
    assert others and any(mq.display(e, lang) in r for e in others)
    assert w.searches == 0


def test_a_medicine_outside_the_registry_uses_web_facts_keeps_them_and_remembers_the_pages(w):
    w.packs = [{"name": "ZEDOX", "generic": "Zedoxine", "form": "tablet"}]
    w.facts = _facts()
    r = say("مضرات ZEDOX چیست")
    assert "a stomach ulcer" in r and sedi_copy.t("medq.harm.leaflet", "fa", name="ZEDOX") in r
    assert w.stored == [("Zedoxine", "ZEDOX", 1, "medicine_harms_question")] and w.remembered and w.remembered[0][0] == "ZEDOX"


def test_a_medicine_nobody_knows_gets_an_honest_none_not_a_guess(w):
    w.packs = [{"name": "ZEDOX", "generic": "Zedoxine", "form": "tablet"}]
    w.facts = None
    r = say("نحوه مصرف ZEDOX چطور است")
    assert sedi_copy.t("medq.none", "fa", name="ZEDOX") in r and sedi_copy.t("medq.doctor", "fa") in r


def test_similar_for_an_unknown_medicine_is_honest(w):
    w.packs = [{"name": "ZEDOX", "generic": "Zedoxine", "form": "tablet"}]
    r = say("داروی مشابه ZEDOX چیست")
    assert sedi_copy.t("medq.similar.none", "fa", name="ZEDOX") in r


def test_a_liquid_pack_never_gets_tablet_counts(w):
    w.packs = [{"name": "BRUFEN SYRUP", "generic": "Ibuprofen", "form": "100 mg/5 ml syrup"}]
    r = say("نحوه مصرف BRUFEN SYRUP چطور است")
    assert sedi_copy.t("medpack.use.ibuprofen.tab", "fa", name="BRUFEN SYRUP", mg="۴۰۰", n="۱", max="۳") not in r


def test_a_child_gets_no_numbers(w, monkeypatch):
    monkeypatch.setattr(mq, "_age", lambda db, uid: 9)
    r = say(Q_HOW["en"], "en")
    assert sedi_copy.t("medpack.use.young", "en", name="GELOPAIN 400") in r


def test_a_topical_pack_never_gets_oral_food_guidance_or_registry_text(w):
    w.packs = [{"name": "VOLTAREN", "generic": "Diclofenac", "form": "1% gel"}]
    w.facts = None
    r = say("نحوه مصرف VOLTAREN چطور است")
    assert sedi_copy.t("medpack.label.food", "fa", name="VOLTAREN") not in r


def test_the_question_inside_the_purpose_step_is_answered_too(w):
    w.draft = {"step": "purpose", "name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet"}
    r = say(Q_HARM["fa"])
    assert sedi_copy.t("medq.harm.leaflet", "fa", name="GELOPAIN 400") in r and not w.draft


def test_a_question_about_another_medicine_is_left_to_the_normal_chat(w):
    assert say("نحوه مصرف آموکسی‌سیلین چطور است") is None


def test_failure_is_fail_open(w, monkeypatch):
    monkeypatch.setattr(mq, "_how", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert say(Q_HOW["fa"]) is None


# ---- DEBT-R172-5: a limited schedule is never a daily medicine --------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", ["فقط دوشنبه‌ها ساعت ۹ صبح", "فقط یک بار امروز ساعت ۹ شب", "only on Mondays at 9 am", "just once today at 9 pm", "فقط الاثنين الساعة ٩ صباحا"])
def test_a_limited_schedule_never_creates_a_daily_reminder(w, monkeypatch, answer):
    from backend.app.services import user_medication_service as svc

    created = []
    monkeypatch.setattr(svc, "create_user_medication", lambda db, uid, body: created.append(body) or {"id": 1})
    w.draft = {"step": "take", "name": "GELOPAIN 400"}
    assert say(answer) is None and not created and not w.draft
    assert w.use and "limited schedule" in w.use[0]


def test_a_daily_answer_still_creates_the_reminder(w, monkeypatch):
    from backend.app.services import user_medication_service as svc
    from backend.app.services.medication_care import chat_reminder as cr

    created = []
    monkeypatch.setattr(svc, "create_user_medication", lambda db, uid, body: created.append(body) or {"id": 1})
    monkeypatch.setattr(cr, "_accompany", lambda *a, **k: True)
    w.draft = {"step": "take", "name": "GELOPAIN 400"}
    say("هر روز ساعت ۹ صبح")
    assert created


# ---- Codex round 1, PR 301 ---------------------------------------------------------------------------------------------------------------------------
def test_similar_never_offers_a_treatment_of_the_opposite_complaint(w):
    """P1: loperamide (diarrhoea) and bisacodyl (constipation) share the bowel category but are not alternatives."""
    w.packs = [{"name": "IMODIUM", "generic": "Loperamide", "form": "2 mg capsule"}]
    entry = mq.otc_knowledge.find("Loperamide", "IMODIUM")
    others = [e.key for e in mq.otc_knowledge.all_entries() if e.kind == "med" and e.key != entry.key and mq._same_complaint(entry, e)]
    assert "bisacodyl" not in others
    r = say("داروی مشابه IMODIUM چیست")
    assert mq.display(mq.otc_knowledge.find("Bisacodyl", "x"), "fa") not in r


@pytest.mark.parametrize("answer", ["فقط یک بار در روز ساعت ۹ صبح", "only once a day at 9 am", "once daily at 9 am", "مرة واحدة في اليوم الساعة ٩ صباحا"])
def test_once_a_day_is_the_daily_schedule_not_a_one_off(w, monkeypatch, answer):
    from backend.app.services import user_medication_service as svc
    from backend.app.services.medication_care import chat_reminder as cr

    created = []
    monkeypatch.setattr(svc, "create_user_medication", lambda db, uid, body: created.append(body) or {"id": 1})
    monkeypatch.setattr(cr, "_accompany", lambda *a, **k: True)
    w.draft = {"step": "take", "name": "GELOPAIN 400"}
    say(answer)
    assert created


# ---- Codex round 2, PR 301 ---------------------------------------------------------------------------------------------------------------------------
def test_in_the_purpose_step_a_question_naming_another_medicine_is_not_answered_from_the_open_pack(w):
    w.draft = {"step": "purpose", "name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet"}
    assert say("how do I take paracetamol 500 mg tablets", "en") is None


def test_in_the_purpose_step_a_question_naming_another_known_pack_is_answered_for_that_pack(w):
    w.packs = [{"name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet"}, {"name": "PANADOL", "generic": "Paracetamol", "form": "500 mg tablet"}]
    w.draft = {"step": "purpose", "name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet"}
    r = say("how do I take PANADOL", "en")
    assert "PANADOL" in r and "GELOPAIN" not in r


def test_in_the_purpose_step_an_unnamed_question_is_about_the_open_pack(w):
    w.draft = {"step": "purpose", "name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet"}
    assert "GELOPAIN 400" in say("what are the side effects", "en")


# ---- Codex round 3, PR 301 ---------------------------------------------------------------------------------------------------------------------------
def test_a_group_entry_never_claims_a_shared_ingredient(w):
    w.packs = [{"name": "MAALOX", "generic": "", "form": "chewable tablet"}]
    assert mq.otc_knowledge.find("", "MAALOX") is not None
    r = say("داروی مشابه MAALOX چیست")
    assert sedi_copy.t("medq.similar.none", "fa", name="MAALOX") in r


# ---- DEBT-R172-6: a short question that names no medicine is about the pack just shown --------------------------------------------------------------
def _pack(date_text):
    return [{"name": "GELOPAIN 400", "generic": "Ibuprofen", "form": "400 mg tablet", "date": date_text}]


@pytest.mark.parametrize("lang, text", [("fa", "نحوه مصرفش چطوره؟"), ("fa", "مضراتش چیه"), ("en", "how do I take it?"), ("en", "what are its side effects"), ("ar", "كيف اتناولها")])
def test_a_short_unnamed_question_after_a_recent_pack_is_about_that_pack(w, lang, text):
    w.packs = _pack("2026-12-10")
    r = say(text, lang)
    assert r and sedi_copy.t("medq.doctor", lang) in r and "GELOPAIN 400" in r


def test_an_unnamed_similar_question_is_answered_for_the_recent_pack_too(w):
    w.packs = _pack("2026-12-11")
    assert mq.display(mq.otc_knowledge.find("Ibuprofen", "GELOPAIN 400"), "fa") in say("داروی مشابهش دارد؟")


@pytest.mark.parametrize("pack_date, text", [
    ("2026-12-01", "نحوه مصرفش چطوره؟"),  # an old pack
    ("", "نحوه مصرفش چطوره؟"),  # no date
    ("2026-12-10", "how do I take paracetamol 500 mg"),  # names another medicine
    ("2026-12-10", "how do I take it correctly when I also travel a lot and sleep very late at night"),  # a long sentence = another subject
    ("2026-12-10", "سلام"),
    ("2026-12-10", "how do I take warfarin?"),  # Codex P1: a medicine the registry does not know is still a NAMED medicine, not «it»
    ("2026-12-10", "نحوه مصرف وارفارین چطوره؟"),
    ("2026-12-12", "نحوه مصرفش چطوره؟"),  # a date in the future is not «recent»
])
def test_unnamed_questions_that_are_not_about_the_recent_pack_go_to_the_normal_chat(w, pack_date, text):
    w.packs = _pack(pack_date)
    assert say(text, "en" if text.isascii() else "fa") is None


def test_packs_reads_the_shown_date(monkeypatch):
    monkeypatch.setattr(pk, "_raw", lambda db, uid, domain, key: "GELOPAIN 400 (Ibuprofen), 400 mg tablet [2026-12-10]؛ PANADOL (Paracetamol), 500 mg tablet")
    got = pk.packs(_DB(), 1)
    assert got[0]["date"] == "2026-12-10" and got[1]["date"] == ""


# ---- DEBT-R172-7: a pharmacy request is never taken by the pack handler; the care-navigation directory owns it -----------------------------------------
@pytest.mark.parametrize("text", ["نزدیک‌ترین داروخانه کجاست؟", "GELOPAIN 400 را کجا بخرم؟", "where can I buy GELOPAIN 400", "closest pharmacy to me"])
def test_a_pharmacy_request_is_left_to_the_directory_not_answered_by_the_pack_handler(w, text):
    w.packs = _pack("2026-12-11")
    assert say(text, "en" if text.isascii() else "fa") is None


def test_the_directory_reads_a_pharmacy_request_as_a_pharmacy_find():
    from backend.app.services.i5 import care_navigation_directory as cn

    assert cn.parse_care_nav_request("نزدیک‌ترین داروخانه کجاست؟", language="fa").entity is cn.CareNavEntity.PHARMACY
    assert cn.parse_care_nav_request("closest pharmacy to me", language="en").entity is cn.CareNavEntity.PHARMACY
