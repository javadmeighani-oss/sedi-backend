"""R-174 (Javad, phone test of GELOPAIN 400): reading retry, a medicine search that works (less strict, more sources), a symptom-aware «I am ill and want to take it»
answer (facts pack + voice + deterministic fallback), sources kept and shown only on «how do you know?».
DB-less: the model client, the web search, I6 and the clock are small fakes; a contract test sits beside every fake."""
import json
from datetime import date, timedelta

import pytest

from backend.app import sedi_copy
from backend.app.services.i7 import attachments as att
from backend.app.services.medication_care import drug_brief as db_
from backend.app.services.medication_care import medicine_answer as ma

LANGS = ["fa", "en", "ar"]


class _Resp:
    def __init__(self, data):
        self.output_text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)


class _Client:
    """responses.create(...) returns the queued answers in order (an Exception instance is raised)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.responses = self

    def create(self, **kw):
        self.calls.append(kw)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return _Resp(a)


FACTS_JSON = {
    "recognized": True, "generic_name": "Ibuprofen", "drug_class": "یک مسکن ضدالتهاب", "uses": ["سردرد", "تب", "درد عضله"], "food": "with_food",
    "cautions": ["زخم معده", "بیماری کلیه", "آسم"],
    "sources": [{"title": "NHS", "url": "https://www.nhs.uk/medicines/ibuprofen/"}, {"title": "DrugBank", "url": "https://go.drugbank.com/drugs/DB01050"}],
}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    db_._facts_cache.clear()
    db_._cache.clear()
    monkeypatch.setattr(db_, "_take_quota", lambda: True)


# ---- BE-1: the first read is retried ---------------------------------------------------------------------------------------------------------------------
GOOD = json.dumps({"document_type": "medicine_package", "summary": "pack", "package": {"brand": "GELOPAIN 400", "generic": "Ibuprofen", "strength": "400 mg", "form": "tablet"}})


def test_a_failed_first_read_is_retried_and_the_second_succeeds():
    calls = []

    def analyzer(b, m, lang):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("model hiccup")
        return GOOD

    parsed = att._read_with_retry(analyzer, b"x", "image/jpeg", "fa")
    assert len(calls) == 2 and parsed["package"]["brand"] == "GELOPAIN 400"


def test_an_unreadable_first_answer_is_retried_too():
    answers = ["not json", GOOD]
    assert att._read_with_retry(lambda b, m, lang: answers.pop(0), b"x", "image/jpeg", "fa")["package"]


def test_two_failures_still_fail_as_before():
    with pytest.raises(Exception):
        att._read_with_retry(lambda b, m, lang: "nonsense", b"x", "image/jpeg", "fa")
    with pytest.raises(RuntimeError):
        att._read_with_retry(lambda b, m, lang: (_ for _ in ()).throw(RuntimeError("down")), b"x", "image/jpeg", "fa")


def test_the_document_reader_goes_through_the_retry():
    import inspect

    assert att.READ_ATTEMPTS >= 2 and "_read_with_retry(" in inspect.getsource(att)


# ---- BE-2: the introduction is not rejected for «reduces pain» ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Ibuprofen is a nonsteroidal anti-inflammatory drug used to reduce pain, fever and inflammation.",
    "ایبوپروفن یک داروی ضدالتهاب است که برای کاهش درد، تب و التهاب استفاده می‌شود.",
    "الإيبوبروفين دواء مضاد للالتهاب يقلل الألم والحمى.",
])
def test_a_plain_description_of_what_it_reduces_is_accepted(text):
    assert db_.clean_summary(text) is not None


@pytest.mark.parametrize("text", ["Stop taking warfarin before surgery today.", "Reduce your dose of ibuprofen at night.", "You should take it twice a day always.", "قطع کنید مصرف این دارو را بلافاصله"])
def test_a_real_instruction_is_still_rejected(text):
    assert db_.clean_summary(text) is None


def test_the_trusted_list_is_wider_and_social_sources_are_never_kept():
    assert db_._is_trusted("https://go.drugbank.com/drugs/DB01050") and db_._is_trusted("https://www.healthline.com/x")
    assert db_._is_blocked("https://www.reddit.com/r/x") and db_._is_blocked("https://t.me/x") and not db_._is_blocked("https://www.nhs.uk/x")
    brief = db_.validate({"recognized": True, "generic_name": "x", "summary": "a pain and fever reliever used for headaches",
                          "sources": [{"title": "r", "url": "https://www.reddit.com/a"}, {"title": "n", "url": "https://www.nhs.uk/a"}, {"title": "o", "url": "https://some-clinic.example.org/a"}]})
    assert brief is not None and "reddit.com" not in brief.hosts and brief.urls[0].startswith("https://www.nhs.uk") and len(brief.urls) == 2


# ---- the facts pack --------------------------------------------------------------------------------------------------------------------------------------
def test_facts_are_cleaned_and_cautions_need_two_sites_or_an_authority():
    f = db_.validate_facts(FACTS_JSON)
    assert f.uses == ("سردرد", "تب", "درد عضله") and f.cautions and f.food == "with_food" and f.two_source and len(f.urls) == 2
    one = dict(FACTS_JSON, sources=[{"title": "x", "url": "https://some-clinic.example.org/a"}])
    assert db_.validate_facts(one).cautions == ()  # one unknown site: the uses are kept, the cautions are not
    auth = dict(FACTS_JSON, sources=[{"title": "x", "url": "https://www.nhs.uk/a"}])
    assert db_.validate_facts(auth).cautions  # one authority is enough


def test_facts_drop_doses_digits_and_links_and_refuse_the_unknown():
    dirty = dict(FACTS_JSON, uses=["سردرد", "هر ۸ ساعت یک قرص", "see https://x.com", "200 mg daily", "تب"], cautions=["زخم معده", "دوز بالا"])
    f = db_.validate_facts(dirty)
    assert f.uses == ("سردرد", "تب") and f.cautions == ("زخم معده",)
    assert db_.validate_facts(dict(FACTS_JSON, recognized=False)) is None
    assert db_.validate_facts(dict(FACTS_JSON, uses=["۴ عدد"])) is None
    assert db_.validate_facts(dict(FACTS_JSON, sources=[{"title": "r", "url": "https://www.reddit.com/x"}])) is None


def test_lookup_facts_sends_the_name_only_caches_and_is_fail_open():
    client = _Client(FACTS_JSON)
    f = db_.lookup_facts("Ibuprofen", "fa", client)
    assert f is not None and client.calls[0]["input"] == "Ibuprofen" and client.calls[0]["tools"] == [{"type": "web_search"}]
    assert db_.lookup_facts("Ibuprofen", "fa", client) is f and len(client.calls) == 1  # cached
    assert db_.lookup_facts("a long sentence about my own illness and medicine habits please", "fa", _Client(FACTS_JSON)) is None  # not a medicine name: nothing leaves
    assert db_.lookup_facts("Panadol", "fa", _Client(RuntimeError("down"))) is None
    assert db_.lookup_facts("Panadol", "fa", _Client("not json at all")) is None


def test_lookup_facts_respects_the_kill_switch_and_the_cap(monkeypatch):
    monkeypatch.setenv(db_.DISABLED_ENV, "1")
    assert db_.lookup_facts("Ibuprofen", "fa", _Client(FACTS_JSON)) is None
    monkeypatch.delenv(db_.DISABLED_ENV)
    monkeypatch.setattr(db_, "_take_quota", lambda: False)
    assert db_.lookup_facts("Ibuprofen", "fa", _Client(FACTS_JSON)) is None


# ---- BE-3: the symptom is understood from the user's own words ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, cat", [
    ("از صبح سردرد دارم", "headache"), ("سرم درد می‌کند", "headache"), ("I have a headache since morning", "headache"), ("عندي صداع من الصباح", "headache"), ("migraine again", "headache"),
    ("دندانم درد می‌کند", "tooth"), ("my tooth hurts badly", "tooth"), ("ألم في الأسنان", "tooth"),
    ("پریودم درد دارد", "period"), ("period cramps today", "period"),
    ("معده‌ام می‌سوزد", "stomach"), ("nausea and heartburn", "stomach"), ("غثيان", "stomach"),
    ("تب و گلودرد دارم", "cold"), ("I caught a cold with fever", "cold"), ("زكام وسعال", "cold"),
    ("کمرم درد می‌کند", "muscle"), ("my knee hurts", "muscle"), ("ألم في الظهر", "muscle"),
    ("بی‌حالی", "general"), ("درد دارم", "general"), ("I feel unwell", "general"),
])
def test_the_category_comes_from_the_users_words_not_from_the_bare_word_pain(text, cat):
    assert ma.category_of(text) == cat


@pytest.mark.parametrize("good, lang", [
    ("ژلوپین طبق اطلاعات من برای سردرد هم به کار می‌رود، ولی با پزشک یا داروساز هم‌نظر شو.", "fa"),
    ("Gelopain is usually taken for headaches according to what I found.", "en"),
    ("يُستخدم هذا الدواء عادةً للصداع بحسب ما وجدت من معلومات.", "ar"),
])
def test_a_good_line_passes(good, lang):
    assert ma.valid_line(good, lang, ("Gelopain",)) == good


@pytest.mark.parametrize("bad, lang", [
    ("هر ۸ ساعت یک عدد از آن را مصرف کن تا بهتر شوی.", "fa"), ("Take 400 mg every eight hours until it passes.", "en"), ("see https://example.com for more details", "en"),
    ("مصرفش را قطع کن و داروی دیگری بخور تا درد برود.", "fa"), ("Stop taking it and switch to another medicine today.", "en"),
    ("بهتر است آسپرین هم همراهش مصرف کنی تا زودتر اثر کند.", "fa"), ("You could also try paracetamol together with it for the pain.", "en"),
    ("مبتلا به میگرن هستی و باید مراقب باشی.", "fa"), ("Do not worry, it is nothing serious at all.", "en"),
    ("اگر دوست داری بیشتر دربارهٔ آن بگویم، بپرس.", "fa"), ("If you like I can tell you more about it later.", "en"),
    ("در صورت تشدید با اورژانس تماس بگیر یا شماره ۱۱۵ را بگیر.", "fa"), ("Short.", "en"), ("This is an English sentence inside a Persian chat reply.", "fa"),
])
def test_a_line_that_breaks_a_guard_is_dropped(bad, lang):
    assert ma.valid_line(bad, lang, ("Gelopain",)) is None


@pytest.mark.parametrize("bad, lang", [
    ("Take it twice daily with food and plenty of water.", "en"), ("You can use it every few hours when the pain returns.", "en"), ("Take it three times a day after meals today.", "en"),
    ("Swallow one with water before bedtime tonight.", "en"), ("روزی دو بار با غذا مصرف کن تا سردردت بهتر شود.", "fa"), ("هر چند ساعت یک بار آن را بخور تا درد برود.", "fa"),
    ("قبل از خواب آن را مصرف کن تا بهتر بخوابی.", "fa"), ("تناوله مرتين في اليوم مع الطعام بعد الأكل.", "ar"), ("خذه كل ست ساعات عند الحاجة للألم.", "ar"),
])
def test_spelled_out_schedules_and_take_it_instructions_are_dropped(bad, lang):
    assert ma.valid_line(bad, lang, ("Gelopain",)) is None


@pytest.mark.parametrize("good, lang", [
    ("آب کافی بنوش و در جای آرام چند دقیقه استراحت کن تا سردردت سبک‌تر شود.", "fa"), ("Rest in a quiet, dim room and drink enough water today.", "en"),
    ("ارتح في مكان هادئ خافت الضوء واشرب ماءً كافيًا اليوم.", "ar"),
])
def test_ordinary_care_lines_still_pass(good, lang):
    assert ma.valid_line(good, lang, ("Gelopain",)) == good


def test_the_users_own_medicine_may_be_named_but_no_other_one():
    assert ma.valid_line("Ibuprofen is the active ingredient in this pack, which is why it fits.", "en", ("Gelopain", "Ibuprofen"))
    assert ma.valid_line("Ibuprofen is the active ingredient in this pack, which is why it fits.", "en", ("Gelopain",)) is None


GOOD_VOICE = {
    "relation": "ژلوپین طبق اطلاعات من از داروهای رایج برای سردرد است، پس برای سردرد صبح امروز تو هم مناسب به نظر می‌رسد.",
    "care": ["امروز آب کافی بنوش و چند دقیقه در جای آرام استراحت کن.", "مدتی از صفحهٔ نمایش دور بمان و وعدهٔ غذایی را حذف نکن."],
    "question": "سردردت بیشتر یک‌طرفه است یا کل سر را می‌گیرد؟",
}


def test_the_voice_returns_validated_lines():
    facts = db_.validate_facts(FACTS_JSON)
    out = ma.voice(facts, "ژلوپین", "از صبح سردرد دارم", {}, "fa", _Client(GOOD_VOICE))
    assert out and out["relation"] and len(out["care"]) == 2 and out["question"].endswith("؟")


def test_one_bad_voiced_line_drops_the_whole_voice():
    facts = db_.validate_facts(FACTS_JSON)
    bad = dict(GOOD_VOICE, care=[GOOD_VOICE["care"][0], "هر ۸ ساعت دو عدد دیگر هم مصرف کن."])
    assert ma.voice(facts, "ژلوپین", "سردرد", {}, "fa", _Client(bad)) is None
    assert ma.voice(facts, "ژلوپین", "سردرد", {}, "fa", _Client(dict(GOOD_VOICE, question="سردردت یک‌طرفه است."))) is None  # a question must be a question
    assert ma.voice(facts, "ژلوپین", "سردرد", {}, "fa", _Client(dict(GOOD_VOICE, care=["فقط یک خط کوتاه مراقبتی هست."]))) is None  # 2 care lines at least


def test_the_voice_is_off_without_facts_with_the_switch_and_on_model_errors(monkeypatch):
    facts = db_.validate_facts(FACTS_JSON)
    assert ma.voice(None, "x", "سردرد", {}, "fa", _Client(GOOD_VOICE)) is None
    assert ma.voice(facts, "ژلوپین", "سردرد", {}, "fa", _Client(RuntimeError("down"))) is None
    monkeypatch.setenv(ma.VOICE_DISABLED_ENV, "1")
    assert ma.voice(facts, "ژلوپین", "سردرد", {}, "fa", _Client(GOOD_VOICE)) is None


def test_the_voice_sees_the_facts_and_the_users_words_but_never_asks_for_a_dose():
    facts = db_.validate_facts(FACTS_JSON)
    client = _Client(GOOD_VOICE)
    ma.voice(facts, "ژلوپین", "از صبح سردرد دارم", {"allergies": "آسپرین"}, "fa", client)
    sent = json.loads(client.calls[0]["input"])
    assert sent["USER_WORDS"] == "از صبح سردرد دارم" and sent["MEDICINE_FACTS"]["usually_used_for"] and sent["USER_CONTEXT"] == {"allergies": "آسپرین"}
    assert "dose" in client.calls[0]["instructions"] and "Never write a dose" in client.calls[0]["instructions"]


# ---- the whole answer ------------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture()
def offline(monkeypatch):
    monkeypatch.setattr(ma, "_user_context", lambda db, uid: {})


def test_headache_with_an_ibuprofen_pack_gets_a_meaningful_answer_with_voice(offline, monkeypatch):
    facts = db_.validate_facts(FACTS_JSON)
    monkeypatch.setattr(db_, "lookup_facts", lambda name, lang, client=None: facts)
    r = ma.compose_sick(object(), 1, "زوربیتول", "Zorbitolum", "از صبح سردرد دارم", "fa", client=_Client(GOOD_VOICE), form="tablet")
    assert GOOD_VOICE["relation"] in r.text and GOOD_VOICE["care"][0] in r.text and GOOD_VOICE["question"] in r.text
    assert sedi_copy.t("medpack.label.food", "fa", name="زوربیتول") in r.text and sedi_copy.t("medpack.doctor", "fa") in r.text
    assert "زخم معده" in r.text and r.voiced and r.searched and r.urls == facts.urls
    assert "https://" not in r.text  # the links are never in the answer


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("symptom, cat", [("headache since morning", "headache"), ("toothache", "tooth"), ("period pain", "period"), ("stomach ache", "stomach"), ("fever and sore throat", "cold"),
                                          ("knee pain", "muscle"), ("I feel unwell", "general")])
def test_without_the_model_the_fallback_is_built_from_the_same_facts(offline, monkeypatch, lang, symptom, cat):
    facts = db_.validate_facts(FACTS_JSON)
    monkeypatch.setattr(db_, "lookup_facts", lambda name, l, client=None: facts)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    r = ma.compose_sick(object(), 1, "Gelopain", "Ibuprofen", symptom, lang)
    assert sedi_copy.t(f"medpack.care.{cat}", lang) in r.text and sedi_copy.t(f"medpack.q.{cat}", lang) in r.text and not r.voiced
    assert sedi_copy.t("medpack.doctor", lang) in r.text and "Gelopain" in r.text


@pytest.mark.parametrize("use, cat, expected", [("acid reflux", "cold", False), ("تبدیل غذا", "cold", False), ("flu", "cold", True), ("fever", "cold", True), ("تب", "cold", True), ("headache", "headache", True),
                                                ("آنفلوانزا", "cold", True), ("back pain", "muscle", True)])
def test_a_use_matches_only_as_a_complete_term(use, cat, expected):
    assert bool(ma._USE_RX[cat].search(ma.am.norm(use))) is expected


def test_a_reflux_medicine_is_not_called_a_cold_medicine(offline, monkeypatch):
    facts = db_.validate_facts(dict(FACTS_JSON, uses=["acid reflux"]))
    monkeypatch.setattr(db_, "lookup_facts", lambda name, l, client=None: facts)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    text = ma.compose_sick(object(), 1, "Zorbitol", "", "fever and sore throat", "en").text
    assert sedi_copy.t("medpack.rel.other", "en", name="Zorbitol", symptom=sedi_copy.t("medpack.symptom.cold", "en"), uses="acid reflux") in text


def test_the_known_medicines_and_conditions_reach_the_voice(monkeypatch):
    monkeypatch.setattr(ma, "_canonical_context", lambda db, uid: {"tracked_medicines": "Metformin", "recorded_conditions": "Diabetes"})
    monkeypatch.setattr("backend.app.services.i6.memory_writes.list_facts_readonly_or_empty", lambda db, uid, domain=None: [])
    assert ma._user_context(object(), 1) == {"tracked_medicines": "Metformin", "recorded_conditions": "Diabetes"}


def test_the_canonical_reader_is_consent_gated_and_fail_open(monkeypatch):
    monkeypatch.setattr("backend.app.services.i6.consent_service.has_permission", lambda *a, **k: False)
    assert ma._canonical_context(object(), 1) == {}
    monkeypatch.setattr("backend.app.services.i6.consent_service.has_permission", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down")))
    assert ma._canonical_context(object(), 1) == {}


def test_the_relation_says_whether_the_symptom_is_among_the_uses(offline, monkeypatch):
    facts = db_.validate_facts(FACTS_JSON)  # uses: headache / fever / muscle pain
    monkeypatch.setattr(db_, "lookup_facts", lambda name, l, client=None: facts)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    among = ma.compose_sick(object(), 1, "زوربیتول", "", "سردرد دارم", "fa").text
    assert sedi_copy.t("medpack.rel.match", "fa", name="زوربیتول", symptom=sedi_copy.t("medpack.symptom.headache", "fa"), uses="سردرد، تب، درد عضله") in among
    other = ma.compose_sick(object(), 1, "زوربیتول", "", "دندانم درد می‌کند", "fa").text
    assert sedi_copy.t("medpack.rel.other", "fa", name="زوربیتول", symptom=sedi_copy.t("medpack.symptom.tooth", "fa"), uses="سردرد، تب، درد عضله") in other


def test_without_any_facts_the_answer_is_still_useful_and_honest(offline, monkeypatch):
    monkeypatch.setattr(db_, "lookup_facts", lambda name, l, client=None: None)
    r = ma.compose_sick(object(), 1, "دارونامعلوم", "", "از صبح سردرد دارم", "fa")
    assert sedi_copy.t("medpack.rel.unknown", "fa", name="دارونامعلوم", symptom=sedi_copy.t("medpack.symptom.headache", "fa")) in r.text
    assert sedi_copy.t("medpack.care.headache", "fa") in r.text and sedi_copy.t("medpack.label.plain", "fa", name="دارونامعلوم") in r.text and not r.searched and r.urls == ()


def test_the_brand_is_tried_after_the_generic(offline, monkeypatch):
    asked = []
    monkeypatch.setattr(db_, "lookup_facts", lambda name, l, client=None: asked.append(name))
    ma.compose_sick(object(), 1, "Zorbitol 10", "Zorbitolum", "headache", "en")
    assert asked == ["Zorbitolum", "Zorbitol 10"]


def test_no_number_and_no_link_ever_reaches_the_user_text(offline, monkeypatch):
    facts = db_.validate_facts(FACTS_JSON)
    monkeypatch.setattr(db_, "lookup_facts", lambda name, l, client=None: facts)
    monkeypatch.setattr(ma, "_voice_enabled", lambda: False)
    for lang in LANGS:
        for symptom in ("headache", "toothache", "period pain", "stomach ache", "fever", "knee pain", "unwell"):
            text = ma.compose_sick(object(), 1, "Gelopain", "Ibuprofen", symptom, lang).text
            assert not any(ch.isdigit() for ch in text) and "http" not in text


# ---- sources: kept, shown on «how do you know?» ---------------------------------------------------------------------------------------------------------
class _Store:
    def __init__(self):
        self.value = None


@pytest.fixture()
def store(monkeypatch):
    s = _Store()
    monkeypatch.setattr("backend.app.services.i6.memory_writes.write_fact", lambda db, uid, dom, key, val, **kw: setattr(s, "value", val))
    monkeypatch.setattr(ma, "_read_sources", lambda db, uid: list((s.value or {}).get("items", [])))
    return s


def test_sources_are_kept_per_medicine_newest_three(store):
    for i in range(5):
        assert ma.remember_sources(object(), 1, f"med{i}", [f"https://www.nhs.uk/{i}"])
    assert [e["name"] for e in store.value["items"]] == ["med2", "med3", "med4"]
    ma.remember_sources(object(), 1, "med3", ["https://www.nhs.uk/new"])
    assert [e["name"] for e in store.value["items"]] == ["med2", "med4", "med3"] and store.value["items"][-1]["urls"] == ["https://www.nhs.uk/new"]
    assert not ma.remember_sources(object(), 1, "x", ["http://insecure.example.com"]) and not ma.remember_sources(object(), 1, "", ["https://a.org/x"])


@pytest.mark.parametrize("text", ["از کجا می‌دانی؟", "از کجا میدونی این را", "منبعش چیه", "منبع اطلاعات چیست", "how do you know this", "where did you get that", "what's your source", "من أين تعرف هذا"])
def test_the_source_question_is_recognised(text):
    assert ma.is_source_question(text)


@pytest.mark.parametrize("text", ["منبع درآمد من کم است", "سلام", "امروز ورزش کردم", "my source of income is low", "من أين أنت"])
def test_other_talk_is_not_the_source_question(text):
    assert not ma.is_source_question(text)


def test_how_do_you_know_returns_the_pages_as_independent_openable_bubbles(store):
    ma.remember_sources(object(), 1, "ژلوپین", ["https://www.nhs.uk/medicines/ibuprofen/", "https://go.drugbank.com/drugs/DB01050"])
    r = ma.source_reply(object(), 1, "از کجا می‌دانی؟", "fa")
    assert r is not None and sedi_copy.t("medpack.source.intro", "fa", name="ژلوپین") == str(r)
    assert [l["url"] for l in r.links] == ["https://www.nhs.uk/medicines/ibuprofen/", "https://go.drugbank.com/drugs/DB01050"]
    assert all(l["title"] and l["location"] and l["link_text"] and l["kind"] == "article" for l in r.links) and [l["index"] for l in r.links] == [1, 2]
    assert "http" not in str(r)  # no raw URL in the text; the app draws the links under their own bubbles


def test_old_or_missing_sources_are_not_shown(store):
    assert ma.source_reply(object(), 1, "از کجا می‌دانی؟", "fa") is None  # nothing kept
    store.value = {"items": [{"name": "x", "urls": ["https://www.nhs.uk/x"], "at": (date.today() - timedelta(days=3)).isoformat()}]}
    assert ma.source_reply(object(), 1, "از کجا می‌دانی؟", "fa") is None  # older than two days
    store.value = {"items": [{"name": "x", "urls": ["https://www.nhs.uk/x"], "at": date.today().isoformat()}]}
    assert ma.source_reply(object(), 1, "سلام", "fa") is None


# ---- wired into the conversation ------------------------------------------------------------------------------------------------------------------------
def test_the_pack_card_keeps_its_pages_but_does_not_show_them(monkeypatch):
    from backend.app.services.i7 import health_documents as hd

    kept = []
    brief = db_.DrugBrief(recognized=True, summary="a pain and fever reliever", generic_name="ibuprofen", hosts=("nhs.uk", "drugbank.com"), two_source=True, urls=("https://www.nhs.uk/a", "https://go.drugbank.com/b"))
    monkeypatch.setattr(db_, "lookup", lambda name, lang, client=None: brief)
    monkeypatch.setattr(ma, "remember_sources", lambda db, uid, name, urls: kept.append((name, tuple(urls))) or True)
    payload = hd._pack_payload({"brand": "GELOPAIN 400", "generic": "Ibuprofen", "strength": "400 mg", "form": "tablet"}, "fa", object(), 1)
    assert kept == [("GELOPAIN 400", brief.urls)] and "nhs.uk" not in payload["intro"] and "http" not in payload["intro"]


def test_the_brand_is_the_second_chance_for_the_card_introduction(monkeypatch):
    from backend.app.services.i7 import health_documents as hd

    asked = []
    brief = db_.DrugBrief(recognized=True, summary="a pain and fever reliever", hosts=("nhs.uk",), urls=("https://www.nhs.uk/a",))
    monkeypatch.setattr(db_, "lookup", lambda name, lang, client=None: (asked.append(name) or (brief if name == "GELOPAIN 400" else None)))
    payload = hd._pack_payload({"brand": "GELOPAIN 400", "generic": "Ibuprofen"}, "en")
    assert asked == ["Ibuprofen", "GELOPAIN 400"] and "a pain and fever reliever" in payload["intro"]


def test_the_new_keys_are_registered_and_kept_out_of_the_model_context():
    from backend.app.services.memory.memory_contract import ALLOWED_KEYS, I6_CONTEXT_EXCLUDED_KEYS, I6_USER_STATED_HEALTH_KEYS

    assert "medicine_sources" in ALLOWED_KEYS["medical"]
    assert ("medical", "medicine_sources") in I6_CONTEXT_EXCLUDED_KEYS and ("medical", "medicine_sources") not in I6_USER_STATED_HEALTH_KEYS


@pytest.mark.parametrize("lang", LANGS)
def test_every_new_text_exists_in_three_languages_with_the_same_placeholders(lang):
    import re

    keys = [f"medpack.symptom.{c}" for c in ("headache", "tooth", "period", "stomach", "cold", "muscle", "general")]
    keys += [f"medpack.care.{c}" for c in ("headache", "tooth", "period", "stomach", "cold", "muscle", "general")]
    keys += [f"medpack.q.{c}" for c in ("headache", "tooth", "period", "stomach", "cold", "muscle", "general")]
    keys += ["medpack.rel.match", "medpack.rel.other", "medpack.rel.unknown", "medpack.label.food", "medpack.label.plain", "medpack.cautions", "medpack.doctor",
             "medpack.source.intro", "medpack.source.title", "medpack.source.link", "medpack.intro.line"]
    fill = {"name": "{name}", "symptom": "{symptom}", "uses": "{uses}", "cautions": "{cautions}", "site": "{site}", "summary": "{summary}"}
    for key in keys:
        assert set(re.findall(r"\{(\w+)\}", sedi_copy.t(key, lang, **fill))) == set(re.findall(r"\{(\w+)\}", sedi_copy.t(key, "fa", **fill)))


# ---- Codex P2 round 2 (PR 291): ambiguous words must not assert suitability --------------------------------------------
def test_ambiguous_use_words_do_not_match_symptom():
    assert not ma._USE_RX["stomach"].search("high uric acid levels")
    assert not ma._USE_RX["muscle"].search("migraine pain")
    assert ma._USE_RX["stomach"].search("acid reflux")
    assert ma._USE_RX["muscle"].search("back pain")
    assert ma._USE_RX["muscle"].search("کمر درد")


def test_facts_with_schedules_or_stop_instructions_are_dropped():
    """Codex P1 round 3, PR 291: facts are rendered too, so schedules / start-stop instructions never pass."""
    f = db_.Facts(generic_name="x", drug_class="pain reliever", uses=("headache", "take it twice daily"),
                  cautions=("stop warfarin before surgery", "avoid alcohol"), food="", hosts=("a.com",), urls=("https://a.com/x",),
                  two_source=False, on_date="2026-12-10")
    out = ma.safe_facts(f)
    assert out.uses == ("headache",) and out.cautions == ("avoid alcohol",)
    f2 = db_.Facts(generic_name="x", drug_class="", uses=("روزی دو بار",), cautions=(), food="", hosts=("a.com",), urls=(), two_source=False, on_date="2026-12-10")
    assert ma.safe_facts(f2) is None and ma.safe_facts(None) is None
