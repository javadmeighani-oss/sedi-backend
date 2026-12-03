"""DEBT-138 (R-105, found in the knee-pain physiotherapy chat of 2026-12-04): a care-journey interview asks AT MOST THREE things per reply. The physiotherapy
(msk) interview used to ask four («where and since when?» + after a blow? + movement or rest?). Class fix (R-065): every interview text, in all three
languages, counts its question marks plus the fused «and since when» follow-ups."""
import re

import pytest

from backend.app import sedi_copy

KEYS = sorted(k for k in sedi_copy.CATALOG if k.startswith("journey.interview."))
_QUESTION = re.compile(r"[?؟]")
_FUSED_TIME = re.compile(r"(?:و\s*از\s*کی|ومنذ\s*متى|و\s*منذ\s*متى|and\s+since\s+when)", re.I)  # a second question hidden inside the first
MAX_ASKS = 3


def asks(text: str) -> int:
    return len(_QUESTION.findall(text)) + len(_FUSED_TIME.findall(text))


def test_there_are_interview_texts():
    assert len(KEYS) >= 15 and "journey.interview.msk" in KEYS


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_an_interview_asks_at_most_three_things(key, lang):
    text = sedi_copy.t(key, lang)
    assert 1 <= asks(text) <= MAX_ASKS, (key, lang, asks(text))


@pytest.mark.parametrize("lang", ["fa", "ar", "en"])
def test_the_physiotherapy_interview_asks_exactly_where_since_when_and_movement(lang):
    text = sedi_copy.t("journey.interview.msk", lang)
    assert asks(text) == 3 and not _FUSED_TIME.search(text)
    assert len(_QUESTION.findall(text)) == 3  # three separate questions, none fused


def test_the_interview_still_opens_with_its_marker():
    from backend.app.services.care_journey import journey as j

    for key in KEYS:
        for lang in ("fa", "ar", "en"):
            assert j.is_interview_reply(sedi_copy.t(key, lang)), (key, lang)
