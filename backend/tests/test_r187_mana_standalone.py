"""Offline test doubles for the optional Persian runtime. No weights or user records."""
import ast
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest

from backend.app.services.voice import local_reader, mana_audio, mana_phonemes as ph, mana_trial


def test_runtime_is_not_an_import_of_the_listening_workbench():
    for path in Path(mana_trial.__file__).parent.glob("mana_*.py"):
        text = path.read_text("utf8")
        assert "_working_notes" not in text and "sys.path" not in text
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.ImportFrom):
                assert node.module not in {"trial", "panel", "past", "audition", "measure"}


def test_missing_files_do_not_start_runtime(tmp_path):
    engine = mana_trial.ManaTrial.from_local(tmp_path, tmp_path)
    assert not engine.ready() and engine.file_status() == "missing_or_invalid"
    assert engine.normalize("قرار ما ۲۳ مهر است.", "fa") == "قرار ما بیست و سوم مهر است."


@pytest.mark.parametrize(("text", "spoken"), [
    ("حتماً.", "حتمن."),
    ("حتمًا.", "حتمن."),
    ("لطفاً بعداً دوباره صحبت کن.", "لطفن بعدن دوباره صحبت کن."),
    ("واقعاً درست است.", "واقعن درست است."),
    ("نیمه‌حتماً", "نیمه‌حتماً"),
    ("مدتاً نامشخص است.", "مدتاً نامشخص است."),
])
def test_common_persian_adverb_tanwin_is_only_a_speech_cue(tmp_path, text, spoken):
    engine = mana_trial.ManaTrial.from_local(tmp_path, tmp_path)
    assert engine.normalize(text, "fa") == spoken
    assert engine.normalize(spoken, "fa") == spoken
    assert engine.normalize(text, "ar") == text


def test_both_readers_use_one_phonemizer(monkeypatch):
    factory = Mock(return_value=lambda text: "ph-" + text)
    monkeypatch.setattr(local_reader, "_Espeak", factory)
    monkeypatch.setattr(local_reader, "_phoneme_engine", None)
    a = local_reader.LocalFaReader(session=True, config={})
    a._load()
    with ThreadPoolExecutor(max_workers=4) as pool:
        calls = [pool.submit(fn, "سلام") for fn in (local_reader.shared_phonemes, a._phonemize)*5]
        assert all(job.result(timeout=3) == "ph-سلام" for job in calls)
    factory.assert_called_once_with()


@pytest.mark.parametrize("text,raw,base", [
    ("منبع اول.", "m/nb/ye1@e @/vv/l", "mˈanbaʔ ˈavval."),
    ("منبع دوم.", "m/nb/@ dovvom", "mˈanbaʔ dovvˈom."),
    ("منبع آب.", "m/nb/ye1@e @ab", "mˈanbaʔ ˈɑb."),
])
def test_ezafe_stays_after_final_consonant(text, raw, base):
    _, guide, _ = ph.prepare(text, raw, lambda _: base)
    assert ph.bare(guide).startswith(", manbaʔe ")


@pytest.mark.parametrize("text,raw,base,word,expected", [
    ("خدا را شکر، همه سالم رسیدند.", "xoda ra $okr h/meye1 salem r/sid/nd",
     "xˈodɑ rɑ ʃˈokr, hˈameː sˈɑlem rˈasidˌand.", "همه", "hame"),
    ("امروز همه سالم برگشتند؟", "@emruz h/meye1 salem b/rg/$t/nd",
     "ʔemrˈuz hˈameː sˈɑlem barɡˈaʃtand?", "همه", "hame"),
    ("همه آماده بودند.", "h/meye1 @amade bud/nd",
     "hˈameː ʔˈɑmˈɑdeː bˈuːdand.", "همه", "hame"),
    ("همه خسته می‌آمدند.", "h/meye1 x/ste miam/d/nd",
     "hˈameː xaste miɑmdand.", "همه", "hame"),
    ("امیدوارم همه سالم بمانند.", "@omidvar/m h/meye1 salem beman/nd",
     "ʔomidvɑram hˈameː sˈɑlem bemɑnand.", "همه", "hame"),
    ("با همه دوستان صحبت کردم.", "ba h/meye1 dostan sohb/t k/rd/m",
     "bɑ hˈameː dˈostɑn sˈohbat kˈardam.", "همه", "hameje"),
    ("همه سالم‌ها برگشتند.", "h/meye1 salemha b/rg/$t/nd",
     "hˈameː sˈɑlemhɑ barɡˈaʃtand.", "همه", "hameje"),
    ("با همه سالم برگشتند.", "ba h/meye1 salem b/rg/$t/nd",
     "bɑ hˈameː sˈɑlem barɡˈaʃtand.", "همه", "hameje"),
    ("همه خوب می‌دانند.", "h/meye1 xub midan/nd",
     "hˈameː xub midɑnand.", "همه", "hameje"),
    ("همه، یک لحظه صبر کنید.", "h/meye1 yek l/hze s/br konid",
     "hˈameː, jˈek lˈahzeː sˈabr kˈonid.", "همه", "hame,"),
    ("خانه، سالم ماند.", "xaneye1 salem mand", "xˈɑneː, sˈɑlem mˈɑnd.", "خانه", "xɑne,"),
    ("همه‌ی بچه‌ها رسیدند.", "h/meye1 b/cceha r/sid/nd",
     "hˈameːjˈeː batʃtʃˈeːhɑ rˈasidˌand.", "همه‌ی", "hameje"),
])
def test_context_changes_only_false_ezafe(text, raw, base, word, expected):
    _, guide, actions = ph.prepare(text, raw, lambda _: base)
    phone = guide.removeprefix(", ").split()[ph.words(text).index(word)]
    assert ph.bare(phone) == expected
    assert ("pause" in actions) == ("،" in text)


def test_reference_list_keeps_order_and_boundaries():
    text = "منابع منبع سوم منبع اول"
    _, guide, changes = ph.prepare(
        text, "m/nabe1@e m/nb/ye1@e sevom m/nb/ye1@e @/vv/l",
        lambda _: "manˈɑbeʔ mˈanbaʔ sˈevvom mˈanbaʔ ˈavval")
    assert ph.bare(guide) == ", manɑbeʔ, manbaʔe sevvom, manbaʔe avval."
    assert changes == ["pause"]


def test_bad_markers_and_misaligned_words_are_not_guessed():
    with pytest.raises(ValueError):
        ph.prepare("کتاب اول.", "ketabe1@e @/vv/l", lambda _: "ketɑb avval.")
    with pytest.raises(ValueError):
        ph.prepare("منبع اول.", "m/nb/@e", lambda _: "manbaʔ avval.")
    with pytest.raises(ValueError):
        ph.prepare("منبع، کتاب.", "m/nb/ye1@e ketab", lambda _: "manbaʔ, ketɑb.")


def test_short_context_never_reaches_output(monkeypatch):
    sr = mana_audio.SR
    samples = np.r_[np.full(8800, 0.1), np.zeros(4200), np.full(8800, 0.7)]

    def aligned(session, table, guide):
        assert guide == ", salˈɑm, salˈɑm."
        edges = np.zeros(len(guide)+1)
        edges[8], edges[10] = 8800, 13000
        return samples, edges

    monkeypatch.setattr(mana_audio, "aligned", aligned)
    result = mana_audio.isolated_word(None, None, ", salˈɑm.")
    assert np.max(result) == 0.1 and np.all(result[8800:] == 0)
    assert len(result) > sr / 2


def test_continuous_sound_cannot_be_cut(monkeypatch):
    samples = np.ones(20000)
    assert mana_audio.trim_at_silence(samples, 7000, 14000) is None
    assert mana_audio.trim_at_silence(samples, 50, 18000) is None
    with pytest.raises(ValueError):
        mana_audio.isolated_word(None, None, ", a b c.")


def test_short_audio_guard_does_not_weaken_ordinary_utterances(monkeypatch):
    session = Mock()
    session.run.return_value = (np.ones(256), np.array([1]))
    monkeypatch.setattr(mana_audio, "encode", lambda *_: np.array([[1]]))
    with pytest.raises(ValueError, match="invalid waveform"):
        mana_audio.aligned(session, {}, "anything")


def test_short_audio_retries_only_rejected_waveforms(monkeypatch):
    samples = np.r_[np.full(8800, .1), np.zeros(4200), np.full(8800, .7)]
    calls = []

    def aligned(session, table, guide):
        calls.append(guide)
        if len(calls) < 4:
            raise mana_audio.InvalidWaveform("invalid waveform")
        edges = np.zeros(len(guide) + 1)
        gap_start = len(", mˈamnun")
        edges[gap_start] = 8800
        edges[gap_start + 3] = 13000
        return samples, edges

    monkeypatch.setattr(mana_audio, "aligned", aligned)
    result = mana_audio.isolated_word(None, None, ", mˈamnun.")
    assert len(calls) == 4 and calls[-1] == ", mˈamnun , mˈamnun."
    assert np.max(result) == .1 and np.all(result[8800:] == 0)

    def invalid_alignment(*args):
        raise ValueError("duration alignment")

    monkeypatch.setattr(mana_audio, "aligned", invalid_alignment)
    with pytest.raises(ValueError, match="duration alignment"):
        mana_audio.isolated_word(None, None, ", mˈamnun.")
