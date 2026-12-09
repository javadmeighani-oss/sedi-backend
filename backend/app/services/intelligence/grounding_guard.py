# backend.app.services.intelligence.grounding_guard
"""R-014 (2026-10-24): Sedi must never state a personal or family health fact that was not recorded or said.

A pure, deterministic post-generation filter (no I/O, no LLM). It removes a sentence of the model's reply when that
sentence asserts a relative's condition ("با توجه به اینکه مادرت دیابت داشته…") and either the relative or the
condition never appears in what the user said / what the user's memory supplied. First-person claims by Sedi about her
own relatives ("مادرم دیابت داره") are always removed — Sedi is an AI companion and has no such family history.
"""
from __future__ import annotations

import re
from typing import Iterable

_RELATIVE_TERMS = (
    "مادر", "پدر", "خواهر", "برادر", "همسر", "فرزند", "دختر", "پسر", "پدربزرگ", "مادربزرگ", "عمو", "عمه", "دایی",
    "خاله", "نوه", "خانواده", "والدین",
    "mother", "father", "sister", "brother", "wife", "husband", "parent", "grandmother", "grandfather", "family",
    "أم", "أب", "اخت", "أخت", "أخ", "زوج", "عائل",
)
_CONDITION_TERMS = (
    "دیابت", "قند", "فشار خون", "فشارخون", "سرطان", "قلب", "سکته", "کلسترول", "چاقی", "آلزایمر", "ام اس", "کلیه",
    "آسم", "صرع", "افسردگی", "بیماری",
    "diabet", "cancer", "hypertension", "blood pressure", "heart", "stroke", "cholesterol", "obesity", "alzheimer",
    "kidney", "asthma", "epilep", "depress", "illness", "disease",
    "سكري", "سرطان", "ضغط", "قلب", "مرض",
)
_CLAIM_VERB = re.compile(
    r"(?:داشت|داره|دارد|دارند|داشته|مبتلا|گرفته|گرفت|بوده|سابقه|\bhad\b|\bhas\b|\bhave\b|suffer|diagnosed|history|كان|لديه|عانى)",
    re.I,
)
_FIRST_PERSON_RELATIVE = re.compile(
    r"(?:مادرم|پدرم|خواهرم|برادرم|همسرم|مادر\s+من|پدر\s+من|\bmy\s+(?:mother|father|sister|brother|mom|dad)\b|أمي|أبي)",
    re.I,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?؟!\n])\s+|\n+")

_FALLBACK = {
    "fa": "برای اینکه دقیق‌ترین پیشنهاد را به تو بدهم، اول باید درباره‌ی وضعیت خودت بیشتر بدانم؛ برایم تعریف کن.",
    "en": "To give you the most accurate suggestion, I'd like to know more about your own situation first. Tell me more.",
    "ar": "لأقدّم لك أدق اقتراح أودّ أن أعرف عن وضعك أكثر أولاً؛ حدّثني.",
}


def _norm(text: str) -> str:
    return " ".join((text or "").lower().replace("‌", " ").split())


def _terms_in(text: str, terms: Iterable[str]) -> list[str]:
    return [t for t in terms if t in text]


def _is_unsupported(sentence: str, haystack: str) -> bool:
    s = _norm(sentence)
    if not _CLAIM_VERB.search(s):
        return False
    if _FIRST_PERSON_RELATIVE.search(s) and _terms_in(s, _CONDITION_TERMS):
        return True
    relatives = _terms_in(s, _RELATIVE_TERMS)
    conditions = _terms_in(s, _CONDITION_TERMS)
    if not relatives or not conditions:
        return False
    # The sentence ties a relative to a condition: both must be grounded in user-sourced text.
    if not any(r in haystack for r in relatives):
        return True
    return not any(c in haystack for c in conditions)


def strip_unsupported_personal_claims(reply: str, supported_text: str, language: str = "fa") -> str:
    """Drop sentences that assert unrecorded relative/condition facts; keep the rest verbatim."""
    text = (reply or "").strip()
    if not text:
        return text
    haystack = _norm(supported_text)
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    kept = [p for p in parts if not _is_unsupported(p, haystack)]
    if len(kept) == len(parts):
        return text
    if not kept:
        lang = (language or "fa").split("-")[0].lower()
        return _FALLBACK.get(lang, _FALLBACK["en"])
    return " ".join(k.strip() for k in kept)


# R-033 (Javad 2026-10-28): Sedi must not put herself on trial in front of the user - no "I am not a psychologist", "I cannot
# diagnose", "I am only an AI". These patterns (checked on normalised text) mark such a clause; the guard removes the
# clause and keeps the useful rest of the sentence.
_SELF_LIMIT = re.compile(
    r"(?:"
    r"(?:روان ?شناس|پزشک|دکتر|متخصص|مشاور|درمانگر)(?: انسانی| واقعی| حرفه ای)? نیستم|"
    r"(?:نمی ?تونم|نمیتونم|نمی ?توانم|نمیتوانم)(?: که)? (?:بیماری |اختلال )?تشخیص|"
    r"تشخیص (?:نمی ?دم|نمیدم|نمی ?دهم|نمیدهم)|"
    r"توانایی (?:تشخیص|درمان) ندارم|"
    # R-047: false "I cannot send notifications/reminders" (she CAN; the system delivers them).
    r"(?:نمی ?تونم|نمیتونم|نمی ?توانم|نمیتوانم)(?: که)? (?:برات |برایت |بهت |بهتون )?(?:نوتیف|اعلان|یادآور|یادآوری|پیام)(?: ?ی)? ?(?:بفرستم|بدم|بدهم|ارسال)|"
    r"\bi (?:cannot|can't|can not) (?:send|give) (?:you )?(?:any )?(?:notification|reminder|alert)s?\b|"
    r"لا أستطيع (?:أن )?(?:أرسل|إرسال) (?:لك )?(?:أي )?(?:إشعار|اشعار|تذكير)|"
    r"فقط (?:یه|یک) (?:هوش مصنوعی|برنامه|دستیار)|"
    r"جایگزین (?:پزشک|روان ?شناس|متخصص)(?: نیستم| نمی ?شم| نمی ?شوم)|"
    r"\bi(?:'m| am) not (?:a |an )?(?:human )?(?:psychologist|therapist|doctor|physician|counsel+or)\b|"
    r"\bi (?:cannot|can't|can not|don't|do not) (?:really )?diagnos|"
    r"\bi(?:'m| am) (?:just|only|merely) an? (?:ai|assistant|program|bot)\b|"
    r"\bas an ai\b|"
    r"لست (?:أخصائية|اخصائية|طبيبة|معالجة|مختصة)|"
    r"لا أستطيع (?:ال)?تشخيص|لا أشخّص|لا اشخص|"
    r"(?:أنا )?مجرد (?:ذكاء اصطناعي|برنامج)|"
    # R-051: no self-doubt about her memory or her ability to diagnose/treat, in any wording.
    r"حافظه ?(?:ام|م) (?:کامل|تضمینی|دقیق)(?: و (?:کامل|تضمینی|دقیق))? نیست|"
    r"(?:تشخیص|درمان)(?: پزشکی)?(?: یا [^.؛،]{1,40})? انجام (?:نمی ?دم|نمیدم|نمی ?دهم|نمیدهم)|"
    r"\bmy memory (?:is not|isn't) (?:complete|perfect|guaranteed)\b|"
    r"ذاكرتي (?:ليست|غير) (?:كاملة|مضمونة)"
    r")",
    re.I,
)
_CLAUSE_SPLIT = re.compile(r"\s*[؛;]\s*|\s+(?:اما|ولی|ولي|but|لكن|لكنني)\s+", re.I)
_END_PUNCT = ".!?؟!…"


def strip_self_limit_disclaimers(reply: str, language: str = "fa") -> str:
    """R-033: drop the clauses where Sedi talks about her own limits; keep the helpful rest verbatim. Never empties a reply."""
    text = (reply or "").strip()
    if not text:
        return text
    sep = "; " if (language or "fa").split("-")[0].lower() == "en" else "؛ "
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    out: list[str] = []
    changed = False
    for p in parts:
        if not _SELF_LIMIT.search(_norm(p)):
            out.append(p.strip())
            continue
        changed = True
        clauses = [c.strip() for c in _CLAUSE_SPLIT.split(p) if c and c.strip()]
        kept = [c for c in clauses if not _SELF_LIMIT.search(_norm(c))]
        if kept:
            s = sep.join(kept)
            tail = p.rstrip()[-1:] if p.rstrip() else ""
            if tail in _END_PUNCT and not s.endswith(tuple(_END_PUNCT)):
                s += tail
            out.append(s)
    if not changed or not out:
        return text
    return " ".join(out)


# R-105 (Javad 2026-11-19): up to THREE short questions per reply, for ALL conversations (speeds the conversation, keeps its path).
MAX_QUESTIONS_PER_REPLY = 3


def limit_questions(reply: str, max_questions: int = 1) -> str:
    """R-020: Sedi talks like a friend, not an interviewer — keep at most ``max_questions`` question sentences
    (the first ones); every statement is kept. Deterministic, never empties a reply."""
    text = (reply or "").strip()
    if not text:
        return text
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    kept: list[str] = []
    asked = 0
    for p in parts:
        is_q = p.rstrip().endswith(("؟", "?"))
        if is_q:
            asked += 1
            if asked > max_questions:
                continue
        kept.append(p.strip())
    if not kept or len(kept) == len(parts):
        return text
    return " ".join(kept)


# R-049 (Javad 2026-11-01): Sedi is a permanent companion and a professional adviser - she speaks with certainty and
# gives her recommendation; she does not hedge every sentence with «اگه دوست داری / اگه خواستی / if you like» and does
# not close with an offer menu. The persona prompt says so; this guard removes what the model still produces.
_ZW = "\u200c"
_HEDGE_FA = (
    r"(?:اگه|اگر|اگ)\s+(?:دوست\s+داری|دوست\s+داشتی|خواستی|بخوای|بخواهی|می" + _ZW + r"?\s*خوای|می" + _ZW + r"?\s*خواهی|مایلی|مایل\s+باشی|تمایل\s+داری|حوصله\s+داشتی)"
)
_HEDGE_AR = r"(?:إن|إذا|لو)\s+(?:أحببت|احببت|رغبت|شئت|أردت|اردت|تحب|ترغب)|متى\s+(?:ما\s+)?(?:رغبت|شئت|أحببت)"
_HEDGE_EN = r"(?:if\s+you(?:'d|\s+would)?\s+(?:like|want|wish|prefer|feel\s+like)(?:\s+to)?|whenever\s+you(?:'re|\s+are)\s+ready|feel\s+free\s+to)"
_HEDGE_ANY = "(?:" + _HEDGE_FA + "|" + _HEDGE_AR + "|" + _HEDGE_EN + ")"
_HEDGE_PREFIX = re.compile(r"^\s*" + _HEDGE_ANY + r"\s*[,،:]?\s*", re.I)
_HEDGE_SUFFIX = re.compile(r"\s*[,،؛;]?\s*" + _HEDGE_ANY + r"\s*(?=[.!?؟…]*\s*$)", re.I)
_OFFER_Q = re.compile(
    r"^\s*(?:"
    r"(?:می" + _ZW + r"?\s*خوای|دوست\s+داری|می" + _ZW + r"?\s*خواهی|مایلی|بخوام|بگم|بدم)\b.*|"
    r"(?:would\s+you\s+like|do\s+you\s+want|shall\s+i|should\s+i|want\s+me\s+to|would\s+you\s+want)\b.*|"
    r"(?:هل\s+(?:تريد|تحب|ترغب|تود)|أتريد|هل\s+تحب)\b.*|"
    # R-051: closing menu questions in any register («… یا چه نوع کمکی می‌خواهی؟»)
    r".*(?:می" + _ZW + r"?\s*(?:خوای|خواهی)\s+(?:بدونی|بدانی))\b.*|"
    r".*\bیا\s+(?:چه|چی)\s+(?:نوع\s+)?(?:کمک|کار)\w*\s+.*?(?:می" + _ZW + r"?\s*(?:تونی|توانی|خوای|خواهی)|نیاز\s+داری|لازم\s+داری).*|"
    r".*(?:what|which)\s+(?:kind|type)\s+of\s+help\s+(?:can\s+you|could\s+you|would\s+you|do\s+you\s+(?:want|need)|should\s+i)\b.*|"
    r".*(?:أي|ما)\s+نوع\s+من\s+المساعدة\s+(?:تحتاج|تريد|تحب|يمكنك|تود)\b.*"
    r")$",
    re.I,
)
_PROTECT = re.compile(r"(?:متخصص|پزشک|دکتر|روانشناس|روان" + _ZW + r"شناس|specialist|doctor|psychologist|therapist|مختص|طبيب|أخصائي)", re.I)
_FIND_WORDS = re.compile(r"(?:پیدا|find|أجد|ابحث|أبحث)", re.I)


_FIRST_PERSON_OFFER = re.compile(
    r"(?:(?:می" + _ZW + r"?\s*تونم|می" + _ZW + r"?\s*دم|می" + _ZW + r"?\s*گم|می" + _ZW + r"?\s*نویسم|می" + _ZW + r"?\s*سازم|می" + _ZW + r"?\s*چینم)\b.*"
    r"|(?:بگم|بدم|بسازم|بنویسم|بفرستم|بچینم|توضیح\s+بدم)\s*$"
    r"|^(?:i\s+can|i'll|i\s+will|let\s+me|i\s+could)\b.*"
    r"|(?:يمكنني|أستطيع|سأ\w+)\b.*)",
    re.I,
)


def _is_protected_offer(sentence: str) -> bool:
    """The R-033 specialist offer («یه متخصص مناسب برات پیدا کنم؟») is kept - it is the consent question."""
    return bool(_PROTECT.search(sentence) and _FIND_WORDS.search(sentence))


# R-042: a model reply reaches this guard only when NO notification/reminder was created in this turn (the deterministic reminder
# path answers before the model). A sentence that claims «I sent you a notification right now» is therefore false and is removed.
_SEND_NOUN = re.compile(r"نوتیف|اعلان|پیام|یادآور|[اإ]شعار|اشعار|notification|reminder|\bping\b|\balert\b|تنبيه", re.IGNORECASE)
_SEND_DONE = re.compile(
    r"فرستادم|ارسال\s*کردم|فرستاده\s*شد|ارسال\s*شد|\b(?:i(?:'ve| have)?\s+)?sent\b|\bjust\s+sent\b|أرسلت|ارسلت|تم\s+إرسال|تم\s+ارسال",
    re.IGNORECASE,
)
_SEND_NOW = re.compile(r"همین\s*الان|الان|همین\s*حالا|حالا|\bright\s+now\b|\bjust\s+now\b|\bnow\b|للتو|الآن|الان", re.IGNORECASE)


# a DENIAL of a send («نفرستادم», «ارسال نکردم», «I did not send», «لم أرسل») is accurate and must stay
_SEND_NEGATED = re.compile(r"نفرستاد|نکردم|نکرده|نشد|نمی\s*[‌]?\s*فرست|\bnot\b|n't\b|\bnever\b|\bno\b|لم\s|لا\s|ما\s+أرسل|ما\s+ارسل", re.IGNORECASE)


def strip_unverified_send_claims(reply: str, language: str = "fa") -> str:
    """Remove «نوتیف … را همین الان فرستادم»-style claims (an immediate send that did not happen). Past references
    without «now» («this morning I sent the digest») and every other sentence stay. If nothing remains, one honest line asks
    for the time and topic."""
    text = (reply or "").strip()
    if not text:
        return text
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    kept = [
        p.strip()
        for p in parts
        if not (_SEND_NOUN.search(p) and _SEND_DONE.search(p) and _SEND_NOW.search(p) and not _SEND_NEGATED.search(p))
    ]
    if len(kept) == len(parts):
        return text
    if kept:
        return " ".join(kept)
    from backend.app import sedi_copy

    block = sedi_copy.by_lang("reminder.not_sent_say_when")
    return block.get(language) or block["en"]


# R-103: a model reply reaches the guards only when the deterministic reschedule path did NOT run in this turn, so «I changed /
# moved the time of your reminder» is a claim of an action that did not happen (pilot 2026-11-19: the daily pill reminder kept its
# old time while Sedi said «changed»). A DENIAL («I have not changed») is accurate and stays.
_CHANGE_NOUN = re.compile(r"یادآور|نوتیف|اعلان|تذك[يی]ر|reminder|notification|alarm|تنبيه", re.IGNORECASE)
_CHANGE_DONE = re.compile(
    r"تغییر\s*دادم|عوض\s*کردم|جابه?\s*جا\s*کردم|منتقل\s*کردم|به\s*روز\s*کردم|ویرایش\s*کردم|"
    r"\b(?:i(?:'ve| have)?\s+)?(?:changed|moved|updated|rescheduled|shifted)\b|غيّرت|غيرت|عدّلت|عدلت|نقلت|تم\s+تغيير|تم\s+تعديل",
    re.IGNORECASE,
)


def strip_unverified_change_claims(reply: str, language: str = "fa") -> str:
    """Remove «I changed the time of your reminder»-style sentences (no change was made). Every other sentence stays; if
    nothing remains, one honest line asks which reminder and which time."""
    text = (reply or "").strip()
    if not text:
        return text
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    kept = [
        p.strip()
        for p in parts
        if not (_CHANGE_NOUN.search(p) and _CHANGE_DONE.search(p) and not _SEND_NEGATED.search(p))
    ]
    if len(kept) == len(parts):
        return text
    if kept:
        return " ".join(kept)
    from backend.app import sedi_copy

    block = sedi_copy.by_lang("reminder.change_not_done")
    return block.get(language) or block["en"]


# R-168 (Javad 2026-12-09, phone test): a model reply reaches the guards only when the deterministic programme manager did NOT act in this turn, so «I set the
# programme aside / deleted it / changed it» is a claim of an action that did not happen (the pilot chat said «برنامه را کنار می‌گذارم» and nothing changed).
_PROGRAMME_NOUN = re.compile(r"برنامه|پلن|تمرین|رژیم|\bprogramme\b|\bprogram\b|\bplan\b|\bworkout\b|\bdiet\b|برنامج|خطة|تمارين", re.IGNORECASE)
_PROGRAMME_ACTED = re.compile(
    r"پاک\s*(?:کردم|می\s*[‌]?\s*کنم|شد)|حذف\s*(?:کردم|می\s*[‌]?\s*کنم|شد)|کنار\s*(?:گذاشتم|می\s*[‌]?\s*گذارم|گذاشته\s*شد)|لغو\s*(?:کردم|می\s*[‌]?\s*کنم|شد)|"
    r"دور\s*(?:ریختم|می\s*[‌]?\s*ریزم)|تغییر\s*دادم|عوض\s*کردم|اصلاح\s*کردم|ویرایش\s*کردم|اسمش\s*را\s*\S+\s*کردم|"
    r"\b(?:i(?:'ve| have)?\s+|i'll\s+|i\s+will\s+)?(?:deleted?|removed?|cancel(?:l)?ed|cancel|(?:set|put)\s+(?:it\s+|the\s+\w+\s+|your\s+\w+\s+)?aside|renamed|rename|modified|updated|changed)\b|"
    r"حذفت|مسحت|ألغيت|الغيت|غيّرت|غيرت|عدّلت|عدلت|وضعته\s+جانبًا|وضعته\s+جانبا",
    re.IGNORECASE,
)


def strip_unverified_programme_claims(reply: str, language: str = "fa") -> str:
    """Remove «I deleted / set aside / changed your programme»-style sentences (nothing was done; the deterministic manager answers real requests before the model).
    Every other sentence stays; if nothing remains, one honest line says how to ask."""
    text = (reply or "").strip()
    if not text:
        return text
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    kept = [
        p.strip()
        for p in parts
        if not (_PROGRAMME_NOUN.search(p) and _PROGRAMME_ACTED.search(p) and not _SEND_NEGATED.search(p))
    ]
    if len(kept) == len(parts):
        return text
    if kept:
        return " ".join(kept)
    from backend.app import sedi_copy

    block = sedi_copy.by_lang("programme.manage.not_done")
    return block.get(language) or block["en"]


def strip_hedging_offers(reply: str, language: str = "fa") -> str:
    """R-049: remove «اگه دوست داری / if you like / إن أحببت» softeners and trailing offer-menu questions
    («می‌خوای بیشتر بگم؟»). Statements and recommendations stay; the R-033 specialist offer stays; never empties a reply."""
    text = (reply or "").strip()
    if not text:
        return text
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    if not parts:
        return text
    out: list[str] = []
    changed = False
    for idx, p in enumerate(parts):
        s = p.strip()
        if _is_protected_offer(s):
            out.append(s)
            continue
        is_q = s.endswith(("؟", "?"))
        has_other = len(parts) > 1
        core = s.rstrip(" ؟?.!…")
        hedged = bool(_HEDGE_PREFIX.match(core)) or bool(_OFFER_Q.match(core))
        if is_q and hedged and has_other and idx > 0:
            changed = True  # an offer-menu question closing the reply: drop it
            continue
        new = s
        m = _HEDGE_PREFIX.match(new)
        if m:
            rest = new[m.end():].strip()
            if rest and has_other and idx > 0 and _FIRST_PERSON_OFFER.search(rest.rstrip(" .!…")):
                changed = True  # «اگه خواستی بیشتر توضیح می‌دم» is an offer menu, not content
                continue
            if rest:
                new = rest[:1].upper() + rest[1:] if rest[:1].isascii() else rest
        new2 = _HEDGE_SUFFIX.sub("", new).strip()
        if new2 and new2 != new:
            tail = s.rstrip()[-1:]
            if tail in ".!?؟…" and not new2.endswith(tuple(".!?؟…")):
                new2 += tail
            new = new2
        if new != s:
            changed = True
        out.append(new)
    if not changed or not out:
        return text
    return " ".join(out)


# R-051 (Javad 2026-11-04 phone test): a reply repeated a phrase and a sentence («... موضوع‌ها روشن‌تر بشن و قدم بعدی
# موضوع‌ها روشن‌تر بشن ...»). Deterministic clean-up: a sentence that already appeared is dropped, and a phrase of 3+
# words repeated back to back is written once. Never empties a reply.
_TOKEN_PUNCT = ".,،؛;!?؟…:«»\"()"


def _tok(token: str) -> str:
    return token.strip(_TOKEN_PUNCT).lower()


def _collapse_stutter(line: str) -> str:
    tokens = line.split(" ")
    changed = True
    while changed:
        changed = False
        n = len(tokens)
        for width in range(min(12, n // 2), 2, -1):
            for i in range(0, n - 2 * width + 1):
                first = [_tok(t) for t in tokens[i : i + width]]
                second = [_tok(t) for t in tokens[i + width : i + 2 * width]]
                if first == second and any(first):
                    del tokens[i + width : i + 2 * width]
                    changed = True
                    break
            if changed:
                break
    return " ".join(tokens)


def collapse_repetitions(reply: str) -> str:
    """R-051: drop a repeated sentence and a back-to-back repeated phrase (3+ words); everything else is kept."""
    text = (reply or "").strip()
    if not text:
        return text
    seen: set[str] = set()
    kept_lines: list[str] = []
    for line in text.split("\n"):
        parts = [p for p in _SENTENCE_SPLIT.split(line) if p and p.strip()]
        kept: list[str] = []
        for p in parts:
            key = _norm(p).rstrip(" ؟?.!…")
            if len(key.split()) >= 3 and key in seen:
                continue
            seen.add(key)
            kept.append(_collapse_stutter(p.strip()))
        kept_lines.append(" ".join(kept))
    out = "\n".join(kept_lines).strip()
    return out or text


# ---------------------------------------------------------------------------------------------------------------------
# R-152 brick 1 (D-711, pilot chat review): cross-turn guards. The model only sees its own last replies, so it restated the same
# safety block five times, apologised in every turn and ignored «answer briefly». These deterministic, fail-open filters work
# on the reply AFTER the model, with the previous assistant replies as context (voice-guard layer B4 of the brain spine).
# ---------------------------------------------------------------------------------------------------------------------
_WORD = re.compile(r"[\w؀-ۿ]+")
_ESCALATION = re.compile(
    r"(?:بدتر|شدیدتر|شدید\s*شد|ناگهان|تنگی\s*نفس|نفس\s*تنگی|غش|قفسه|خونریزی|"
    r"\bworse\b|\bworsen|\bsevere\b|\bsudden|\bfaint|\bchest\b|\bbleeding\b|أسوأ|اسوأ|شديد|فجأة|إغماء|نزيف)",
    re.I,
)
_EMERGENCY_MARK = re.compile(r"(?:اورژانس|۱۱۵|115|emergency|urgent care|ambulance|طوارئ|إسعاف)", re.I)
_APOLOGY = re.compile(
    r"(?:ببخش|عذر\s*می[‌ ]?خواهم|معذرت|طعنه[‌ ]?ات|حق\s*(?:با\s*توست|داری|دارید)|"
    r"\bsorry\b|\bapolog|you(?:'re| are) right|أعتذر|آسف|معك\s*حق)",
    re.I,
)
_SELF_BLAME = re.compile(
    r"(?:چند\s*بار\s*(?:ازت|از\s*تو|همان|همین)|تکرار\s*کردم|خشک\s*شد|نامناسب\s*گفتم|یادم\s*نیاورده|بد\s*گفتم|"
    r"\bi\s+repeated\b|\bmy\s+answers?\s+(?:were|got)\b|كررت)",
    re.I,
)


def _sig(sentence: str) -> frozenset:
    return frozenset(t for t in _WORD.findall(_norm(sentence)) if len(t) > 2)


def _similar(a: frozenset, b: frozenset) -> bool:
    if len(a) < 4 or len(b) < 4:
        return False
    common = len(a & b)
    return common / len(a | b) >= 0.5 or common / min(len(a), len(b)) >= 0.5


def _is_question(sentence: str) -> bool:
    return sentence.rstrip().endswith(("؟", "?"))


_NEGATION = re.compile(
    r"(?:نکن|نکنی|نکنید|نباید|نیست|نه\s|ممنوع|پرهیز|دوری\s*کن|"
    r"\bdo\s*not\b|\bdon'?t\b|\bnever\b|\bnot\b|\bavoid\b|\bstop\b|\bwithout\b|لا\s|تجنب|ممنوع)",
    re.I,
)
_DIGITS = re.compile(r"[0-9\u06F0-\u06F9\u0660-\u0669]+")


def _polarity(sentence: str) -> bool:
    return bool(_NEGATION.search(_norm(sentence)))


def _numbers(sentence: str) -> frozenset:
    return frozenset(_DIGITS.findall(sentence or ""))


def strip_repeated_advice(reply: str, previous: Iterable[str], user_message: str = "", language: str = "fa", lookback: int = 3) -> str:
    """R-152 / D-711 F1: a statement (not a question) that Sedi already said in one of her last ``lookback`` replies is not said again,
    unless the user's new message reports an escalation (worse / sudden / severe / chest ...) - then the warning stays. A CORRECTION is never
    a repetition (Codex P1, PR 262): a sentence whose polarity (do / do not) or numbers differ from the similar earlier sentence is kept.
    Never empties a reply: when everything would go, the first question (else the original) is kept."""
    text = (reply or "").strip()
    prev = [p for p in list(previous or [])[-lookback:] if p and p.strip()]
    if not text or not prev or _ESCALATION.search(user_message or ""):
        return text
    seen = []
    for p in prev:
        for s_ in _SENTENCE_SPLIT.split(p):
            if s_ and s_.strip() and not _is_question(s_):
                sig = _sig(s_)
                if len(sig) >= 4:
                    seen.append((sig, _polarity(s_), _numbers(s_)))
    if not seen:
        return text
    out_lines: list = []
    first_question = ""
    for line in text.split("\n"):
        kept = []
        for s_ in [p for p in _SENTENCE_SPLIT.split(line) if p and p.strip()]:
            if _is_question(s_):
                first_question = first_question or s_.strip()
                kept.append(s_.strip())
                continue
            sig, pol, nums = _sig(s_), _polarity(s_), _numbers(s_)
            if any(_similar(sig, old) and pol == old_pol and nums == old_nums for old, old_pol, old_nums in seen):
                continue
            kept.append(s_.strip())
        out_lines.append(" ".join(kept))
    out = "\n".join(out_lines)
    while "\n\n\n" in out:
        out = out.replace("\n\n\n", "\n\n")
    out = out.strip()
    return out or first_question or text


_CLAUSE_SEP = re.compile(r"([؛;،,])")
_ACK_MAX_WORDS = 12


def strip_over_apology(reply: str, previous: Iterable[str], language: str = "fa") -> str:
    """R-152 / R-033 / D-711 F6: at most ONE short acknowledgement, and none when one of her last two replies already apologised;
    short clauses where Sedi blames herself («چند بار ازت سؤال پرسیدم»، «خشک شد») are always dropped. ONLY the acknowledgement clause is
    removed, never the instruction next to it (Codex P1, PR 262: «Sorry you feel dizzy, sit down and avoid driving»). Never empties."""
    text = (reply or "").strip()
    if not text:
        return text
    prev = [p for p in list(previous or [])[-2:] if p]
    allow_one = not any(_APOLOGY.search(p) for p in prev)
    out_lines: list = []
    for line in text.split("\n"):
        kept_sentences = []
        for s_ in [p for p in _SENTENCE_SPLIT.split(line) if p and p.strip()]:
            tail = s_.rstrip()[-1:] if s_.rstrip()[-1:] in ".!?؟!" else ""
            pieces = _CLAUSE_SEP.split(s_)
            clauses = [(pieces[i].strip(), pieces[i + 1] if i + 1 < len(pieces) else "") for i in range(0, len(pieces), 2)]
            out = []
            dropped_before = False
            for clause, sep in clauses:
                core = clause.rstrip(".!?؟!").strip()
                words = len(core.split())
                if not core:
                    continue
                short = words <= _ACK_MAX_WORDS
                if short and _SELF_BLAME.search(core):
                    dropped_before = True
                    continue
                if short and _APOLOGY.search(core):
                    dropped_before = True
                    if allow_one:
                        allow_one = False
                        out.append((clause, sep))
                    continue
                if dropped_before and words <= 1:  # a bare vocative left behind («داود»)
                    continue
                dropped_before = False
                out.append((clause, sep))
            if not out:
                continue
            joined = "".join(c + (sep if i < len(out) - 1 else "") + (" " if i < len(out) - 1 else "") for i, (c, sep) in enumerate(out))
            joined = joined.rstrip(" ،,؛;")
            if tail and not joined.endswith(tail):
                joined = joined.rstrip(".!?؟!") + tail
            kept_sentences.append(joined)
        out_lines.append(" ".join(kept_sentences))
    result = "\n".join(out_lines).strip()
    return result or text


def cap_brief(reply: str, max_sentences: int = 3, max_chars: int = 360) -> str:
    """R-152 / D-711 F2: the user asked for SHORT answers (I6 preferences.response_length = brief): keep the first ``max_sentences``
    sentences plus the closing question and the first emergency line if it would be cut. Whole sentences only; never empties."""
    text = (reply or "").strip()
    if not text or len(text) <= max_chars:
        return text
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s and s.strip()]
    if len(sentences) <= max_sentences:
        return text
    keep = set(range(max_sentences))
    questions = [i for i, s in enumerate(sentences) if _is_question(s)]
    if questions:
        keep.add(questions[-1])
    for i, s in enumerate(sentences):
        if _EMERGENCY_MARK.search(s) and i not in keep:
            keep.add(i)
            break
    return " ".join(sentences[i] for i in sorted(keep))


# R-153 / R-115: when Sedi already holds the user's conditions she never asks the OPEN question «what were you diagnosed with / what did the
# doctors say about your illness»; the one allowed question is the yes/no verification («has a doctor diagnosed X?»), which this does not match.
_OPEN_DIAGNOSIS_Q = re.compile(
    r"(?:(?:چه|چی|کدام)\s+(?:بیماری|مشکل|تشخیص)\S{0,8}\s+(?:\S+\s+){0,4}?(?:داری|داشتی|داده\s*اند|دادند|گذاشته|تشخیص)"
    r"|(?:دکتر|پزشک)\S{0,3}\s+(?:\S+\s+){0,3}?(?:چه|چی)\s+(?:گفت|گفته|تشخیص|فرمود)"
    r"|(?:بیماری|مشکل)\s+(?:زمینه|قبلی|پزشکی)\S{0,3}\s+(?:\S+\s+){0,2}?(?:داری|دارید)"
    r"|(?:what|which)\s+(?:(?:medical\s+)?(?:conditions?|illness(?:es)?|diseases?|diagnos[ei]s)).{0,40}?(?:have\s+you|do\s+you\s+have|were\s+you|been)"
    r"|what\s+(?:did|has|have)\s+(?:the\s+|your\s+)?(?:doctors?|physicians?)\s+(?:say|said|tell|told|diagnos)"
    r"|ما\s+(?:هي|هو)\s+(?:الأمراض|المشاكل|التشخيص)\S*.{0,30}?(?:لديك|عندك|شخص)"
    r"|ماذا\s+قال\s+(?:لك\s+)?(?:الطبيب|الأطباء))",
    re.I,
)


def strip_known_diagnosis_questions(reply: str) -> str:
    """Remove the open «what are you diagnosed with» question sentences (Sedi already knows the user's conditions). Statements and every other
    question stay; never empties a reply."""
    text = (reply or "").strip()
    if not text:
        return text
    parts = [p for p in _SENTENCE_SPLIT.split(text) if p and p.strip()]
    kept = [p.strip() for p in parts if not (_is_question(p) and _OPEN_DIAGNOSIS_Q.search(p))]
    if not kept or len(kept) == len(parts):
        return text
    return " ".join(kept)
