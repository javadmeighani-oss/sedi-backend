"""R-174 (Javad, phone test of GELOPAIN 400): when the user says «I am ill and want to take this medicine» Sedi UNDERSTANDS the symptom in relation to THAT
medicine and answers meaningfully - not one canned «rest the sore place» text - searching when her own knowledge is weak.

HYBRID (R-174 am.1, Leo's choice): rules decide WHAT may be said, the model only VOICES it.
  facts pack   = ``drug_brief.lookup_facts`` (one guarded web search by the medicine NAME only: class, uses, with / without food, cautions, pages)
  deterministic = the label line («with food, as the leaflet or your doctor says», never a number), the cautions line (from the facts, kept only
                  when two sites or one authority support them), the doctor line, the symptom category, the red-flag path (before this module)
  voice        = the model writes the relation sentence, 2-4 care lines and ONE clinical question from the facts + the user's own words; every string
                  passes ``valid_line`` (no digit / dose / link / start-stop-change instruction / diagnosis / hedging / emergency number / other medicine
                  name, the right language); one bad line = the whole voice is dropped and the deterministic text built from the SAME facts is used.
Sources are kept (I6 ``medical.medicine_sources``, short, consent-gated) and NOT shown; «how do you know?» returns them as independent openable bubbles.
Fail-open at every step: no facts and no model = the deterministic text, never an error to the user."""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i8 import answer_meaning as am
from backend.app.services.medication_care import drug_brief as db_

logger = logging.getLogger(__name__)

VOICE_DISABLED_ENV = "SEDI_MEDICINE_VOICE_DISABLED"
VOICE_TIMEOUT_SECONDS = 25
SOURCES_DOMAIN, SOURCES_KEY = "medical", "medicine_sources"
SOURCES_KEEP = 3  # medicines whose pages are kept
SOURCES_WINDOW = timedelta(days=2)  # «how do you know?» is answered for two days after the answer
MAX_LINE = 230
MAX_CARE = 4
_f = am._f

# ---- the symptom category, from the user's OWN words (never from the bare word «pain») -----------------------------------------------------------------------
_CATEGORIES = (
    ("headache", r"سر(?:م|ت|ش)? ?درد", r"میگرن", r"headache", r"migraine", r"\bhead\b[^.?!]{0,14}(?:hurt|ach|pain|pound|throb|split)", r"صداع", r"شقيقة|شقیقه",
                 r"(?:الرأس|رأسي|راسي)[^.؟!]{0,14}(?:يؤلم|ألم|وجع|يوجع)", r"(?:ألم|وجع) (?:في )?(?:ال)?رأس"),
    ("tooth", r"دندان", r"toothache", r"\btooth\b", r"اسنان|ضرس"),
    ("period", r"پریود", r"قاعدگی", r"\bperiod\b", r"menstrual", r"حیض|الدورة الشهرية|دورة"),
    ("stomach", r"معده", r"دل ?درد", r"تهوع", r"سوزش سر ?دل", r"stomach", r"nausea", r"heartburn", r"معدة|غثيان"),
    ("allergy", r"آلرژی", r"حساسیت", r"عطسه", r"خارش", r"\ballerg", r"hay ?fever", r"sneez", r"\bitch", r"حساسية|عطاس|حكة"),
    ("bowel", r"اسهال", r"یبوست", r"\bdiarrh", r"\bconstipat", r"loose stool", r"إسهال|اسهال|إمساك"),
    ("sleep", r"بی ?خوابی", r"خوابم نمی ?برد", r"\binsomnia", r"can.?t sleep", r"trouble sleeping", r"أرق|لا أستطيع النوم"),
    ("cold", r"\bتب\b", r"سرما", r"آنفلوانزا", r"گلو ?درد", r"آبریزش", r"سرفه", r"لرز", r"\bfever\b", r"\bcold\b", r"\bflu\b", r"sore throat", r"cough", r"chills", r"runny nose", r"stuffy nose", r"blocked nose", r"nasal congestion", r"حمی", r"زکام", r"سعال", r"سيلان الأنف|انسداد الأنف"),
    ("muscle", r"کمر", r"گردن", r"زانو", r"عضله", r"مفصل", r"کتف", r"پا ?درد", r"\bback\b", r"\bneck\b", r"\bknee\b", r"muscle", r"joint", r"عضل", r"مفصل", r"ظهر"),
)
_CATEGORY_RX = [(key, re.compile(_f("|".join(parts)), re.I)) for key, *parts in _CATEGORIES]
# the same words inside a medicine's «uses» decide whether the symptom is among the things it is usually taken for
_USE_WORDS = {
    "headache": r"سر(?:م|ت|ش)? ?درد|میگرن|headache|migraine|صداع",
    "tooth": r"دندان|tooth|dental|اسنان|ضرس",
    "period": r"قاعدگی|پریود|menstrual|period|حیض",
    "stomach": r"معده|تهوع|سوزش\s+معده|stomach|nausea|heartburn|acid\s+reflux|معدة|غثيان",
    "cold": r"تب|سرما|آنفلوانزا|گلو|سرفه|fever|cold|flu|throat|cough|حمی|زکام",
    "allergy": r"آلرژی|حساسیت|عطسه|خارش|allerg|hay fever|sneez|itch|حساسية|عطاس",
    "bowel": r"اسهال|یبوست|diarrh?oea|diarrhea|constipation|constipated|bowel|إسهال|إمساك",
    "sleep": r"خواب|insomnia|sleep|أرق|نوم",
    "muscle": r"عضله|مفصل|کمر|muscle|joint|back|arthritis|عضل|مفصل",
}


def _bounded(pattern: str) -> str:
    """Every alternative must be a COMPLETE term (Codex P2, PR 291: «flu» must not match inside «reflux», «تب» not inside «تبدیل»)."""
    out = []
    for alt in pattern.split("|"):
        if re.search(r"[\u0600-\u06ff]", alt):
            out.append(r"(?<![\u0600-\u06ff\u200c])" + alt + r"(?:م|ت|ش|مان|تان|شان|ها)?(?![\u0600-\u06ff\u200c])")
        else:
            out.append(r"\b" + alt + r"\w{0,2}\b")
    return "|".join(out)


_USE_RX = {k: re.compile(_bounded(_f(v)), re.I) for k, v in _USE_WORDS.items()}


# Codex P1 round 2, PR 293: SYMPTOM-level distinctions inside a broad category - «constipation» must never be answered with the anti-diarrhoeal's «commonly used
# for», nor a fever-only complaint with a cough suppressant. A medicine fits only when it is used for the user's own sub-symptom.
_SUB_TEXT = {
    "bowel": {"diarrhoea": r"اسهال|diarrh?oea|diarrhea|loose stools?|إسهال", "constipation": r"یبوست|constipation|constipated|إمساك"},
    "cold": {
        "fever": r"\bتب\b|\bfever|حمی|حمى|chills|لرز|\bflu\b|آنفلوانزا",
        "cough": r"سرفه|cough|سعال",
        "throat": r"گلو ?درد|sore throat|\bthroat",
        "runny": r"آبریزش|runny nose|stuffy nose|blocked nose|nasal congestion|رشح|سيلان الأنف|انسداد الأنف",
        "general": r"سرما|\bcold\b|زکام|\bflu\b|آنفلوانزا",
    },
}
# the same distinctions read inside a searched medicine's «uses» (a general cold accepts fever / throat relief)
_SUB_USES = {
    "bowel": {"diarrhoea": r"اسهال|diarrh?oea|diarrhea|إسهال", "constipation": r"یبوست|constipation|constipated|laxatives?|ملین|إمساك"},
    "cold": {
        "fever": r"تب|fever|حمی|حمى", "cough": r"سرفه|cough|سعال", "throat": r"گلو|throat",
        "runny": r"آبریزش|runny|رشح", "general": r"سرما|آنفلوانزا|زکام|\bcold\b|\bflu\b|fever|throat|تب|گلو",
    },
}
_SUB_TEXT_RX = {c: {k: re.compile(_bounded(_f(v)), re.I) for k, v in d.items()} for c, d in _SUB_TEXT.items()}
_SUB_USES_RX = {c: {k: re.compile(_bounded(_f(v)), re.I) for k, v in d.items()} for c, d in _SUB_USES.items()}


def sub_symptoms(category: str, text: str) -> frozenset:
    """Which specific complaint(s) inside the category the user named (empty for a category without distinctions)."""
    t = am.norm(text or "")
    return frozenset(k for k, rx in _SUB_TEXT_RX.get(category, {}).items() if rx.search(t))


def category_of(text: str) -> str:
    t = am.norm(text or "")
    for key, rx in _CATEGORY_RX:
        if rx.search(t):
            return key
    return "general"


# ---- what the voice layer may NOT say ------------------------------------------------------------------------------------------------------------------------
_FORBIDDEN = re.compile(
    r"(https?://|www\.|\bdos(?:e|es|age)\b|\btablets?\b|\bcapsules?\b|\bpills?\b|\b(?:milli|micro)?grams?\b|\bmg\b|\bml\b|\bIU\b|"
    r"دوز|جرعه|میلی|میکرو|گرم|جرعة|ملغ|غرام|"
    # start / stop / change / double / extra / another medicine
    r"\b(?:stop|discontinue|quit|skip|double|switch)\b|\b(?:stop|start|discontinue|quit|skip|double|switch)\b[^.?!]{0,30}\b(?:it|taking|medicine|medication|drug|treatment)\b|"
    r"\b(?:take|use|try)\s+(?:more|another|extra|a second|two)\b|\bincrease\s+the\b|"
    r"قطع\s+کن|متوقف\s+کن|شروع\s+کن|دو\s+برابر|بیشتر\s+بخور|داروی\s+دیگر|داروی\s+دیگری|مصرف\s+را\s+(?:زیاد|قطع|شروع)|"
    r"أوقف|اوقف|ضاعف|جرعة\s+أخرى|"
    # Codex P1, PR 291: spelled-out schedules («twice daily», «every few hours», «روزی دو بار», «هر چند ساعت») and take-it instructions are the leaflet's / the doctor's job
    r"\b(?:once|twice|thrice|daily|nightly|hourly|weekly)\b|\b(?:two|three|four|several|few|many)\s+times\b|\btimes\s+(?:a|per)\s+(?:day|night)\b|"
    r"\bevery\s+(?:\w+\s+){0,2}(?:hours?|days?|nights?|mornings?|evenings?)\b|\bper\s+(?:day|dose)\b|\ba\s+day\b|"
    r"\b(?:take|use|swallow|chew|dissolve|apply|repeat)\s+(?:it|this|one|them|the\s+\w+)\b|\bbefore\s+bed(?:time)?\b|"
    r"روزانه|هر\s+روز|شبانه|روزی|بار\s+در|دو\s+بار|سه\s+بار|چند\s+بار|یک\s+بار|هر\s+(?:\S+\s+){0,2}ساعت|قبل\s+از\s+خواب|مصرف\s+کن(?:ی)?\b|بخور(?:ی)?\b|بلع|"
    r"يومي|مرتين|ثلاث\s+مرات|مرة\s+واحدة|كل\s+(?:\S+\s+){0,2}ساعات|قبل\s+النوم|تناول\s+(?:ه|ها)|"
    # diagnosis, reassurance, emergency numbers, hedging offers
    r"تشخیص\s+(?:می|داده)|مبتلا|\bdiagnos|you\s+have\s+(?:a|an)\s|تشخيص|"
    r"نگران\s+نباش|don.?t\s+worry|do\s+not\s+worry|لا\s+تقلق|"
    r"اورژانس|emergency|\b115\b|\b911\b|"
    r"اگه\s+دوست\s+داری|اگر\s+دوست\s+داری|if\s+you\s+like|if\s+you\s+want|إن\s+أحببت)",
    re.I,
)
_OTHER_DRUGS = re.compile(
    r"(آسپرین|استامینوفن|پاراستامول|ایبوپروفن|ژلوفن|ناپروکسن|دیکلوفناک|ترامادول|کدئین|آمپول|آنتی\s*بیوتیک|سرم|"
    r"\baspirin\b|\bparacetamol\b|\bacetaminophen\b|\bibuprofen\b|\bnaproxen\b|\bdiclofenac\b|\btramadol\b|\bcodeine\b|\bantibiotics?\b|"
    r"أسبرين|باراسيتامول|إيبوبروفين)",
    re.I,
)


def _lang_ok(text: str, lang: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    arabic = sum(1 for c in letters if "؀" <= c <= "ۿ")
    if lang in ("fa", "ar"):
        return arabic >= 0.6 * len(letters)
    return arabic <= 0.1 * len(letters)


def valid_line(text: Any, lang: str, allowed_names: tuple[str, ...] = ()) -> Optional[str]:
    """One voiced line as inert data, or None. ``allowed_names`` = the user's own medicine (name / generic) that the line may mention."""
    s = " ".join(re.sub(r"[\u0000-\u001f\u007f]", " ", str(text or "")).split()).lstrip("-–•* ").strip()
    if not 12 <= len(s) <= MAX_LINE or _FORBIDDEN.search(s) or re.search(r"\d", s.translate(db_._DIGIT_MAP)) or not _lang_ok(s, lang):
        return None
    for m in _OTHER_DRUGS.finditer(s):
        word = m.group(0).lower()
        if not any(word in am.norm(n).lower() or am.norm(n).lower() in word for n in allowed_names if n):
            return None  # another medicine is never recommended here
    return s


# ---- the facts + the user's context -------------------------------------------------------------------------------------------------------------------
def _user_context(db: Any, user_id: int) -> dict[str, str]:
    """Allergies / conditions / other medicines the user told Sedi (consent-gated read; empty when none). Used by the voice only."""
    out: dict[str, str] = {}
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain="medical"):
            if row.key in ("allergies", "conditions", "medications"):
                raw = row.value_json
                val = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(val, (list, tuple)):
                    val = ", ".join(str(x) for x in val)
                text = " ".join(str(val or "").split())[:200]
                if text:
                    out[row.key] = text
    except Exception:  # noqa: BLE001
        logger.info("medicine_answer_context_failed")
    out.update(_canonical_context(db, user_id))
    return out


def _canonical_context(db: Any, user_id: int) -> dict[str, str]:
    """Codex P2, PR 291: the structured owners (UserMedication / UserCondition) hold the medicines and conditions the user already has; read them
    (memory-read consent gated, names only, fail-open) so the answer never ignores what Sedi already knows (R-115)."""
    out: dict[str, str] = {}
    try:
        from backend.app.services.i6.consent_service import PERM_READ, has_permission

        if not has_permission(db, int(user_id), PERM_READ):
            return out
        from backend.app import models
        from backend.app.services import user_medication_service as ums

        meds = [str(m.get("name") or "").strip() for m in ums.list_user_medications(db, int(user_id))][:8]
        meds = [m for m in meds if m]
        if meds:
            out["tracked_medicines"] = ", ".join(meds)[:200]
        rows = (db.query(models.MedicalCondition.name).join(models.UserCondition, models.UserCondition.condition_id == models.MedicalCondition.id)
                .filter(models.UserCondition.user_id == int(user_id)).limit(8).all())
        names = [str(r[0]).strip() for r in rows if r and r[0]]
        if names:
            out["recorded_conditions"] = ", ".join(names)[:200]
    except Exception:  # noqa: BLE001
        logger.info("medicine_answer_canonical_context_failed")
    return out


def _voice_enabled() -> bool:
    return os.getenv(VOICE_DISABLED_ENV, "").strip().lower() not in {"1", "true", "yes", "on"}


_VOICE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["relation", "care", "question"],
    "properties": {
        "relation": {"type": "string"},
        "care": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_CARE},
        "question": {"type": "string"},
    },
}


def _instructions(lang: str) -> str:
    language = {"fa": "Persian (standard polite spoken Persian, full verb forms, address the user as «تو», no slang)",
                "ar": "Arabic (Modern Standard, warm and polite)", "en": "English (warm, plain)"}[lang]
    return (
        "You are Sedi, a caring, courteous health companion. The user says they feel unwell and want to take a medicine they photographed. "
        "You get MEDICINE_FACTS (what it is, what it is usually used for, label notes, cautions), the USER'S OWN WORDS about the symptom and, when known, "
        f"USER_CONTEXT. Write in {language} a JSON object with: relation = ONE sentence saying how THIS medicine relates to THIS symptom (name the medicine "
        "and the symptom; say plainly whether the symptom is among the things it is usually used for, using only MEDICINE_FACTS; if it is not or you do "
        "not know, say so and tell them to ask a doctor or pharmacist); care = 2 to 4 short practical self-care lines FITTED to this exact symptom and to "
        "what the user said (rest, fluids, food, environment, what to note down), non-drug only; question = ONE short clinical question that helps you "
        "care better (when it started, one-sided or all over, happened before, what they already took today). "
        "Never write a dose, a number, a link, an instruction to start / stop / change / double a medicine, another medicine's name, a diagnosis, "
        "reassurance such as «don't worry», an emergency number or the word emergency, or offers like «if you like». Each line at most "
        f"{MAX_LINE} characters. Do not repeat the label or doctor advice: they are added separately."
    )


def _call_voice(payload: dict[str, Any], lang: str, client: Any = None) -> dict[str, Any]:
    if client is None:
        from openai import OpenAI

        client = OpenAI(max_retries=0, timeout=VOICE_TIMEOUT_SECONDS)
    from backend.app.core.conversation.prompts import DEFAULT_OPENAI_CHAT_MODEL

    resp = client.responses.create(
        model=(os.getenv("OPENAI_CHAT_MODEL") or "").strip() or DEFAULT_OPENAI_CHAT_MODEL,
        instructions=_instructions(lang),
        input=json.dumps(payload, ensure_ascii=False),
        text={"format": {"type": "json_schema", "name": "medicine_symptom_answer", "schema": _VOICE_SCHEMA, "strict": True}},
    )
    data = json.loads(getattr(resp, "output_text", "") or "{}")
    return data if isinstance(data, dict) else {}


def voice(facts: Optional["db_.Facts"], name: str, symptom: str, context: dict[str, str], lang: str, client: Any = None) -> Optional[dict[str, Any]]:
    """{relation, care[], question} from the model, every line validated, or None (off / failed / any line broke a guard)."""
    if not _voice_enabled() or facts is None:
        return None
    allowed = tuple(x for x in (name, facts.generic_name) if x)
    payload = {
        "MEDICINE_FACTS": {"name": name, "generic": facts.generic_name, "class": facts.drug_class, "usually_used_for": list(facts.uses),
                           "label_food": facts.food, "be_careful_if": list(facts.cautions)},
        "USER_WORDS": " ".join(str(symptom or "").split())[:400],
        "USER_CONTEXT": context,
    }
    try:
        data = _call_voice(payload, lang, client)
    except Exception:  # noqa: BLE001
        logger.info("medicine_answer_voice_skipped")
        return None
    relation = valid_line(data.get("relation"), lang, allowed)
    care = [valid_line(x, lang, allowed) for x in (data.get("care") or [])[:MAX_CARE]]
    question = valid_line(data.get("question"), lang, allowed)
    if not relation or len(care) < 2 or any(c is None for c in care) or not question or not (question.endswith("?") or question.endswith("؟")):
        return None
    return {"relation": relation, "care": [c for c in care if c], "question": question}


# ---- the deterministic text, built from the SAME facts ---------------------------------------------------------------------------------------------------
def _join(items: list[str], lang: str) -> str:
    return ("، " if lang in ("fa", "ar") else ", ").join(items)


def fallback(facts: Optional["db_.Facts"], name: str, category: str, lang: str, text: str = "") -> dict[str, Any]:
    symptom = sedi_copy.t(f"medpack.symptom.{category}", lang)
    if facts is None:
        relation = sedi_copy.t("medpack.rel.unknown", lang, name=name, symptom=symptom)
    else:
        uses = _join(list(facts.uses[:4]), lang)
        among = category in _USE_RX and any(_USE_RX[category].search(am.norm(u)) for u in facts.uses)
        want = sub_symptoms(category, text)
        if among and want and category in _SUB_USES_RX:
            among = any(_SUB_USES_RX[category][k].search(am.norm(u)) for k in want if k in _SUB_USES_RX[category] for u in facts.uses)
        relation = sedi_copy.t("medpack.rel.match" if among else "medpack.rel.other", lang, name=name, symptom=symptom, uses=uses)
    return {"relation": relation, "care": [sedi_copy.t(f"medpack.care.{category}", lang)], "question": sedi_copy.t(f"medpack.q.{category}", lang)}


def kb_reply(entry: Any, name: str, category: str, lang: str, text: str = "") -> dict[str, Any]:
    """R-176: Sedi's own knowledge of the common painkillers (no search needed): what it is, whether the symptom is among its usual uses, with food or not,
    who must check first. Same body shape as ``fallback`` so the rest of the answer is shared."""
    symptom = sedi_copy.t(f"medpack.symptom.{category}", lang)
    what = entry.text("what", lang)
    fit = entry.fits(category, sub_symptoms(category, text))
    relation = sedi_copy.t("medpack.kb.fit" if fit else "medpack.kb.nofit", lang, name=name, what=what, symptom=symptom)
    return {"relation": relation, "care": [sedi_copy.t(f"medpack.care.{category}", lang)], "question": sedi_copy.t(f"medpack.q.{category}", lang)}


@dataclass
class Reply:
    text: str
    voiced: bool = False
    searched: bool = False
    urls: tuple[str, ...] = field(default_factory=tuple)


def safe_facts(facts: Any) -> Any:
    """Codex P1 round 3, PR 291: facts are shown too (relation sentence, cautions) - no schedule / start-stop instruction may pass. None = unusable."""
    if facts is None:
        return None
    import dataclasses

    def ok(x: str) -> bool:
        return not _FORBIDDEN.search(am.norm(x or "")) and not _FORBIDDEN.search(x or "")

    uses = tuple(u for u in facts.uses if ok(u))
    if not uses:
        return None
    return dataclasses.replace(facts, uses=uses, cautions=tuple(c for c in facts.cautions if ok(c)),
                               drug_class=facts.drug_class if ok(facts.drug_class) else "")


# plain indication words for the voice facts (NOT the catalog symptom lines, which are phrased about the user - «your headache», «your cold and fever symptoms»)
_Z = "\u200c"
_PLAIN_CATEGORY = {
    "headache": {"fa": "سردرد", "ar": "الصداع", "en": "headache"},
    "tooth": {"fa": f"دندان{_Z}درد", "ar": "ألم الأسنان", "en": "toothache"},
    "period": {"fa": f"درد قاعدگی", "ar": "ألم الدورة الشهرية", "en": "period pain"},
    "stomach": {"fa": f"ناراحتی معده", "ar": "اضطراب المعدة", "en": "stomach upset"},
    "allergy": {"fa": f"آلرژی", "ar": "الحساسية", "en": "allergy symptoms"},
    "sleep": {"fa": f"بی{_Z}خوابی", "ar": "الأرق", "en": "trouble sleeping"},
    "muscle": {"fa": f"درد عضله و مفصل", "ar": "آلام العضلات والمفاصل", "en": "muscle and joint pain"},
}
_PLAIN_SUB = {
    "diarrhoea": {"fa": "اسهال", "ar": "الإسهال", "en": "diarrhoea"},
    "constipation": {"fa": "یبوست", "ar": "الإمساك", "en": "constipation"},
    "fever": {"fa": "تب", "ar": "الحمى", "en": "fever"},
    "cough": {"fa": "سرفه", "ar": "السعال", "en": "cough"},
    "throat": {"fa": f"گلو{_Z}درد", "ar": "التهاب الحلق", "en": "sore throat"},
    "runny": {"fa": "آبریزش بینی", "ar": "سيلان الأنف", "en": "runny nose"},
    "general": {"fa": f"سرما{_Z}خوردگی", "ar": "نزلات البرد", "en": "the common cold"},
}


def facts_from_entry(entry: Any, category: str, lang: str, wanted: frozenset = frozenset(), sex: Optional[str] = None) -> "db_.Facts":
    """R-177 step C: the reviewed library entry in the SAME shape as a web search result, so the voice layer (and its validator) work unchanged.
    ``uses`` holds only the entry's OWN indications for the confirmed complaint (Codex P2, PR 295: never the user's broad category label)."""
    uses = [entry.text("what", lang)]
    allowed = entry.subs.get(category)
    if allowed:
        uses += [_PLAIN_SUB[k].get(lang) or _PLAIN_SUB[k]["en"] for k in allowed if k in wanted and k in _PLAIN_SUB]
    elif category in _PLAIN_CATEGORY and category in entry.suits:
        uses.append(_PLAIN_CATEGORY[category].get(lang) or _PLAIN_CATEGORY[category]["en"])
    return db_.Facts(generic_name=entry.key, drug_class="", uses=tuple(u for u in uses if u), cautions=(entry.text("care", lang, sex),),
                     food="with_food" if entry.with_food else "any", hosts=(), urls=(), two_source=False, on_date=date.today().isoformat())


def _store_web_facts(db: Any, generic: str, name: str, lang: str, facts: Any, user_id: Any = None, reason: str = "") -> None:
    """R-177 step C / DEBT-R172-1 (R-153): what the web search found about a medicine is KEPT in the library as a CANDIDATE (never eligible until reviewed)."""
    try:
        from backend.app.services.i5 import health_research_store as store

        topic = " ".join((generic or name or "").split())
        urls = list(getattr(facts, "urls", ()) or ())
        if not topic or not urls:
            return
        from backend.app.services.i5.governed_medicine_info_eligibility import statement_passes_dose_gate

        items = []
        for kind, texts in (("uses", facts.uses), ("cautions", facts.cautions)):
            for text in texts:
                if not statement_passes_dose_gate(text):  # the same dose gate as the library lane: no amount / schedule / instruction is ever kept
                    continue
                items.append({"fact": f"{kind}: {text}", "source_url": urls[0], "title": topic, "observed_date": getattr(facts, "on_date", ""), "tier": 2})
        store.store_findings(db, topic, lang, items, lane="medicine", requested_by=user_id, reason=reason)
    except Exception:  # noqa: BLE001 - optional enrichment; the answer must never break
        logger.info("medicine_answer_store_skipped")


def compose_sick(db: Any, user_id: int, name: str, generic: str, symptom: str, lang: str, *, client: Any = None, form: str = "") -> Reply:
    """The whole «ill and wants to take it» answer (the 12 h follow-up sentence is added by the caller).

    R-177 step C, LIBRARY FIRST: the reviewed library entry answers (voiced when the complaint fits, deterministic otherwise); the web search runs only
    for a medicine the library does not know (or a topical product, whose registry text would be about the wrong formulation)."""
    from backend.app.services.medication_care import otc_knowledge

    category = category_of(symptom)
    kind = otc_knowledge.form_kind(form)  # Codex P2, PR 293: oral food guidance only for a confirmed oral form; a topical product gets neither
    entry = otc_knowledge.find(generic, name) if kind != "topical" else None
    facts = None
    spoken = None
    if entry is not None:
        wanted = sub_symptoms(category, symptom)
        if entry.fits(category, wanted):  # the voice only ever sees a confirmed fit (Codex P1 round 2, PR 293)
            spoken = voice(facts_from_entry(entry, category, lang, wanted, otc_knowledge.sex_of(db, user_id)), name, symptom, _user_context(db, user_id), lang, client)
        body = spoken or kb_reply(entry, name, category, lang, symptom)
    else:
        try:
            facts = db_.lookup_facts(generic or name, lang, client) or (db_.lookup_facts(name, lang, client) if generic else None)
        except Exception:  # noqa: BLE001
            logger.info("medicine_answer_facts_skipped")
        facts = safe_facts(facts)
        if facts is not None:
            _store_web_facts(db, generic, name, lang, facts, user_id, "ill_wants_to_take")
        spoken = voice(facts, name, symptom, _user_context(db, user_id), lang, client)
        body = spoken or fallback(facts, name, category, lang, symptom)
    parts = [body["relation"], "\n".join(body["care"])]
    with_food = (entry.with_food if entry is not None else (facts is not None and facts.food == "with_food")) and kind == "oral"
    if entry is not None:  # DEBT-PT6-6: «check you do not have these» before the way to take it
        parts.append(sedi_copy.t("medpack.cautions", lang, cautions=entry.text("care", lang, otc_knowledge.sex_of(db, user_id))))
    elif facts is not None and facts.cautions:
        parts.append(sedi_copy.t("medpack.cautions", lang, cautions=_join(list(facts.cautions[:4]), lang)))
    parts.append(sedi_copy.t("medpack.label.food" if with_food else "medpack.label.plain", lang, name=name))
    parts.append(sedi_copy.t("medpack.doctor", lang))
    parts.append(body["question"])
    return Reply(text="\n\n".join(p for p in parts if p), voiced=spoken is not None, searched=facts is not None,
                 urls=tuple(facts.urls) if facts is not None else ())


# ---- sources: kept, not shown; «how do you know?» shows them as independent bubbles ----------------------------------------------------------------------
_HOW_KNOW = re.compile(
    _f(r"از کجا (?:می ?دانی|میدونی|می ?دونی|فهمیدی|دانستی)|منبع(?:ش| این| آن| اطلاعات)(?: چیه| چیست| کجاست)?|منبع (?:چیه|چیست)|how do you know|where (?:did you|do you) (?:get|know|read)|your source|what.s your source|"
        r"من أين (?:تعرف|عرفت|أتيت)|ما مصدر"),
    re.I,
)


def is_source_question(text: str) -> bool:
    return bool(_HOW_KNOW.search(am.norm(text or ""))) and len(am.norm(text or "").split()) <= 12


def remember_sources(db: Any, user_id: int, name: str, urls: Any) -> bool:
    """Keep the pages behind an answer about ``name`` (newest 3 medicines, replace the same name). Consent-gated, fail-open."""
    try:
        clean = [u for u in (str(x).strip() for x in (urls or ())) if u.startswith("https://")][:db_.MAX_SOURCES]
        if db is None or not user_id or not name or not clean:
            return False
        from backend.app.services.i6.memory_writes import write_fact

        entries = [e for e in _read_sources(db, user_id) if am.norm(e.get("name", "")) != am.norm(name)]
        entries.append({"name": name, "urls": clean, "at": date.today().isoformat()})
        write_fact(db, int(user_id), SOURCES_DOMAIN, SOURCES_KEY, {"items": entries[-SOURCES_KEEP:]}, source="chat", sensitivity_class="high", commit=True)
        return True
    except Exception:  # noqa: BLE001
        logger.info("medicine_answer_sources_write_failed")
        return False


def _read_sources(db: Any, user_id: int) -> list[dict[str, Any]]:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=SOURCES_DOMAIN):
            if row.key == SOURCES_KEY:
                raw = row.value_json
                val = json.loads(raw) if isinstance(raw, str) else raw
                items = val.get("items") if isinstance(val, dict) else None
                return [e for e in (items or []) if isinstance(e, dict) and e.get("name") and e.get("urls")]
    except Exception:  # noqa: BLE001
        logger.info("medicine_answer_sources_read_failed")
    return []


def source_reply(db: Any, user_id: int, text: str, lang: str):
    """«How do you know?» -> the kept pages as independent openable bubbles (R-157 card fields), or None when nothing was kept recently."""
    try:
        if not is_source_question(text):
            return None
        today = date.today()
        fresh = [e for e in _read_sources(db, user_id)
                 if (today - date.fromisoformat(str(e.get("at") or "1970-01-01"))) <= SOURCES_WINDOW]
        if not fresh:
            return None
        from backend.app.services.i5 import provider_links as pl
        from backend.app.services.i8.today_chat import LinkedText

        entry = fresh[-1]
        name = str(entry["name"])
        links: list[dict] = []
        for url in entry["urls"][: db_.MAX_SOURCES]:
            site = pl.site_name(str(url), lang)
            label = sedi_copy.t("medpack.source.link", lang, site=site)
            item = pl.link(label, str(url), "article")
            if not item or any(o["url"] == item["url"] for o in links):
                continue
            item["title"] = sedi_copy.t("medpack.source.title", lang, name=name)
            item["location"] = site
            item["link_text"] = label
            item["index"] = len(links) + 1
            links.append(item)
        if not links:
            return None
        out = LinkedText(sedi_copy.t("medpack.source.intro", lang, name=name))
        out.links = links
        return out
    except Exception:  # noqa: BLE001
        logger.info("medicine_answer_source_reply_failed")
        return None
