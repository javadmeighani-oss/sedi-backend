"""R-183 / DEBT-PT6-1: whose body is the question about?

Sedi answers general questions and questions about the user's close people in full (a man asking about menopause for his wife). What she must never do is accept a
sex-specific condition as the USER'S OWN when the profile says the other sex (the pilot: a man wrote «I have menopause» and was asked about vaginal dryness and periods).

One small deterministic owner, no model call, no database write: ``claim_conflict`` finds a FIRST-PERSON claim of a sex-specific topic that contradicts the profile sex;
``hint_for_turn`` turns it into ONE system hint for the chat model (answer the information, do not take it as the user's own, one soft question). A sentence about another
person (``answer_meaning.mentions_other_person``) or a plain question («what is menopause?») never triggers it. Fail-open: any problem = no hint.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from backend.app.services.i8 import answer_meaning as am

_f = am._f

# sex-specific topics (the sex they belong to -> pattern); folded text (Arabic yeh/kaf already unified by am.norm)
_FEMALE = re.compile(_f(
    r"یائسگی|یایسگی|منوپوز|قاعدگی|پریود|عادت ماهانه|گرگرفتگی|حاملگی|باردار|شیردهی|زایمان|سزارین|تخمدان|واژن|پاپ ?اسمیر|"
    r"\bmenopaus\w*|\bperimenopaus\w*|\bmenstrua\w*|\bmy period\b|\bperiod (?:pain|cramps)\b|\bpregnan\w*|\bbreast ?feed\w*|\bovar(?:y|ies|ian)\b|\bvagin\w*|\bpap smear\b|\bhot flash\w*|"
    r"سن اليأس|الدوره الشهريه|حامل|ارضاع|مبيض|مهبل|هبات ساخنه"), re.I)
_MALE = re.compile(_f(
    r"پروستات|آندروپوز|اندروپوز|نعوظ|بیضه|"
    r"\bprostat\w*|\bandropaus\w*|\berectile\b|\btesticl\w*|"
    r"بروستات|الانتصاب|خصيه"), re.I)
# the user speaks of himself / herself: a first-person verb, «I / my», or the possessive suffix on the topic word
_SELF = re.compile(_f(
    r"دارم|هستم|شده ?ام|شدم|دچارم|مبتلا ?هستم|می ?کنم|دچار شده|"
    r"\bi (?:have|had|am|got|think i)\b|\bi'?m\b|\bi'?ve\b|\bmy\b|\bmyself\b|"
    r"عندي|اعاني|لدي|انا\b|عانيت|اشعر"), re.I)
_POSSESSIVE = re.compile(_f(r"(?:یائسگی|قاعدگی|پریود|پروستات|تخمدان|رحم|بیضه)(?:(?:‌| )?ام|م)(?!\w)"), re.I)


def _topic(text: str, sex: str) -> Optional[str]:
    """The topic word when the text speaks of a topic that belongs to the OTHER sex, else None."""
    rx = _FEMALE if sex == "male" else _MALE if sex == "female" else None
    if rx is None:
        return None
    m = rx.search(text)
    return m.group(0) if m else None


def claim_conflict(text: object, sex: Optional[str]) -> Optional[str]:
    """The conflicting topic word when the user states a sex-specific topic of the OTHER sex as his / her own, else None."""
    try:
        if sex not in ("male", "female"):
            return None
        t = am.norm(text)
        if not t or am.mentions_other_person(text):
            return None
        topic = _topic(t, sex)
        if topic is None:
            return None
        return topic if (_SELF.search(t) or _POSSESSIVE.search(t)) else None
    except Exception:  # noqa: BLE001
        return None


_HINT = (
    "SCOPE NOTE (R-183): the user's profile says the user is {sex}, but this message speaks of «{topic}» as the user's own. Do NOT take it as true about the user, do NOT ask "
    "about the user's own symptoms for it, and do NOT say the user has it. Answer the information fully as general knowledge or for someone close to the user (a wife, mother, "
    "friend), warmly and without arguing; then ask ONE soft question - is this for yourself or for someone close to you? - so the next answer can fit."
)


def hint_for_turn(db: Any, user_id: Any, message: str, language: str) -> Optional[str]:
    """ONE system hint for the chat model, or None. Reads only the profile sex."""
    try:
        from backend.app.services.medication_care import otc_knowledge

        sex = otc_knowledge.sex_of(db, user_id)
        topic = claim_conflict(message, sex)
        return _HINT.format(sex=sex, topic=topic) if topic else None
    except Exception:  # noqa: BLE001 - optional enrichment; never break the chat
        return None
