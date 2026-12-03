"""R-124 + R-124 am.1 (Javad 2026-11-29): Sedi UNDERSTANDS each answer in the context of her question and REMEMBERS it - on the existing
memory infrastructure, no parallel store. What the user said about a service field (pool: for whom, can swim, lessons or just the pool,
which time, alone or with friends; gym: goal, injury, days; salon: service, women's / men's, day …) is ONE I6 fact
``preferences.service_preferences`` = {field: {slot: short text}} (consent-gated ``write_fact``, merged, user-visible / editable), read
back by CareState and by the interview, so the known is never asked again - only the missing - and Sedi says «یادم هست: …».

Writers (one pipeline): the deterministic cues below (always, fail-open) and the per-turn LLM extractor (``llm_memory_extractor_v2``,
which now sees Sedi's question too). The slot table is the profile table of R-122: a new field = one entry here + its catalog questions."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

DOMAIN, KEY = "preferences", "service_preferences"
MAX_VALUE_CHARS = 40

# field -> slots, in the order they are asked (catalog question: journey.slot.{field}.{slot})
SLOTS: dict[str, tuple[str, ...]] = {
    "swim": ("for_whom", "skill", "mode", "time", "company"),
    "gym": ("goal", "injury", "days"),
    "yoga": ("kind", "goal", "format"),
    "trainer": ("goal", "days", "place"),
    "hydro": ("purpose", "heart"),
    "massage": ("purpose", "area", "therapist"),
    "nutrition_coach": ("goal", "mode"),
    "beauty": ("service", "salon", "day"),
    # R-129 (Javad 2026-12-04): WHY the user needs physiotherapy, kept as clear facts - what hurts / is limited, the cause, since when, whether a
    # doctor prescribed it, how it behaves (movement / rest). Written by the per-turn extractor (the one pipeline), read by CareState + the care block.
    "physio": ("body_area", "cause", "onset", "referral", "pattern"),
}

# deterministic understanding of the most common answers (the LLM extractor covers the rest); value labels per language
_V = {
    "self": {"fa": "برای خودت", "ar": "لنفسك", "en": "for yourself"},
    "child": {"fa": "برای فرزندت", "ar": "لطفلك", "en": "for your child"},
    "night": {"fa": "شب‌ها", "ar": "في الليل", "en": "at night"},
    "morning": {"fa": "صبح‌ها", "ar": "في الصباح", "en": "in the morning"},
    "evening": {"fa": "عصرها", "ar": "بعد الظهر", "en": "in the afternoon"},
    "alone": {"fa": "تنها", "ar": "وحدك", "en": "alone"},
    "friends": {"fa": "با دوستانت", "ar": "مع أصدقائك", "en": "with friends"},
    "family": {"fa": "با خانواده", "ar": "مع العائلة", "en": "with family"},
    "can_swim": {"fa": "شنا بلد است", "ar": "يجيد السباحة", "en": "can swim"},
    "learn_swim": {"fa": "می‌خواهد شنا یاد بگیرد", "ar": "يريد تعلّم السباحة", "en": "wants to learn to swim"},
    "lessons": {"fa": "آموزش شنا", "ar": "دروس السباحة", "en": "swimming lessons"},
    "pool_only": {"fa": "فقط استخر", "ar": "المسبح فقط", "en": "just the pool"},
    "women": {"fa": "سالن زنانه", "ar": "صالون نسائي", "en": "women's salon"},
    "men": {"fa": "سالن مردانه", "ar": "صالون رجالي", "en": "men's salon"},
    "muscle": {"fa": "عضله‌سازی", "ar": "بناء العضلات", "en": "building muscle"},
    "weight_loss": {"fa": "کاهش وزن", "ar": "إنقاص الوزن", "en": "losing weight"},
    "fitness": {"fa": "تناسب اندام", "ar": "اللياقة", "en": "fitness"},
    "no_injury": {"fa": "آسیب یا بیماری خاصی ندارد", "ar": "لا إصابة ولا مرض", "en": "no injury or condition"},
    "in_person": {"fa": "حضوری", "ar": "حضورياً", "en": "in person"},
    "online": {"fa": "آنلاین", "ar": "عبر الإنترنت", "en": "online"},
}
_HALF = "‌"
# (value, pattern, may stand in a negated clause): «بلد نیستم» IS the answer «wants to learn», «بچه ندارم» IS «for yourself»; any other
# cue inside a negated clause («شب نمی‌تونم») is not that preference (Codex P2, PR 235). A (field, slot) entry wins over the slot-wide one.
_CUES: dict = {
    "for_whom": (
        ("self", re.compile(r"(?:بچه|فرزند)\s*ندار|\bno\s+(?:kids|children)\b|ليس\s+لدي\s+أطفال", re.I), True),
        ("child", re.compile(r"پسرم|دخترم|بچه|فرزند|\bmy\s+(?:son|daughter|child|kid)s?\b|ابني|ابنتي|طفلي|أطفالي", re.I), False),
        ("self", re.compile(r"برای\s*خودم|خودم|مجرد|\bfor\s+(?:myself|me)\b|\bi'?m\s+single\b|لنفسي|لي\s+أنا|أعزب|عزباء", re.I), False),
    ),
    "time": (
        ("night", re.compile(r"شب|\bnights?\b|ليلا|ليلاً|في\s+الليل", re.I), False),
        ("morning", re.compile(r"صبح|\bmornings?\b|صباح", re.I), False),
        ("evening", re.compile(r"عصر|بعد\s*از\s*ظهر|بعدازظهر|\bafternoons?\b|\bevenings?\b|بعد\s+الظهر|مساء", re.I), False),
    ),
    "company": (
        ("friends", re.compile(r"با\s*دوست|دوستام|دوستانم|\bwith\s+(?:my\s+)?friends\b|مع\s+أصدقائي", re.I), False),
        ("family", re.compile(r"با\s*(?:خانواده|همسرم|خانمم|شوهرم)|\bwith\s+my\s+(?:family|wife|husband)\b|مع\s+(?:عائلتي|زوجتي|زوجي)", re.I), False),
        ("alone", re.compile(r"تنها|تنهایی|\balone\b|\bby\s+myself\b|وحدي|بمفردي", re.I), False),
    ),
    "skill": (
        ("learn_swim", re.compile(r"بلد\s*نیستم|یاد\s*بگیرم|یاد\s*بدن|\blearn\s+to\s+swim\b|\bcan'?t\s+swim\b|\bcannot\s+swim\b|أتعلم|لا\s+أجيد", re.I), True),
        ("can_swim", re.compile(r"شنا\s*بلدم|بلدم|یاد\s*گرفته‌?ام|\bi\s+can\s+swim\b|أجيد\s+السباحة|أعرف\s+السباحة", re.I), False),
    ),
    ("swim", "mode"): (
        ("pool_only", re.compile(r"فقط\s*(?:استخر|شنا)|\bjust\s+(?:the\s+)?pool\b|المسبح\s+فقط", re.I), False),
        ("lessons", re.compile(r"آموزش|کلاس|مربی|\blessons?\b|\bclass(?:es)?\b|دروس|مدرب", re.I), False),
    ),
    ("nutrition_coach", "mode"): (
        ("online", re.compile(r"آنلاین|اینترنتی|مجازی|\bonline\b|عبر\s+الإنترنت|أونلاين", re.I), False),
        ("in_person", re.compile(r"حضوری|\bin\s+person\b|حضوري|حضورياً", re.I), False),
    ),
    "goal": (
        # an INTENT to build muscle, never a mention of muscles («درد عضله») (Codex P2, PR 237)
        ("muscle", re.compile(r"عضله\s*سازی|عضله‌سازی|عضله\s*بسازم|حجم\s*بگیرم|حجم\s*گرفتن|بدن\s*بسازم|\b(?:build|gain|building|gaining)\s+muscle|\bbulk(?:ing)?\b|بناء\s+العضلات", re.I), False),
        ("weight_loss", re.compile(r"کاهش\s*وزن|لاغر|چربی\s*سوزی|وزن\s*کم|\blose\s+weight|\bweight\s+loss|إنقاص\s+الوزن|تخسيس", re.I), False),
        ("fitness", re.compile(r"تناسب|فیتنس|آمادگی\s*جسمانی|\bfitness\b|\bin\s+shape\b|لياقة", re.I), False),
    ),
    "injury": (
        # «آسیب ندارم» IS the answer (a negation by itself); «بدنم سالم است» only when its clause is not negated (Codex P2, PR 237)
        ("no_injury", re.compile(r"آسیب(?:ی)?\s*ندارم|مشکل(?:ی)?\s*ندارم|بیماری(?:\s*خاصی)?\s*ندارم|\bno\s+injur|لا\s+إصابة", re.I), True),
        ("no_injury", re.compile(r"(?:بدنم|بدن)\s*سالم|سالمم|\bhealthy\b|سليم", re.I), False),
    ),
    "salon": (
        ("women", re.compile(r"زنانه|\bwomen'?s?\b|\bladies\b|نسائي", re.I), False),
        ("men", re.compile(r"مردانه|\bmen'?s?\b|\bbarber\b|رجالي", re.I), False),
    ),
}
_CLAUSES = re.compile(r"[،,؛;.!?؟\n]+|\s+(?:ولی|اما|but|however|لكن|بل)\s+", re.I)
_NEGATED = re.compile(r"(?:^|\s)(?:نه|نمی|نمي|ن(?:دار|یست|ميخوا|می‌خوا|می‌تون|میتون)\S*)|\b(?:not|no|never|can'?t|cannot|don'?t|won'?t)\b|n't\b|(?:^|\s)(?:لا|لست|ليس|لن)(?:\s|$)", re.I)
_HEALTH_ISSUE = re.compile(
    r"دیابت|قند|فشار\s*خون|درد|آسیب\s*دیده|آسم|قلب|بیماری\s+\S+\s+دارم|مشکل\s+\S+\s+دارم|جراحی|"
    r"\bdiabet|\bpain\b|\bhurt|\binjured\b|\basthma\b|\bheart\b|\bblood\s+pressure\b|\bsurgery\b|\bi\s+have\s+(?:a|an)\s+\w+\s+(?:condition|problem)\b|"
    r"سكري|ألم|ضغط\s+الدم|ربو|قلب|إصابة\s+في",
    re.I,
)
_SINGLE = re.compile(r"مجرد|فرزند\s*ندار|بچه\s*ندار|\bsingle\b|\bno\s+(?:kids|children)\b|أعزب|عزباء|ليس\s+لدي\s+أطفال", re.I)


def _lang(language: Optional[str]) -> str:
    raw = (language or "fa").lower()[:2]
    return raw if raw in ("fa", "ar", "en") else "fa"


def cues(field: str, text: str, language: Optional[str] = "fa") -> dict[str, str]:
    """The slot values a plain answer states for this field (deterministic; the first matching value of each slot wins)."""
    lang = _lang(language)
    t = " ".join(str(text or "").replace(_HALF, " ").split())
    clauses = [(c, bool(_NEGATED.search(c))) for c in (x.strip() for x in _CLAUSES.split(t)) if c]
    out: dict[str, str] = {}
    for slot in SLOTS.get(field, ()):
        if slot == "injury" and _HEALTH_ISSUE.search(t):
            continue  # «آسیب ندارم ولی دیابت دارم»: a stated condition - never stored as «nothing» (Codex P2, PR 237)
        for value_key, rx, negation_ok in _CUES.get((field, slot), _CUES.get(slot, ())):
            if any(rx.search(c) and (negation_ok or not negated) for c, negated in clauses):
                out[slot] = _V[value_key][lang]
                break
    return out


def read(db: Any, user_id: Optional[int]) -> dict[str, dict[str, str]]:
    """{field: {slot: text}} from I6 (read-only, consent-gated); {} when nothing / no consent / error."""
    try:
        from backend.app.services.i6.memory_writes import get_readonly_fact_or_none

        fact = get_readonly_fact_or_none(db, int(user_id), DOMAIN, KEY) if db is not None and user_id else None
        data = json.loads(fact.value_json) if fact is not None and fact.value_json else {}
        if not isinstance(data, dict):
            return {}
        return {f: {s: str(v) for s, v in slots.items() if s in SLOTS.get(f, ()) and str(v).strip()}
                for f, slots in data.items() if f in SLOTS and isinstance(slots, dict)}
    except Exception:  # noqa: BLE001
        return {}


def remember(db: Any, user_id: Optional[int], field: str, values: dict[str, Any], *, source: str = "conversation") -> bool:
    """Merge the new slot values of ``field`` into the user's I6 fact (newer value wins); False when nothing valid / no consent."""
    try:
        clean = {s: " ".join(str(v).split())[:MAX_VALUE_CHARS] for s, v in (values or {}).items()
                 if s in SLOTS.get(field, ()) and str(v or "").strip()}
        if db is None or not user_id or not clean:
            return False
        from backend.app.services.i6.consent_service import PERM_READ, has_permission_readonly
        from backend.app.services.i6.memory_writes import write_fact

        if not has_permission_readonly(db, int(user_id), PERM_READ):
            return False  # the merge needs what is stored: without memory.read a write would replace the other fields (Codex P2, PR 235)
        current = read(db, user_id)
        merged = dict(current.get(field, {}))
        merged.update(clean)
        if merged == current.get(field):
            return False
        current[field] = merged
        write_fact(db, int(user_id), DOMAIN, KEY, current, source=source, provenance_class="USER_STATED")
        return True
    except Exception:  # noqa: BLE001 - memory never breaks the chat (no consent = PermissionError / MemoryWriteError)
        logger.info("service_preferences_write_skipped")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False


def _household_single(db: Any, user_id: Optional[int]) -> bool:
    """The user said they are single / have no children (I6 social.household_context)."""
    try:
        from backend.app.services.i6.memory_writes import get_readonly_fact_or_none

        fact = get_readonly_fact_or_none(db, int(user_id), "social", "household_context") if db is not None and user_id else None
        value = json.loads(fact.value_json) if fact is not None and fact.value_json else ""
        return bool(_SINGLE.search(str(value)))
    except Exception:  # noqa: BLE001
        return False


def known(db: Any, user_id: Optional[int], field: str, language: Optional[str] = "fa") -> dict[str, str]:
    """What Sedi already knows for this field: the stored slots, plus «for yourself» when the user is known to be single (R-124)."""
    out = dict(read(db, user_id).get(field, {}))
    if "for_whom" in SLOTS.get(field, ()) and "for_whom" not in out and _household_single(db, user_id):
        out["for_whom"] = _V["self"][_lang(language)]
    return out


def missing(field: str, known_slots: dict[str, str]) -> tuple[str, ...]:
    return tuple(s for s in SLOTS.get(field, ()) if s not in known_slots)


def remembered_line(field: str, known_slots: dict[str, str], language: Optional[str] = "fa") -> str:
    """«یادم هست: برای خودت، شب‌ها، تنها.» in the slot order; "" when nothing is known."""
    lang = _lang(language)
    items = [known_slots[s] for s in SLOTS.get(field, ()) if known_slots.get(s)]
    if not items:
        return ""
    sep = ", " if lang == "en" else "، "
    return sedi_copy.t("journey.remembered", lang, items=sep.join(items))


def questions(field: str, slots: tuple[str, ...], language: Optional[str] = "fa") -> str:
    """The catalog questions of the missing slots, in order (a slot without a question is skipped)."""
    lang = _lang(language)
    out = [sedi_copy.t(f"journey.slot.{field}.{s}", lang) for s in slots if sedi_copy.has(f"journey.slot.{field}.{s}")]
    return " ".join(out)


def field_of_reply(sedi_reply: Optional[str]) -> Optional[str]:
    """Which service interview Sedi's reply carried (its full interview text or one of its slot questions), else None."""
    text = re.sub(r"[\W_]+", "", str(sedi_reply or "").lower())
    if not text:
        return None
    for field, slots in SLOTS.items():
        keys = [f"journey.interview.{field}"] + [f"journey.slot.{field}.{s}" for s in slots]
        for key in keys:
            if not sedi_copy.has(key):
                continue
            for lang in ("fa", "ar", "en"):
                for variant in sedi_copy.variants(key, lang):
                    probe = re.sub(r"[\W_]+", "", str(variant).lower())
                    if probe and probe in text:
                        return field
    return None


def record_answer(db: Any, user_id: Optional[int], sedi_reply: Optional[str], answer: str, language: Optional[str] = "fa") -> bool:
    """The user's answer to a service interview: the deterministic cues are stored at once (the LLM extractor adds the rest)."""
    field = field_of_reply(sedi_reply)
    if not field:
        return False
    return remember(db, user_id, field, cues(field, answer, language))
