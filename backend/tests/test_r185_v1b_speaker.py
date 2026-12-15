"""R-185 V1b: speech text preparation, the reader (fake provider, no network), the per-kind cap / voice-session infrastructure, the speak route."""
from __future__ import annotations

import base64
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app import models
from backend.app.services.plans import catalog
from backend.app.services.plans import entitlements as ent
from backend.app.services.voice import listening_round, speech_style, speech_text as st, tts


# ------------------------------------------------------------------------------ speech text
@pytest.mark.parametrize("n,fa", [
    (0, "صفر"), (7, "هفت"), (14, "چهارده"), (20, "بیست"), (25, "بیست و پنج"), (100, "صد"), (118, "صد و هجده"), (400, "چهارصد"),
    (1000, "هزار"), (1500, "هزار و پانصد"), (2026, "دو هزار و بیست و شش"), (9999, "نه هزار و نهصد و نود و نه"),
])
def test_persian_number_words(n, fa):
    assert st.fa_words(n) == fa


@pytest.mark.parametrize("n,en", [(0, "zero"), (13, "thirteen"), (45, "forty-five"), (205, "two hundred and five"), (1200, "one thousand two hundred")])
def test_english_number_words(n, en):
    assert st.en_words(n) == en


def test_arabic_words_only_where_they_are_safe():
    assert st.ar_words(8) == "ثمانية" and st.ar_words(25) == "خمسة وعشرون" and st.ar_words(90) == "تسعون"
    assert st.ar_words(100) is None  # a long Arabic form is not guessed; the digits stay


@pytest.mark.parametrize("text,lang,expected", [
    ("ساعت ۸:۳۰ صبح", "fa", "ساعت هشت و سی دقیقه صبح"),
    ("فردا ساعت 14:15", "fa", "فردا ساعت چهارده و پانزده دقیقه"),
    ("ساعت 8:00 بیا", "fa", "ساعت هشت بیا"),
    ("at 8:30 and 14:05", "en", "at eight thirty and fourteen oh five"),
    ("في 8:30", "ar", "في ثمانية وثلاثون دقيقة"),
    ("هر ۸ ساعت", "fa", "هر هشت ساعت"),
    ("قرص 400 mg", "fa", "قرص چهارصد میلی‌گرم"),
    ("take 5 ml twice", "en", "take five milliliters twice"),
    ("۲۵ دقیقه", "fa", "بیست و پنج دقیقه"),
])
def test_times_numbers_and_units_are_spelled_for_the_language(text, lang, expected):
    assert st.prepare(text, lang) == expected


@pytest.mark.parametrize("text", ["کد 123456 را بگو", "نسبت 3.5 است", "تاریخ 2026/12/11", "12345 نفر"])
def test_long_numbers_decimals_and_dates_are_left_alone(text):
    out = st.prepare(text, "fa")
    for token in ("123456", "3.5", "2026/12/11", "12345"):
        if token in text:
            assert token in out


@pytest.mark.parametrize("text,lang", [
    ("با نسبت 1:10 رقیق کن.", "fa"), ("در نسبت ۱:۲ مخلوط کن", "fa"), ("Dilute at a ratio of 1:10.", "en"), ("Mix 1:5 with water", "en"),
    ("اخلط بنسبة 1:10", "ar"), ("نسبت 2:30 است", "fa"),
])
def test_ratios_are_not_read_as_clock_times(text, lang):
    """Codex P2: a dilution / mixing ratio keeps its numbers and gets no «minutes»."""
    out = st.prepare(text, lang)
    assert "دقیقه" not in out and "دقيقة" not in out
    ratio = [t for t in text.translate(st._DIGITS).split() if ":" in t][0].strip(".")
    assert ratio in out.replace(".", "")  # the colon pair itself is untouched


@pytest.mark.parametrize("text,lang,expected", [
    ("ساعت ۸:۳۰ صبح", "fa", "ساعت هشت و سی دقیقه صبح"),
    ("تا 9:15 صبر کن", "fa", "تا نه و پانزده دقیقه صبر کن"),
    ("8:30 صبح بیا", "fa", "هشت و سی دقیقه صبح بیا"),
    ("نوبت 14:20 است", "fa", "نوبت چهارده و بیست دقیقه است"),
    ("نوبت 08:05 است", "fa", "نوبت هشت و پنج دقیقه است"),
    ("see you at 7:45 pm", "en", "see you at seven forty-five pm"),
    ("الساعة 9:30", "ar", "الساعة تسعة وثلاثون دقيقة"),
])
def test_clock_times_are_still_spoken_in_clock_contexts(text, lang, expected):
    assert st.prepare(text, lang) == expected


def test_markup_links_and_emoji_are_not_read():
    raw = "**سلام** 😊 [این مقاله](https://x.example/a) را ببین https://y.example/b\n- مورد اول\n1. مورد دوم"
    out = st.prepare(raw, "fa")
    assert "*" not in out and "http" not in out and "😊" not in out and "[" not in out and "مقاله" in out and "مورد اول" in out and "مورد دوم" in out


def test_prepare_is_idempotent():
    for lang, text in (("fa", "ساعت ۸:۳۰ و ۴۰۰ mg"), ("en", "at 8:30, 5 ml"), ("ar", "في 8:30")):
        once = st.prepare(text, lang)
        assert st.prepare(once, lang) == once


def test_chunks_are_sentence_aligned_bounded_and_capped():
    text = "جملهٔ اول است. جملهٔ دوم است! جملهٔ سوم؟ " * 3
    parts, cut = st.chunks(text, limit=60)
    assert all(len(p) <= 60 for p in parts) and not cut and " ".join(parts).replace("  ", " ") == " ".join(text.split())
    big, cut2 = st.chunks("این یک جمله است. " * 400)
    assert cut2 and sum(len(p) for p in big) <= st.MAX_CHARS and big
    long_one, _ = st.chunks("کلمه " * 200, limit=100)
    assert all(len(p) <= 100 for p in long_one) and len(long_one) > 1
    assert st.chunks("   ") == ([], False)


# ------------------------------------------------------------------------------ the reader (fake provider)
class _Fake:
    def __init__(self, fail_on=None, empty=False):
        self.calls, self.fail_on, self.empty = [], fail_on, empty
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def with_options(self, **kw):
        self.options = kw
        return self

    def _create(self, **kw):
        self.calls.append(kw)
        if self.fail_on is not None and len(self.calls) == self.fail_on:
            raise RuntimeError("provider down")
        data = b"" if self.empty else base64.b64encode(b"AUDIO" + str(len(self.calls)).encode()).decode()
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(audio=SimpleNamespace(data=data)))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20),
        )


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("SEDI_TTS_FORMAT", "mp3")  # the fake provider returns text bytes: most tests read the mp3 path (the wav default has its own tests)
    for k in ("SEDI_TTS_MODEL", "SEDI_TTS_VOICE"):
        monkeypatch.delenv(k, raising=False)
    tts.clear_cache()
    yield
    tts.clear_cache()


def test_reader_sends_the_prepared_text_with_the_persona_and_returns_audio(monkeypatch):
    monkeypatch.delenv("SEDI_TTS_FORMAT", raising=False)  # the DEFAULT format: wav (R-184 am.5, the app reads the PCM loudness)
    f = _Fake()
    res = tts.synthesize("ساعت ۸:۳۰ قرص را بخور.", "fa", client=f)
    c = f.calls[0]
    assert c["model"] == "gpt-audio-1.5" and c["audio"] == {"voice": "marin", "format": "wav"} and c["modalities"] == ["text", "audio"]
    assert c["messages"][1]["content"] == "ساعت هشت و سی دقیقه قرص را بخور."  # the user turn is the SPOKEN text
    assert "EXACTLY" in c["messages"][0]["content"] and "ق" in c["messages"][0]["content"] and "Sa-di" in c["messages"][0]["content"]
    assert res.audio == b"AUDIO1" and res.mime == "audio/wav" and (res.tokens_in, res.tokens_out) == (10, 20) and not res.cached and f.options["timeout"] == 60


def test_model_voice_and_format_are_configuration_not_code(monkeypatch):
    monkeypatch.setenv("SEDI_TTS_MODEL", "gpt-audio-1.5")
    monkeypatch.setenv("SEDI_TTS_VOICE", "cedar")
    monkeypatch.setenv("SEDI_TTS_FORMAT", "mp3")
    f = _Fake()
    res = tts.synthesize("سلام.", "fa", client=f)
    assert f.calls[0]["model"] == "gpt-audio-1.5" and f.calls[0]["audio"] == {"voice": "cedar", "format": "mp3"} and res.mime == "audio/mpeg"
    for unjoinable in ("opus", "flac", "weird"):  # formats whose chunks cannot be joined safely fall back to the default (wav)
        monkeypatch.setenv("SEDI_TTS_FORMAT", unjoinable)
        assert speech_style.audio_format() == "wav"


def test_long_text_is_read_in_chunks_in_order_and_tokens_add_up():
    f = _Fake()
    res = tts.synthesize("این یک جمله نسبتاً بلند برای آزمون است. " * 30, "fa", client=f)
    assert res.chunks == len(f.calls) > 1 and res.tokens_in == 10 * res.chunks and res.tokens_out == 20 * res.chunks
    assert res.audio.startswith(b"AUDIO") and res.audio.count(b"AUDIO") == res.chunks


def test_same_text_is_served_from_the_short_cache_without_a_second_provider_call():
    f = _Fake()
    a = tts.synthesize("سلام.", "fa", client=f)
    b = tts.synthesize("سلام.", "fa", client=f)
    assert len(f.calls) == 1 and b.cached and b.audio == a.audio
    assert (a.tokens_in, a.tokens_out) == (10, 20) and (b.tokens_in, b.tokens_out) == (0, 0)  # Codex P2: a replay carries no provider usage
    tts.synthesize("سلام.", "en", client=f)  # another language is another clip
    assert len(f.calls) == 2


def _synchronize_readers(monkeypatch, count):
    # Hold the generator until every other caller has joined the same request.
    joined = Barrier(count, timeout=5)

    class ObservedFuture(Future):
        def result(self, timeout=None):
            joined.wait()
            return super().result(timeout)

    generate = tts._generate

    def blocked(*args):
        joined.wait()
        return generate(*args)

    monkeypatch.setattr(tts, "Future", ObservedFuture)
    monkeypatch.setattr(tts, "_generate", blocked)


@pytest.mark.parametrize("language,text,count", [
    ("fa", "سلام، خوشحالم که صحبت می‌کنیم.", 8),
    ("ar", "كيف حالك؟", 3),
    ("en", "This is a longer spoken reply. " * 30, 2),
])
def test_concurrent_replays_generate_each_chunk_and_charge_tokens_once(monkeypatch, language, text, count):
    _synchronize_readers(monkeypatch, count)
    provider = _Fake()

    def read():
        return tts.synthesize(text, language, scope=(11, 42), client=provider)

    with ThreadPoolExecutor(count) as pool:
        jobs = [pool.submit(read) for _ in range(count)]
        results = [job.result(timeout=10) for job in jobs]
    original, = [r for r in results if not r.cached]
    chunks = len(st.chunks(st.prepare(text, language))[0])
    assert len(provider.calls) == original.chunks == chunks
    assert (original.tokens_in, original.tokens_out) == (10 * chunks, 20 * chunks)
    assert all(r.audio == original.audio and r.chunks == chunks for r in results)
    assert all((r.tokens_in, r.tokens_out) == (0, 0) for r in results if r.cached)
    assert read().cached and len(provider.calls) == chunks


@pytest.mark.parametrize("failure", ["provider", "empty", "join"])
def test_shared_failure_wakes_waiter_and_allows_clean_retry(monkeypatch, failure):
    def broken_join(*args):
        raise ValueError("private message")

    provider = _Fake(fail_on=1 if failure == "provider" else None, empty=failure == "empty")
    with monkeypatch.context() as patch, ThreadPoolExecutor(2) as pool:
        _synchronize_readers(patch, 2)
        if failure == "join":
            patch.setattr(tts, "_join", broken_join)
        jobs = [pool.submit(tts.synthesize, "سلام", "fa", scope=(1, 2), client=provider) for _ in range(2)]
        errors = [job.exception(timeout=10) for job in jobs]
    assert len(provider.calls) == 1 and all(isinstance(e, tts.SpeechUnavailable) for e in errors)
    expected = {"provider": "RuntimeError", "empty": "EMPTY_AUDIO", "join": "JOIN_FAILED"}
    assert {str(e) for e in errors} == {expected[failure], "SYNTHESIS_FAILED"}
    assert not tts.synthesize("سلام", "fa", scope=(1, 2), client=_Fake()).cached


def test_wait_timeout_keeps_owner_and_distinct_requests_independent(monkeypatch):
    started, release = Event(), Event()

    class SlowProvider(_Fake):
        def _create(self, **kw):
            started.set()
            assert release.wait(5)
            return super()._create(**kw)

    slow, other = SlowProvider(), _Fake()
    monkeypatch.setattr(tts, "REQUEST_TIMEOUT_S", 0)
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(tts.synthesize, "سلام", "fa", scope=(11, 42), client=slow)
        try:
            assert started.wait(5)
            for _ in range(2):
                with pytest.raises(tts.SpeechUnavailable, match="WAIT_TIMEOUT"):
                    tts.synthesize("سلام", "fa", scope=(11, 42), client=other)
            for scope, text, lang in [
                ((12, 42), "سلام", "fa"), ((11, 43), "سلام", "fa"),
                ((11, 42), "درود", "fa"), ((11, 42), "سلام", "ar"),
            ]:
                assert not tts.synthesize(text, lang, scope=scope, client=other).cached
        finally:
            release.set()
        assert not job.result(timeout=5).cached
    assert tts.synthesize("سلام", "fa", scope=(11, 42), client=other).cached
    assert len(slow.calls) == 1 and len(other.calls) == 4


def test_provider_failure_or_empty_audio_or_no_text_is_speech_unavailable_never_a_crash():
    with pytest.raises(tts.SpeechUnavailable) as e:
        tts.synthesize("سلام. خداحافظ.", "fa", client=_Fake(fail_on=1))
    assert str(e.value) == "RuntimeError"  # only the class name, never text or audio
    with pytest.raises(tts.SpeechUnavailable):
        tts.synthesize("سلام.", "fa", client=_Fake(empty=True))
    with pytest.raises(tts.SpeechUnavailable):
        tts.synthesize("  😊  ", "fa", client=_Fake())


def _wav(seconds, rate=8000):
    import io
    import wave

    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds))
    return b.getvalue()


def test_wav_chunks_are_rewrapped_into_one_valid_file(monkeypatch):
    """Codex P2: two complete WAV files are not a longer WAV when concatenated; the frames are joined under one header."""
    import io
    import wave

    monkeypatch.setenv("SEDI_TTS_FORMAT", "wav")
    a, b = _wav(1), _wav(2)
    joined = tts._join("wav", [a, b])
    with wave.open(io.BytesIO(joined), "rb") as r:
        assert r.getnframes() == 8000 * 3 and r.getframerate() == 8000
    assert tts._join("wav", [a]) == a and tts._join("mp3", [b"x", b"y"]) == b"xy"
    with pytest.raises(ValueError):
        tts._join("wav", [a, _wav(1, rate=16000)])  # different parameters cannot be joined
    with pytest.raises(ValueError):
        tts._join("flac", [b"x", b"y"])
    f = _Fake()
    f._create_orig = f._create
    f.chat.completions.create = lambda **kw: SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(audio=SimpleNamespace(data=base64.b64encode(_wav(1)).decode())))],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))
    res = tts.synthesize("این یک جمله نسبتاً بلند برای آزمون است. " * 30, "fa", client=f)
    with wave.open(io.BytesIO(res.audio), "rb") as r:
        assert r.getnframes() == 8000 * res.chunks  # every chunk is in the single file


@pytest.mark.parametrize("text,lang,expected", [
    ("Keep glucose >70 mg/dL.", "en", "Keep glucose greater than seventy milligrams per deciliter."),
    ("Pressure <120 and ≥90", "en", "Pressure less than one hundred and twenty and at least ninety"),
    ("قند >۷۰ باشد", "fa", "قند بیشتر از هفتاد باشد"),
    ("فشار <۱۲۰ و ≤۹۰", "fa", "فشار کمتر از صد و بیست و حداکثر نود"),
    ("حدود ~۳۰ دقیقه", "fa", "حدود حدود سی دقیقه"),
    ("۵٪ و 5% از آب", "fa", "پنج درصد و پنج درصد از آب"),
    ("take about ~5 ml", "en", "take about about five milliliters"),
    ("غذا ≥ 2 بار", "fa", "غذا حداقل دو بار"),
])
def test_comparison_signs_approximations_and_percent_keep_their_meaning(text, lang, expected):
    """Codex P1 (health text): a threshold such as «>70» must never become «70»."""
    assert st.prepare(text, lang) == expected


def test_only_real_formatting_is_removed_not_meaning():
    raw = "# عنوان\n> نقل قول\n**مهم**: `کد` ~~حذف~~ و عدد #1 و a_b"
    out = st.prepare(raw, "fa")
    assert "عنوان" in out and "نقل قول" in out and "مهم" in out and "کد" in out and "*" not in out and "`" not in out and "~~" not in out
    assert "#1" in out or "# 1" in out or "یک" in out  # a hash inside text is not a heading marker
    assert "a_b" in out  # a single underscore inside a word stays


def test_listening_round_writes_the_standard_sentences_and_a_report(tmp_path):
    rep = listening_round.run(str(tmp_path), "t1", client=_Fake())
    assert len(rep["items"]) == len(listening_round.SENTENCES) and all("error" not in i for i in rep["items"])
    assert (tmp_path / "report_t1.json").exists() and len(list(tmp_path.glob("*.mp3"))) == len(listening_round.SENTENCES)


# ------------------------------------------------------------------------------ per-kind cap + voice-session infrastructure (R-186 am.2)
@pytest.fixture()
def pdb(monkeypatch):
    monkeypatch.setenv("SEDI_USAGE_METERING_ENABLED", "1")
    monkeypatch.setenv("SEDI_ENTITLEMENT_ENFORCE_ENABLED", "1")
    eng = create_engine("sqlite://")
    models.UsageLedger.__table__.create(eng)
    models.PlanSubscription.__table__.create(eng)
    s = sessionmaker(bind=eng)()
    yield s
    s.close()
    catalog.load.cache_clear()


def _plans_file(tmp_path, monkeypatch, caps):
    import yaml

    base = yaml.safe_load(open(catalog.Path(catalog.__file__).with_name("plans.yaml"), encoding="utf-8"))
    base["kind_daily_caps"] = {"voice_assistant": caps}
    f = tmp_path / "plans.yaml"
    f.write_text(yaml.safe_dump(base, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("SEDI_PLANS_FILE", str(f))
    catalog.load.cache_clear()


def test_shipped_config_has_no_voice_cap_and_a_fifteen_minute_conversation_window():
    catalog.load.cache_clear()
    for plan in ("free", "plus", "pro"):
        assert catalog.kind_daily_cap(plan, "voice_assistant") is None
    assert catalog.capped_kinds("free") == [] and catalog.session_window_min("voice_assistant") == 15
    assert catalog.session_window_min("doc_analysis") is None and catalog.kind_daily_cap("free", "doc_analysis") is None


def test_without_a_cap_voice_is_never_refused_but_still_shares_the_pool_as_before(pdb):
    catalog.load.cache_clear()
    for _ in range(10):
        assert ent.check(pdb, 1, "voice_assistant").allowed
        ent.record(pdb, 1, "voice_assistant", model="gpt-audio", tokens_in=5, tokens_out=9)
    assert pdb.query(models.UsageLedger).filter_by(kind="voice_assistant").count() == 10  # every reply is recorded even though replies in a conversation weigh 0


def test_replies_less_than_fifteen_minutes_apart_are_one_conversation_counted_once(pdb):
    catalog.load.cache_clear()
    t0 = datetime(2026, 12, 11, 9, 0, 0)
    ent.record(pdb, 1, "voice_assistant", now_utc=t0)
    ent.record(pdb, 1, "voice_assistant", now_utc=t0 + timedelta(minutes=10))  # continues
    ent.record(pdb, 1, "voice_assistant", now_utc=t0 + timedelta(minutes=24))  # still within 15 min of the previous reply
    assert ent.used_today(pdb, 1, ent.tehran_day(t0), only_kind="voice_assistant") == 1
    ent.record(pdb, 1, "voice_assistant", now_utc=t0 + timedelta(minutes=60))  # a new conversation
    assert ent.used_today(pdb, 1, ent.tehran_day(t0), only_kind="voice_assistant") == 2
    rows = pdb.query(models.UsageLedger).order_by(models.UsageLedger.id).all()
    assert [r.weight for r in rows] == [1, 0, 0, 1] and all(r.kind == "voice_assistant" for r in rows)


def test_session_accounting_is_separate_per_user_and_kind(pdb):
    start = datetime(2026, 12, 12, 9)
    for user_id, kind in [(1, "voice_assistant"), (2, "voice_assistant"), (1, "doc_analysis")]:
        for _ in range(2):
            assert ent.record(pdb, user_id, kind, now_utc=start)
        expected = 1 if kind == "voice_assistant" else 2
        assert ent.used_today(pdb, user_id, ent.tehran_day(start), only_kind=kind) == expected


def _assert_concurrent_session_accounting(engine, user_id):
    """Each worker has its own transaction, as on separate API requests."""
    sessions = sessionmaker(bind=engine)
    start = datetime(2026, 12, 12, 9)
    count = 8
    with ThreadPoolExecutor(count) as pool:
        # A continuation extends the window. Exactly 15 minutes of inactivity starts a new one.
        for minutes, expected in [(0, 1), (10, 1), (24, 1), (39, 2)]:
            ready = Barrier(count, timeout=10)
            now = start + timedelta(minutes=minutes)

            def write(index):
                with sessions() as session:
                    session.connection()
                    ready.wait()
                    return ent.record(session, user_id, "voice_assistant", now_utc=now,
                                      tokens_in=10 if index == 0 else 0, tokens_out=20 if index == 0 else 0)

            assert list(pool.map(write, range(count))) == [True] * count
            with sessions() as session:
                rows = session.query(models.UsageLedger).filter_by(
                    user_id=user_id, kind="voice_assistant", created_at=now,
                ).all()
                assert len(rows) == count
                assert sum(r.tokens_in for r in rows) == 10 and sum(r.tokens_out for r in rows) == 20
                assert ent.used_today(session, user_id, ent.tehran_day(now), only_kind="voice_assistant") == expected


def test_concurrent_voice_accounting_sqlite(tmp_path, monkeypatch):
    monkeypatch.setenv("SEDI_USAGE_METERING_ENABLED", "1")
    engine = create_engine("sqlite:///" + (tmp_path / "voice.sqlite").as_posix())
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        models.UsageLedger.__table__.create(engine)
        _assert_concurrent_session_accounting(engine, 1)
    finally:
        engine.dispose()


def test_concurrent_voice_accounting_postgres(db, monkeypatch):
    monkeypatch.setenv("SEDI_USAGE_METERING_ENABLED", "1")
    engine = db.get_bind().engine
    if engine.dialect.name != "postgresql":
        pytest.skip("Requires the PostgreSQL test service")
    # The db fixture's outer transaction is invisible to the workers. Use a committed
    # test user in the same ephemeral test database, cleaned up by the session fixture.
    with sessionmaker(bind=engine, expire_on_commit=False)() as setup:
        user = models.User(name="Voice session test", secret_key="test")
        setup.add(user)
        setup.commit()
        user_id = user.id
    _assert_concurrent_session_accounting(engine, user_id)


def test_a_configured_cap_limits_conversations_not_replies_and_leaves_the_shared_pool(pdb, tmp_path, monkeypatch):
    _plans_file(tmp_path, monkeypatch, {"free": 2, "plus": None, "pro": None})
    day = datetime(2026, 12, 11, 9, 0, 0)
    for i in range(2):  # two separate conversations
        assert ent.check(pdb, 1, "voice_assistant", now_utc=day + timedelta(hours=i * 2)).allowed
        ent.record(pdb, 1, "voice_assistant", now_utc=day + timedelta(hours=i * 2))
    d = ent.check(pdb, 1, "voice_assistant", now_utc=day + timedelta(hours=6))
    assert not d.allowed and d.reason == "limit_reached" and (d.limit, d.used, d.remaining) == (2, 2, 0)
    cont = ent.check(pdb, 1, "voice_assistant", now_utc=day + timedelta(hours=2, minutes=5))  # inside the second conversation
    assert cont.allowed and cont.weight == 0
    # the capped kind no longer eats the shared pool: free pool is 3, two voice conversations leave all 3 for other heavy tasks
    assert ent.used_today(pdb, 1, ent.tehran_day(day), exclude_kinds=catalog.capped_kinds("free")) == 0
    assert ent.check(pdb, 1, "doc_analysis", now_utc=day + timedelta(hours=6)).allowed


def test_a_plan_without_a_cap_is_not_limited_by_another_plans_cap(pdb, tmp_path, monkeypatch):
    _plans_file(tmp_path, monkeypatch, {"free": 1, "plus": None, "pro": None})
    pdb.add(models.PlanSubscription(user_id=7, plan="plus", status="active", period_end=datetime.utcnow() + timedelta(days=5)))
    pdb.commit()
    for h in range(4):
        assert ent.check(pdb, 7, "voice_assistant", now_utc=datetime(2026, 12, 11, 8 + h * 3, 0, 0)).allowed
        ent.record(pdb, 7, "voice_assistant", now_utc=datetime(2026, 12, 11, 8 + h * 3, 0, 0))


# ------------------------------------------------------------------------------ the route (database fixtures: runs in CI)
def _auth(uid):
    from backend.app.core.security import create_access_token

    return {"Authorization": f"Bearer {create_access_token({'user_id': uid})}"}


def _turn(db, uid, reply="سلام، ساعت ۸:۳۰ قرص را بخور."):
    from backend.app.services.i7.governed_raw import try_durable_raw_write
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _seed_consent

    _seed_consent(db, uid)
    res = try_durable_raw_write(db, user_id=uid, user_message="چطوری", sedi_response=reply, language="fa", actor_user_id=uid)
    assert res.durable and res.memory is not None
    return res.memory.id


def test_speak_route_is_off_by_default(client, db, monkeypatch):
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _user

    monkeypatch.delenv("SEDI_VOICE_SPEAK_ENABLED", raising=False)
    u = _user(db, "+17770185001", tz="Asia/Tehran")
    assert client.post("/voice/speak", json={"turn_id": 1}, headers=_auth(u.id)).status_code == 404


def test_speak_route_refuses_turns_the_history_would_not_show(client, db, monkeypatch):
    """Codex P1: a turn made ineligible (stale / non-final reply) is never read aloud."""
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _user

    monkeypatch.setenv("SEDI_VOICE_SPEAK_ENABLED", "true")
    u = _user(db, "+17770185004", tz="Asia/Tehran")
    tid = _turn(db, u.id)
    row = db.query(models.Memory).filter(models.Memory.id == tid).first()
    row.durable_write = False
    row.retain_until = datetime.utcnow() - timedelta(days=1)
    db.commit()
    monkeypatch.setattr(tts, "synthesize", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not be called")))
    assert client.post("/voice/speak", json={"turn_id": tid}, headers=_auth(u.id)).status_code == 404


def test_speak_route_needs_memory_read_consent(client, db, monkeypatch):
    """Codex P1 (round 3): after the user withdraws memory consent a stored reply is not sent to the speech provider."""
    from backend.app.routers import voice as voice_router
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _user

    monkeypatch.setenv("SEDI_VOICE_SPEAK_ENABLED", "true")
    u = _user(db, "+17770185005", tz="Asia/Tehran")
    tid = _turn(db, u.id)
    monkeypatch.setattr(voice_router, "has_permission", lambda db_, uid, perm: False)
    monkeypatch.setattr(tts, "synthesize", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not be called")))
    r = client.post("/voice/speak", json={"turn_id": tid}, headers=_auth(u.id))
    assert r.status_code == 403 and r.json()["detail"] == "MEMORY_READ_NOT_GRANTED"


def test_speak_route_reads_the_callers_own_reply_and_fails_open(client, db, monkeypatch):
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _seed_consent, _user

    monkeypatch.setenv("SEDI_VOICE_SPEAK_ENABLED", "true")
    a = _user(db, "+17770185002", tz="Asia/Tehran")
    b = _user(db, "+17770185003", tz="Asia/Tehran")
    _seed_consent(db, b.id)  # reach the ownership check instead of failing the consent check
    tid = _turn(db, a.id)
    seen = {}

    def fake(text, lang, *, scope):
        seen["scope"] = scope
        seen["text"], seen["lang"] = text, lang
        return tts.SpeechResult(b"AUDIOBYTES", "audio/mpeg", "gpt-audio", "marin", "mp3", 1, False, 11, 22)

    monkeypatch.setattr(tts, "synthesize", fake)
    ok = client.post("/voice/speak", json={"turn_id": tid}, headers=_auth(a.id))
    assert seen["scope"] == (a.id, tid)
    assert ok.status_code == 200 and ok.content == b"AUDIOBYTES" and ok.headers["content-type"].startswith("audio/mpeg")
    assert ok.headers["cache-control"] == "no-store" and seen["lang"] == "fa" and "قرص" in seen["text"]
    assert client.post("/voice/speak", json={"turn_id": tid}, headers=_auth(b.id)).status_code == 404  # someone else's turn
    assert client.post("/voice/speak", json={"turn_id": 99999999}, headers=_auth(a.id)).status_code == 404
    assert client.post("/voice/speak", json={"turn_id": tid, "text": "free text"}, headers=_auth(a.id)).status_code == 422  # never free text
    assert client.post("/voice/speak", json={"turn_id": tid}).status_code in (401, 403)

    def boom(text, lang, *, scope):
        raise tts.SpeechUnavailable("RuntimeError")

    monkeypatch.setattr(tts, "synthesize", boom)
    assert client.post("/voice/speak", json={"turn_id": tid}, headers=_auth(a.id)).status_code == 503


def test_speak_route_replay_records_usage_once_and_rechecks_consent(client, db, monkeypatch):
    from backend.app.routers import voice
    from backend.tests.test_i5_i8_lifestyle_weekly_nutrition_exercise import _user

    monkeypatch.setenv("SEDI_VOICE_SPEAK_ENABLED", "true")
    monkeypatch.setenv("SEDI_USAGE_METERING_ENABLED", "1")
    provider = _Fake()
    monkeypatch.setattr(tts, "_default_client", lambda: provider)
    user = _user(db, "+17770185006", tz="Asia/Tehran")
    tid = _turn(db, user.id)
    headers = _auth(user.id)

    def request():
        return client.post("/voice/speak", json={"turn_id": tid}, headers=headers)

    first, replay = request(), request()
    assert first.status_code == replay.status_code == 200 and first.content == replay.content
    monkeypatch.setattr(voice, "has_permission", lambda *args: False)
    assert request().status_code == 403
    assert len(provider.calls) == 1
    rows = db.query(models.UsageLedger).filter_by(user_id=user.id, kind="voice_assistant").all()
    assert sorted((row.tokens_in, row.tokens_out) for row in rows) == [(0, 0), (10, 20)]


def test_profile_usage_view_leaves_capped_kinds_out_of_the_shared_pool(pdb, tmp_path, monkeypatch):
    """Codex P2 (round 3): the displayed shared allowance matches what check() enforces; the capped kind is reported on its own."""
    _plans_file(tmp_path, monkeypatch, {"free": 2, "plus": None, "pro": None})
    # Anchored on today's Tehran day (the old "now - 500 min" fell on yesterday after Tehran midnight: a time-dependent red).
    from datetime import timezone
    from zoneinfo import ZoneInfo

    day_start_utc = (
        datetime.combine(ent.tehran_day(), datetime.min.time(), tzinfo=ZoneInfo("Asia/Tehran")).astimezone(timezone.utc).replace(tzinfo=None)
    )
    for i in range(3):  # three SEPARATE voice conversations (hours apart) under a cap of 2 would have emptied the shared pool of 3
        ent.record(pdb, 1, "voice_assistant", now_utc=day_start_utc + timedelta(minutes=30 + i * 100))
    view = ent.usage_view(pdb, 1, "fa")
    assert view["used_today"] == 0 and view["remaining_today"] == 3
    assert view["kind_usage"]["voice_assistant"]["limit"] == 2 and view["kind_usage"]["voice_assistant"]["used"] >= 1
    monkeypatch.delenv("SEDI_PLANS_FILE")
    catalog.load.cache_clear()
    assert ent.usage_view(pdb, 1, "fa")["kind_usage"] == {}  # with the shipped config (no cap) nothing is reported


def test_wav_default_joins_chunks_into_one_valid_file(monkeypatch):
    import io
    import wave

    monkeypatch.delenv("SEDI_TTS_FORMAT", raising=False)

    def one_wav(n):
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x01\x00" * n)
        return out.getvalue()

    class _WavFake(_Fake):
        def _create(self, **kw):
            self.calls.append(kw)
            data = base64.b64encode(one_wav(100 * len(self.calls))).decode()
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(audio=SimpleNamespace(data=data)))],
                                   usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20))

    f = _WavFake()
    res = tts.synthesize("این یک جمله نسبتاً بلند برای آزمون است. " * 30, "fa", client=f)
    assert res.fmt == "wav" and res.mime == "audio/wav" and res.chunks > 1
    with wave.open(io.BytesIO(res.audio), "rb") as r:
        assert (r.getnchannels(), r.getsampwidth(), r.getframerate()) == (1, 2, 24000)
        assert r.getnframes() == sum(100 * (i + 1) for i in range(res.chunks))


def test_style_v2_keeps_the_persian_accent_rules_and_the_cache_key_changes_with_the_version():
    """R-184 am.7: the Persian instruction names the Persian phonology and stress, never Arabic reading; a new style version never serves old audio."""
    from backend.app.services.voice import speech_style as style

    assert style.STYLE_VERSION != "v1"
    fa = style.instruction("fa")
    assert "NO foreign accent" in fa and "last syllable" in fa and "Never read Persian as Arabic" in fa
    assert "Sa-di" in fa and "EXACTLY as written" in fa
