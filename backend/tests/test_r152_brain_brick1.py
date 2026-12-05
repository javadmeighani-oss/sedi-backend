"""R-152 brick 1 (D-711): cross-turn guards, the explicit style command -> preferences.response_length, the night note and the persona rules.

The matrix replays the real pilot chat (user «داود», 2026-12-05 night): the same safety block five times, three «answer briefly» requests,
«call your doctor today» at 23:44, apology loops.
"""
from __future__ import annotations

import pytest

from backend.app.services.intelligence import style_preference as sp
from backend.app.services.intelligence.grounding_guard import cap_brief, strip_over_apology, strip_repeated_advice

# ---- the replayed assistant replies of the pilot chat (shortened to the sentences that repeated) ----
R1 = "چون درد ادامه دارد، امروز برای ارزیابی با پزشکی که پیگیرت است تماس بگیر؛ داروها را طبق نسخه مصرف کن و خودسرانه عوض نکن. اگر درد شدید شد یا با ضعف تازه، غش یا تنگی نفس همراه شد، فوراً اورژانس."
R2 = "اگر درد شدید نیست، امشب داروها را طبق نسخه مصرف کن و صبح با پزشکت تماس بگیر. اگر ناگهان بدتر شد یا ضعف تازه، غش یا تنگی نفس پیدا کردی، با اورژانس تماس بگیر."
NEW = "امشب داروها را فقط طبق نسخه مصرف کن و خودسرانه مسکن یا داروی تازه اضافه نکن. اگر درد شدیدتر شد یا با ضعف تازه، غش یا تنگی نفس همراه شد، فوراً کمک اورژانسی بگیر. درد الان از صفر تا ۱۰ چند است؟"


def test_repeated_safety_block_is_not_restated_but_the_question_stays():
    out = strip_repeated_advice(NEW, [R1, R2], user_message="ن", language="fa")
    assert "فوراً کمک اورژانسی بگیر" not in out
    assert "داروی تازه اضافه نکن" not in out
    assert "چند است؟" in out  # the question is new content


def test_a_different_piece_of_advice_is_kept():
    fresh = "برای فتق، وعده‌های کوچک و کم‌چرب بخور و تا سه ساعت بعد از غذا دراز نکش."
    assert strip_repeated_advice(fresh, [R1, R2], "ن", "fa").strip() == fresh


def test_escalation_in_the_new_message_keeps_the_warning():
    out = strip_repeated_advice(NEW, [R1, R2], user_message="الان ناگهان بدتر شد و نفسم تنگ شد", language="fa")
    assert "کمک اورژانسی بگیر" in out


def test_nothing_previous_nothing_changed_and_never_empty():
    assert strip_repeated_advice(NEW, [], "ن", "fa") == NEW.strip()
    only_repeat = "اگر ناگهان بدتر شد یا ضعف تازه، غش یا تنگی نفس پیدا کردی، با اورژانس تماس بگیر."
    assert strip_repeated_advice(only_repeat, [R2], "ن", "fa").strip() != ""


@pytest.mark.parametrize(
    "prev,reply,gone",
    [
        ([], "حق داری، داود؛ چند بار همان هشدارها را تکرار کردم و جواب‌هایم خشک شد. از این به بعد فقط به حرف تازه‌ات پاسخ می‌دهم.", "تکرار کردم"),
        (["ببخش که نامناسب گفتم. صبح با پزشک تماس بگیر."], "حق داری؛ باز هم سؤال پرسیدیم. امشب لازم نیست همه‌چیز را به درد ربط بدهیم.", "حق داری"),
        (["Sorry about that. Rest well."], "You are right, sorry again. Let us talk about something else.", "sorry"),
        ([], "طعنه‌ات به‌جا بود، داود؛ چند بار ازت سؤال پرسیدم. برای امشب غذای کم‌چرب بخور.", "چند بار ازت"),
    ],
)
def test_apology_loop_and_self_blame_are_removed_content_stays(prev, reply, gone):
    out = strip_over_apology(reply, prev, "fa" if any("؀" <= ch <= "ۿ" for ch in reply) else "en")
    assert gone.lower() not in out.lower()
    assert out.strip()
    assert ("حرف تازه" in out) or ("something else" in out) or ("لازم نیست" in out) or ("کم‌چرب" in out)


def test_first_short_apology_is_allowed_once():
    out = strip_over_apology("ببخش که دیر پاسخ دادم. صبح با پزشک تماس بگیر.", [], "fa")
    assert "ببخش" in out and "صبح" in out


def test_cap_brief_keeps_sentences_whole_the_question_and_the_emergency_line():
    long = ("جمله یک است و درباره غذا. جمله دو است و درباره خواب. جمله سه است و درباره قدم زدن. جمله چهار است و درباره آب. "
            "جمله پنج است و درباره استراحت. اگر بدتر شد به اورژانس برو. الان حالت چطور است؟" + " پر" * 120)
    out = cap_brief(long)
    assert "جمله سه" in out and "جمله چهار" not in out
    assert "اورژانس" in out and out.rstrip().endswith("است؟") or "چطور است؟" in out
    short = "جواب کوتاه است."
    assert cap_brief(short) == short


# ---- explicit style command -> preferences.response_length ----
@pytest.mark.parametrize(
    "msg,expected",
    [
        ("کوتاه جواب بده", "brief"),
        ("میشه جواب کوتاه بدی", "brief"),
        ("مختصر بگو", "brief"),
        ("کوتاه‌تر بنویس", "brief"),
        ("keep it short", "brief"),
        ("please answer briefly", "brief"),
        ("be concise", "brief"),
        ("أجب باختصار", "brief"),
        ("مفصل توضیح بده", "detailed"),
        ("explain in detail", "detailed"),
        ("اشرح بالتفصيل", "detailed"),
    ],
)
def test_style_command_detected(msg, expected):
    assert sp.detect_style_command(msg) == expected


@pytest.mark.parametrize(
    "msg",
    [
        "درد کوتاه‌مدت دارم، بگو چیکار کنم و چه بخورم تا بهتر بشم",
        "سلام",
        "I am full after lunch",
        "the short story of my illness began last year when I felt pain in my back",
        "غذای کامل می‌خواهم",
        "",
    ],
)
def test_topic_sentences_are_not_style_commands(msg):
    assert sp.detect_style_command(msg) is None


def test_capture_writes_the_existing_key_and_returns_value(monkeypatch):
    written = {}

    def fake_write(db, uid, domain, key, value, **kw):
        written.update(domain=domain, key=key, value=value, uid=uid)

    monkeypatch.setattr("backend.app.services.i6.memory_writes.write_fact", fake_write)
    assert sp.capture_style_command(object(), 7, "کوتاه جواب بده") == "brief"
    assert written == {"domain": "preferences", "key": "response_length", "value": "brief", "uid": 7}
    assert sp.capture_style_command(object(), 7, "سلام") is None


def test_capture_still_applies_when_storing_is_not_allowed(monkeypatch):
    class _Db:
        def rollback(self):
            pass

    def boom(*a, **k):
        raise RuntimeError("no consent")

    monkeypatch.setattr("backend.app.services.i6.memory_writes.write_fact", boom)
    assert sp.capture_style_command(_Db(), 7, "keep it short") == "brief"


def test_read_stored_value(monkeypatch):
    class Row:
        key = "response_length"
        value_json = '"detailed"'

    monkeypatch.setattr("backend.app.services.i6.memory_writes.list_facts_readonly_or_empty", lambda db, uid, domain=None: [Row()])
    assert sp.read_stored_response_length(object(), 7) == "detailed"
    monkeypatch.setattr("backend.app.services.i6.memory_writes.list_facts_readonly_or_empty", lambda db, uid, domain=None: [])
    assert sp.read_stored_response_length(object(), 7) is None
    assert sp.read_stored_response_length(None, 7) is None


# ---- night note + persona rules ----
@pytest.mark.parametrize("lang", ["fa", "en", "ar"])
def test_night_hint_forbids_call_your_doctor_today_only_at_night(lang):
    from datetime import datetime

    from backend.app.services.intelligence.time_context import format_time_hint

    night = format_time_hint(datetime(2026, 12, 5, 23, 44), lang)
    day = format_time_hint(datetime(2026, 12, 5, 10, 0), lang)
    marker = {"fa": "مطب‌ها بسته‌اند", "en": "clinics are closed", "ar": "العيادات مغلقة"}[lang]
    assert marker in night
    assert marker not in day


@pytest.mark.parametrize("lang,marker", [("fa", "دوباره نگو"), ("en", "Never restate a warning"), ])
def test_persona_carries_the_new_rules(lang, marker):
    from backend.app.core.conversation.persona_policy_v1 import PersonaPolicyV1

    block = PersonaPolicyV1.relationship_guidance_block("general", lang)
    assert marker in block


# ---- Codex round 1 on PR 262 ----
def test_a_correction_is_not_a_repetition_polarity_and_numbers():
    prev = ["You can take ibuprofen for your pain."]
    out = strip_repeated_advice("Do not take ibuprofen for your pain. Try a warm compress instead.", prev, "I have a stomach ulcer", "en")
    assert "Do not take ibuprofen" in out and "warm compress" in out
    prev2 = ["Take the tablet twice a day after meals with water."]
    out2 = strip_repeated_advice("Take the tablet three times a day after meals with water.", prev2, "ok", "en")
    assert "three times" in out2
    prev3 = ["داروها را روزی دو بار بعد از غذا با آب مصرف کن."]
    out3 = strip_repeated_advice("داروها را روزی ۳ بار بعد از غذا با آب مصرف کن.", prev3, "باشه", "fa")
    assert "۳ بار" in out3


def test_apology_clause_removed_but_the_instruction_beside_it_stays():
    out = strip_over_apology("Sorry you feel dizzy, sit down and avoid driving. Are you alone?", ["Sorry about that."], "en")
    assert "sit down and avoid driving" in out and "Are you alone?" in out
    assert "Sorry" not in out
    fa = strip_over_apology("ببخش که سرگیجه داری، بنشین و رانندگی نکن. تنها هستی؟", ["ببخش که دیر شد."], "fa")
    assert "بنشین و رانندگی نکن" in fa and "تنها هستی؟" in fa and "ببخش" not in fa


@pytest.mark.parametrize(
    "msg",
    ["Do not keep it short", "Don't answer in detail", "کوتاه جواب نده", "نمی‌خوام کوتاه جواب بدی", "لا تجب باختصار"],
)
def test_negated_style_commands_are_not_stored(msg):
    assert sp.detect_style_command(msg) is None
