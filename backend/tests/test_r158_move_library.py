"""R-158: the home-exercise move library - names in fa/ar/en, how-to answers, care for a known sore area, the swim / push-up question, and the session
builder drawing from the library (filtered by the user's limit)."""
from __future__ import annotations

import pytest

from backend.app import sedi_copy
from backend.app.services.i8 import move_library as ml
from backend.app.services.i8 import programme_interview as pi


@pytest.mark.parametrize(
    "text,move",
    [
        ("پلانک رو چطور انجام بدم؟", "plank"),
        ("چگونه شنای سوئدی بزنم", "push_up"),
        ("شنا سوئدی درست انجام دادنش چطوره", "push_up"),
        ("دراز و نشست را درست یاد بده", "sit_up"),
        ("طرز اجرای کرانچ چیه", "crunch"),
        ("آموزش پلانک جانبی", "side_plank"),
        ("how do I do a push-up?", "push_up"),
        ("how to do a side plank", "side_plank"),
        ("how should I do a squat", "squat"),
        ("how to do lunges", "lunge"),
        ("كيف أؤدي تمرين البلانك", "plank"),
        ("كيف أعمل تمرين الضغط", "push_up"),
        ("آموزش کشش پشت ران", "hamstring_stretch"),
        ("چطور اسکات بزنم", "squat"),
    ],
)
def test_find_move_and_how_intent(text, move):
    assert ml.find_move(text) == move
    assert ml._HOW.search(ml._fold(text))


def test_longest_name_wins():
    assert ml.find_move("how to do a knee push up") == "knee_push_up"
    assert ml.find_move("پلانک جانبی") == "side_plank"


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_every_move_has_a_full_text_and_a_short_note(lang):
    for mid in ml.MOVES:
        for part in ("name", "how", "mistake", "easier"):
            assert sedi_copy.t(f"move.{mid}.{part}", lang).strip(), (mid, part, lang)
        assert len(ml.note(mid, lang, 2, 8)) <= 300, (mid, lang)
        assert ml.answer(mid, lang)
    for area in ("knee", "back", "neck", "shoulder", "wrist", "ankle", "hip", "elbow", "foot"):
        assert sedi_copy.t(f"move.area.{area}", lang).strip()


def test_answer_has_steps_mistake_easier_and_start_and_care_only_for_a_loaded_area():
    plain = ml.answer("plank", "fa")
    assert "خطای رایج" in plain and "اگر سخت بود" in plain and "شروع پیشنهادی" in plain and "حساس" not in plain
    careful = ml.answer("sit_up", "fa", {"back"})
    assert "کمر" in careful and "حساس" in careful
    assert "حساس" not in ml.answer("sit_up", "fa", {"knee"})  # a sore knee does not load a sit-up


def test_how_to_handle_uses_memory_pain_and_the_users_own_words(monkeypatch):
    from backend.app.services.i8 import interview_engine as eng

    monkeypatch.setattr(eng, "memory_texts", lambda db, u, keys: {("medical", "health_concerns"): "دیسک کمر", ("function", "mobility"): "بدون درد زانو"})
    reply = ml.handle(object(), 1, "دراز و نشست را چطور انجام بدهم", "fa")
    assert reply and "کمر" in reply and "حساس" in reply
    knee = ml.handle(object(), 1, "اسکات را چطور انجام بدهم", "fa")
    assert knee and "حساس" not in knee  # «بدون درد زانو» is no pain


def test_not_a_how_to_question_is_left_alone():
    assert ml.handle(None, 1, "امروز پلانک زدم", "fa") is None
    assert ml.handle(None, 1, "سلام چطوری", "fa") is None


def test_swim_is_understood_from_the_sentences_never_asked(monkeypatch):
    """R-158 am.1: «شنا» = push-up or swimming is decided by this message, the turns before it and the open interview; no clarifying question."""
    monkeypatch.setattr(ml, "_history", lambda db, u: [])
    fa = "شنا و دراز نشست را چطور انجام بدهم"  # a list of floor moves: the push-up
    assert ml.swim_or_push_up(None, 1, fa) == "push_up"
    reply = ml.handle(None, 1, fa, "fa")
    assert ml.find_moves(fa) == ["push_up", "sit_up"] or ml.find_moves(fa, None, 1) == ["push_up", "sit_up"]
    assert reply and sedi_copy.t("move.push_up.name", "fa") in reply and sedi_copy.t("move.sit_up.name", "fa") in reply
    assert reply.count(sedi_copy.t("move.answer.close", "fa")) == 1  # one closing line for the whole answer
    assert ml.swim_or_push_up(None, 1, "شنا در استخر را چطور یاد بگیرم") == "swim"
    assert ml.handle(None, 1, "چطور در استخر شنا کنم", "fa") is None  # swimming: the normal conversation answers
    assert ml.handle(None, 1, "شنا رو چطور انجام بدم", "fa") is None  # nothing decides: no question, the conversation (which sees the chat) answers
    assert "؟" not in (ml.handle(None, 1, "شنا رو چطور انجام بدم", "fa") or "")


def test_swim_uses_the_previous_turns(monkeypatch):
    monkeypatch.setattr(ml, "_history", lambda db, u: ["دارم تمرین خانگی برای سینه و بازو می‌چینم", "برنامهٔ خانگی را آماده می‌کنم"])
    assert ml.swim_or_push_up(object(), 1, "شنا رو چطور انجام بدم") == "push_up"
    reply = ml.handle(object(), 1, "شنا رو چطور انجام بدم", "fa")
    assert reply and sedi_copy.t("move.push_up.how", "fa")[:20] in reply
    monkeypatch.setattr(ml, "_history", lambda db, u: ["می‌خواهم شنا یاد بگیرم", "کدام استخر نزدیک من است"])
    assert ml.swim_or_push_up(object(), 1, "شنا رو چطور انجام بدم") == "swim"
    assert ml.handle(object(), 1, "شنا رو چطور انجام بدم", "fa") is None


def test_suitability_follows_the_known_sore_area():
    assert ml.suitable("sit_up", False, set()) is True
    assert ml.suitable("sit_up", True, {"back"}) is False
    assert ml.suitable("sit_up", True, {"knee"}) is True
    assert ml.suitable("plank", True, set()) is False  # an unknown limit keeps only the gentle moves
    assert ml.suitable("cat_cow", True, set()) is True
    assert ml.suitable("bird_dog", True, {"back"}) is True  # the older gentle moves stay


def test_session_draws_library_moves_and_respects_a_back_limit():
    a = {"kind": "home", "focus": ["core", "chest", "legs"], "minutes": 40, "days": 3, "time": "07:00"}
    _k, items, gentle = pi.build_exercise(a, "fa")
    notes = " ".join(i["note"] for i in items)
    assert gentle is False and ("پلانک" in notes or "کرانچ" in notes or "شنا" in notes)
    assert all(len(i["note"]) <= 300 for i in items)
    b = dict(a, limit=True, limit_text="دیسک کمر")
    _k2, items2, gentle2 = pi.build_exercise(b, "fa")
    joined = " ".join(i["note"] for i in items2)
    assert gentle2 is True and "کرانچ" not in joined and "دراز و نشست" not in joined  # nothing that loads the back
    for lang in ("ar", "en"):
        assert pi.build_exercise(a, lang)[1]


def test_session_items_are_valid_for_the_programme_store():
    from backend.app.services.i8 import programmes as pg

    _k, items, _g = pi.build_exercise({"kind": "home", "focus": ["core", "chest", "arms", "legs", "back"], "minutes": 60, "days": 3, "time": "07:00"}, "fa")
    for idx, it in enumerate(items):
        pg._clean_exercise_item(it, idx)


# ---------------------------------------------------------------- part 2: Sedi searches sports / general sites and stores what she finds
def test_exercise_search_request_is_classified_into_the_exercise_lane():
    from backend.app.services.i5 import health_research as hr

    for text, topic in (("پلانک رو سرچ کن", "Plank"), ("search for how to do a push-up", "Push-up"), ("درباره یوگا سرچ کن", "yoga"), ("ابحث عن تمرين البلانك", "Plank")):
        req = hr.classify(text, None)
        assert req and req.lane == hr.LANE_EXERCISE and req.topic == topic, (text, req)
        assert "form" in req.query and len(req.query) <= 120
    health = hr.classify("درباره دیابت سرچ کن", "fa")
    assert health and health.lane == hr.LANE_HEALTH
    assert hr.classify("پلانک چطور است", None) is None  # no explicit search request


def test_exercise_query_carries_nothing_of_the_sentence():
    from backend.app.services.i5 import health_research as hr

    req = hr.classify("من علی هستم، شماره‌ام 09123456789 است، پلانک را سرچ کن", "fa")
    assert req and "علی" not in req.query and "0912" not in req.query and req.query.startswith("Plank")


class _Client:
    def __init__(self, results):
        import json
        from types import SimpleNamespace

        self.seen = {}
        self.responses = SimpleNamespace(create=lambda **kw: (self.seen.update(kw) or SimpleNamespace(output_text=json.dumps({"results": results}))))


def test_exercise_research_turn_uses_the_exercise_rules_and_cards(monkeypatch):
    from backend.app.services.i5 import health_research as hr

    hr._cache.clear()
    hr._usage.clear()
    monkeypatch.setenv(hr.FLAG, "1")
    raw = [{"title": "How to plank", "fact": "Keep the body in a straight line from head to heels and tighten the stomach.", "observed_date": "2025-01-10", "source_url": "https://www.nhs.uk/live-well/exercise/plank/"}]
    client = _Client(raw)
    block, links = hr.research_turn(None, None, "پلانک رو سرچ کن", "fa", client)
    assert block and "EXERCISE RESEARCH" in block and "nhs.uk" in block
    assert "EXERCISE EDUCATION" in client.seen["instructions"] and client.seen["input"].startswith("Plank")
    assert links and links[0]["kind"] == "article" and links[0]["url"].startswith("https://www.nhs.uk/")


def test_exercise_findings_are_stored_as_candidates_in_their_own_domain(monkeypatch):
    from backend.app import models
    from backend.app.services.i5 import health_research_store as st
    from backend.tests.test_r153_health_research_store import FakeDB

    monkeypatch.setenv(st.STORE_FLAG, "1")
    db = FakeDB()
    item = {"title": "Plank", "fact": "Keep a straight line from head to heels.", "observed_date": "", "source_url": "https://www.nhs.uk/live-well/exercise/plank/", "tier": 1}
    assert st.store_findings(db, "Plank", "fa", [item], lane="exercise") == 1
    ku = db.rows[models.KnowledgeUnit][0]
    assert ku.domain == st.EXERCISE_DOMAIN and ku.runtime_eligibility == "REVIEW_REQUIRED" and ku.topic_taxonomy == "web_research/exercise/plank"


def test_library_answer_steps_aside_for_an_explicit_search_when_the_flag_is_on(monkeypatch):
    from backend.app.services.i5 import health_research as hr

    monkeypatch.setenv(hr.FLAG, "1")
    assert ml.handle(None, 1, "پلانک را سرچ کن و بگو چطور انجام بدهم", "fa") is None
    monkeypatch.delenv(hr.FLAG)
    assert ml.handle(None, 1, "پلانک را سرچ کن و بگو چطور انجام بدهم", "fa")  # flag off: the library still answers


# ---------------------------------------------------------------- the complete list (R-158 am.2): home + physiotherapy, all known by name
def test_the_library_is_complete_and_consistent():
    from backend.app.services.i8 import body_model as bm

    homes = [m for m, c in ml.CATEGORY.items() if c == "home"]
    physios = [m for m, c in ml.CATEGORY.items() if c == "physio"]
    assert len(homes) >= 45 and len(physios) >= 20 and len(ml.MOVES) >= 65
    for mid, row in ml.MOVES.items():
        assert row[0] in bm.ACTIVITIES, mid  # every activity is a real, measurable one
        assert row[1] in ("reps", "hold") and row[2] >= 1 and row[3] >= 1
    for region in ("knee", "back", "neck", "shoulders", "hips", "ankle", "wrist", "balance"):
        assert any(ml.REGION[m] == region and ml.CATEGORY[m] == "physio" for m in ml.MOVES) or region in ("back", "neck", "hips"), region
    for need in ("knee", "back", "neck", "shoulders", "hips", "ankle", "wrist"):
        assert [m for m in ml.MOVES if ml.REGION[m] == need and ml.MOVES[m][5]], need  # a gentle move for every region


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_every_move_is_found_by_its_own_name_and_has_a_short_note(lang):
    for mid in ml.MOVES:
        name = sedi_copy.t(f"move.{mid}.name", lang)
        for part in ("how", "mistake", "easier"):
            assert sedi_copy.t(f"move.{mid}.{part}", lang).strip()
        found = ml.find_moves(name)
        assert mid in found, (lang, mid, name, found)
        note = ml.note(mid, lang, 2, 8)
        assert len(note) <= 300 and name in note


def test_the_list_question_is_answered_from_the_library():
    fa = ml.handle(None, 1, "چه حرکت‌های فیزیوتراپی بلدی؟", "fa")
    assert fa and sedi_copy.t("move.quad_set.name", "fa") in fa and sedi_copy.t("move.plank.name", "fa") not in fa
    home = ml.handle(None, 1, "لیست حرکات تمرینی خانگی را بگو", "fa")
    assert home and sedi_copy.t("move.plank.name", "fa") in home and sedi_copy.t("move.quad_set.name", "fa") not in home
    en = ml.handle(None, 1, "which home exercises do you know?", "en")
    assert en and "Plank" in en
    assert ml.handle(None, 1, "سلام امروز حالم خوب است", "fa") is None


def test_physio_programme_is_a_set_of_rehabilitation_moves_for_the_sore_area():
    a = {"kind": "physio", "limit": True, "limit_text": "درد زانو", "minutes": 20, "days": 7, "time": "08:00"}
    kind, items, gentle = pi.build_exercise(a, "fa")
    assert kind == "physio" and gentle is True and 2 <= len(items) <= 6
    assert items[0]["time"] == "08:00" and all(i["time"] is None for i in items[1:])
    joined = " ".join(i["note"] for i in items)
    assert sedi_copy.t("move.quad_set.name", "fa") in joined or sedi_copy.t("move.straight_leg_raise.name", "fa") in joined
    from backend.app.services.i8 import programmes as pg

    for idx, it in enumerate(items):
        pg._clean_exercise_item(it, idx)
    neck = pi.build_exercise({"kind": "physio", "limit": True, "limit_text": "گردن درد", "minutes": 15}, "en")[1]
    assert any("chin" in i["note"].lower() or "neck" in i["note"].lower() for i in neck)
    # no known sore area: the single-step programme stays
    assert len(pi.build_exercise({"kind": "physio", "minutes": 30, "days": 3, "time": "07:00"}, "fa")[1]) == 1


def test_several_moves_in_one_question_are_all_answered_in_order(monkeypatch):
    monkeypatch.setattr(ml, "_history", lambda db, u: [])
    assert ml.find_moves("پلانک و اسکات و لانج را چطور انجام بدهم") == ["plank", "squat", "lunge"]
    assert ml.find_moves("how do I do a side plank and a plank") == ["side_plank", "plank"]  # the longer name wins its own words
    assert ml.find_moves("سلام") == []


# ---------------------------------------------------------------- R-158 am.3: the body warm-up comes BEFORE the exercises
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_every_programme_opens_with_the_explained_warm_up(lang):
    for a in (
        {"kind": "home", "focus": ["core", "legs"], "minutes": 40, "days": 3, "time": "07:00"},
        {"kind": "home", "focus": ["back"], "minutes": 30, "days": 3, "limit": True, "limit_text": "دیسک کمر", "time": "07:00"},
        {"kind": "physio", "limit": True, "limit_text": "knee pain" if lang == "en" else "درد زانو", "minutes": 20, "days": 7, "time": "08:00"},
    ):
        _k, items, _g = pi.build_exercise(a, lang)
        first = items[0]
        assert first["note"].startswith(sedi_copy.t("programme.move.warm_up", lang)[:12]) or first["minutes"] in (3, 5)
        assert first["time"] == a["time"] and all(i["time"] is None for i in items[1:])
        assert first["activity"] == "stretching" and len(first["note"]) <= 300
        assert items[0] is first and len(items) >= 2  # the warm-up is first, real moves follow


def test_the_warm_up_variants_follow_the_users_limit():
    base = sedi_copy.t("programme.move.warm_up", "en")
    gentle = sedi_copy.t("programme.move.warm_up.gentle", "en")
    assert base != gentle
    plain = pi.build_exercise({"kind": "home", "focus": ["legs"], "minutes": 40, "days": 3, "time": "07:00"}, "en")[1][0]["note"]
    limited = pi.build_exercise({"kind": "home", "focus": ["legs"], "minutes": 40, "days": 3, "limit": True, "limit_text": "knee", "time": "07:00"}, "en")[1][0]["note"]
    assert plain == base and limited == gentle
    physio = pi.build_exercise({"kind": "physio", "limit": True, "limit_text": "neck pain", "minutes": 15}, "en")[1][0]["note"]
    assert physio == sedi_copy.t("programme.move.warm_up.physio", "en")


@pytest.mark.parametrize("text,lang", [
    ("گرم کردن بدن قبل از ورزش چطور است؟", "fa"), ("قبل از تمرین چطور بدنم را گرم کنم", "fa"), ("how should I warm up before working out?", "en"),
    ("what is a good warm-up?", "en"), ("كيف أقوم بالإحماء قبل التمرين؟", "ar"), ("توضیح گرم کردن بدن را بده", "fa"),
])
def test_a_warm_up_question_is_answered_with_why_and_steps(text, lang):
    reply = ml.handle(None, 1, text, lang)
    assert reply == sedi_copy.t("warmup.answer", lang)
    assert len(reply) > 250


@pytest.mark.parametrize("text", ["غذا را گرم کن", "can you warm up my food?", "آب گرم می‌خواهم، چطور گرم کنم؟", "سلام امروز هوا گرم است"])
def test_a_warm_up_word_in_another_meaning_is_left_alone(text):
    assert ml.warmup_reply(text, "fa") is None


def test_strength_how_to_carries_the_warm_up_reminder_and_stretches_do_not():
    plank = ml.answer("plank", "en")
    assert sedi_copy.t("move.warmup.remind", "en") in plank
    assert sedi_copy.t("move.warmup.remind", "en") not in ml.answer("hamstring_stretch", "en")
    assert sedi_copy.t("move.warmup.remind", "en") not in ml.answer("quad_set", "en")  # a rehabilitation move has its own care line


def test_warm_up_moves_are_library_moves_with_their_own_how_to():
    for mid in ("arm_circles", "hip_circles", "torso_twist", "leg_swing", "ankle_circles"):
        assert ml.CATEGORY[mid] == "warmup" and ml.REGION[mid] == "warmup"
        assert mid in ml.find_moves(sedi_copy.t(f"move.{mid}.name", "fa"))
        assert "slow repetitions" in ml.answer(mid, "en") or "slow" in ml.answer(mid, "en")
    home_list = ml.handle(None, 1, "لیست حرکات تمرینی خانگی را بگو", "fa")
    assert sedi_copy.t("move.arm_circles.name", "fa") in home_list  # R-159: the warm-up moves are in the home list
    physio_list = ml.handle(None, 1, "چه حرکت‌های فیزیوتراپی بلدی؟", "fa")
    assert sedi_copy.t("move.arm_circles.name", "fa") not in physio_list


# ---------------------------------------------------------------- Codex round (PR 269 / 270 / 271 comments)
@pytest.mark.parametrize("text,move", [("how do I do push-ups?", "push_up"), ("how to do knee pushups?", "knee_push_up"), ("how do I do sit-ups correctly?", "sit_up"),
                                       ("how do I do squats?", "squat"), ("how do I do planks?", "plank")])
def test_plural_english_names_are_the_same_move(text, move):
    assert move in ml.find_moves(text)


def test_a_technique_question_never_invents_a_pain():
    for text in ("how do I do squats without hurting my knees?", "how do I do push-ups? My shoulder is pain-free"):
        reply = ml.handle(None, 1, text, "en")
        assert reply and "sensitive" not in reply.lower()
    stated = ml.handle(None, 1, "how do I do a plank? my shoulder hurts", "en")
    assert stated and sedi_copy.t("move.area.shoulder", "en") in stated


@pytest.mark.parametrize("text", ["أي تمارين منزلية تعرف؟", "ما هي التمارين المنزلية التي تعرفها؟", "اعرض قائمة تمارين العلاج الطبيعي"])
def test_arabic_list_requests_reach_the_catalog_list(text):
    assert ml.handle(None, 1, text, "ar")


def test_every_library_candidate_is_reachable_when_the_minutes_allow():
    a = {"kind": "home", "focus": ["chest", "legs"], "minutes": 90, "days": 3, "time": "07:00"}
    moves = {i.get("move") for i in pi.build_exercise(a, "en")[1]}  # R-164: the card carries the move id, the text stays short
    assert moves & {"push_up", "knee_push_up", "wall_push_up"}  # a chest move (the session is fixed: 2 stretches + 3 strength moves)
    assert moves & {"squat", "lunge", "chair_squat"}  # and a legs move


def test_the_physio_programme_keeps_the_requested_days_and_the_minutes():
    six = pi.build_exercise({"kind": "physio", "limit": True, "limit_text": "درد زانو", "minutes": 20, "days": 6, "time": "08:00"}, "fa")[1]
    assert all(i["days"] == [6, 7, 1, 2, 3, 4] for i in six)
    daily = pi.build_exercise({"kind": "physio", "limit": True, "limit_text": "درد زانو", "minutes": 20, "days": 7, "time": "08:00"}, "fa")[1]
    assert all(i["days"] == [1, 2, 3, 4, 5, 6, 7] for i in daily)
    two = pi.build_exercise({"kind": "physio", "limit": True, "limit_text": "knee and back pain", "minutes": 10, "days": 7}, "en")[1]
    assert sum(i["minutes"] for i in two) <= 10 + 3  # the warm-up plus one move per region, never more than the minutes allow


def test_an_explicit_search_is_not_swallowed_by_the_open_programme_interview(monkeypatch):
    from backend.app.services.i5 import health_research as hr
    from backend.app.services.i8 import today_chat as tc

    monkeypatch.setenv(hr.FLAG, "1")
    called: list = []
    monkeypatch.setattr(pi, "handle", lambda *a, **k: called.append(1) or "NAME-SLOT")
    out = tc.handle(object(), 1, "search for how to do a plank", "en")
    assert out != "NAME-SLOT" and not called


@pytest.mark.parametrize("text,lang", [("warm-up", "en"), ("گرم‌کردن بدن", "fa"), ("إحماء الجسم", "ar"), ("warm up", "en")])
def test_the_advertised_warm_up_command_is_a_request_on_its_own(text, lang):
    assert ml.handle(None, 1, text, lang) == sedi_copy.t("warmup.answer", lang)
    assert ml.media_targets(None, 1, text) == ["march_in_place", "arm_circles"]


def test_a_long_sentence_with_a_warm_word_and_no_question_is_left_alone():
    assert ml.warmup_reply("امروز بعد از اینکه گرم کردن را تمام کردم رفتم باشگاه و سه ساعت تمرین کردم", "fa") is None
