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
# the user CLAIMS the topic as his / her own: a first-person verb right before it («I have menopause», «I'm pregnant», «my period»), the topic followed by a first-person
# verb («یائسگی دارم»), or the possessive suffix on the topic («پریودم»). A first-person word elsewhere in the sentence is NOT a claim («I have a question about menopause»,
# «من درباره یائسگی سؤال دارم»).
_INFO = r"(?:question|article|doubt|query|essay|report|سوال|سؤال|پرسش|مقاله|گزارش|تحقیق|پژوهش|سؤالا|مقال)"
_BEFORE = _f(r"(?:\bi (?:have|had|got|think i have|may have|might have|am (?:in|going through|entering))|\bi'?m (?:in|going through|entering)|\bi'?ve|\bmy|"
             r"عندي|اعاني من|لدي|دخلت في|دخلت)\s+(?:(?!" + _INFO + r")\w+\s+)?$")
_AFTER = _f(r"^(?:ام|م)?\s*(?:(?!" + _INFO + r")\w+\s+){0,1}(?:دارم|هستم|شده ?ام|شدم|دچارم|مبتلا ?هستم|پیدا کرده ?ام)")
_BE = _f(r"\bi'?m\s+(?:pregnant|menopausal)|\bi am\s+(?:pregnant|menopausal)|انا حامل|حامله? هستم|باردارم|حاملهام")
_POSSESSIVE = re.compile(_f(r"(?:یائسگی|قاعدگی|پریود|پروستات|تخمدان|رحم|بیضه|واژن)(?:(?:\u200c| )?ام|م)(?!\w)"), re.I)


def _topic_match(text: str, sex: str):
    rx = _FEMALE if sex == "male" else _MALE if sex == "female" else None
    return rx.search(text) if rx is not None else None


def claim_conflict(text: object, sex: Optional[str]) -> Optional[str]:
    """The conflicting topic word when the user CLAIMS a sex-specific topic of the OTHER sex as his / her own, else None."""
    try:
        if sex not in ("male", "female"):
            return None
        t = am.norm(text)
        if not t or am.mentions_other_person(text):
            return None
        m = _topic_match(t, sex)
        if m is None:
            return None
        before = t[: m.start()][-40:]
        after = t[m.end():][:40]
        claimed = (re.search(_BEFORE, before + " ", re.I) or re.search(_AFTER, after.lstrip(), re.I)
                   or re.search(_BE, t, re.I) or _POSSESSIVE.search(t) or m.group(0).lower().startswith("my "))
        return m.group(0) if claimed else None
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
