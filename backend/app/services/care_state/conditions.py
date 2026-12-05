# backend.app.services.care_state.conditions
"""R-153 (Javad 2026-12-05): a disease the user STATES must be exactly CONFIRMED before it guides care - either the user says a DOCTOR
diagnosed it, or Sedi confirms it from the user's own confirmed lab sheet. Everything the user says is still recorded (R-115); only
the verification STATUS differs:

* ``stated``              - the user said it (I6 ``medical.health_concerns``, written by the existing extractors);
* ``doctor_confirmed``    - the user answered Sedi's ONE question «has a doctor diagnosed it?» with yes;
* ``document_supported``  - a document the user confirmed (``i7.health_documents``) flags a marker that fits the condition.

Owner/boundaries (R-005/R-152): the statuses live in ONE vocabulary-only I6 key ``medical.condition_verification`` (no migration, no new
table; ``provenance_class`` has a DB vocabulary and is not touched); the picture is read by ``CareState`` (the single care read contract),
the chat gets ONE system hint, and the answer to Sedi's question is bound deterministically (no model decides). Consent-gated through the
I6 writers/readers, fail-open, kill switch ``SEDI_CONDITION_LEDGER_DISABLED`` (code default ON, no env change)."""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

DISABLED_ENV = "SEDI_CONDITION_LEDGER_DISABLED"
DOMAIN = "medical"
KEY = "condition_verification"

STATED = "stated"
DOCTOR = "doctor_confirmed"
DOCUMENT = "document_supported"
CONFIRMED = (DOCTOR, DOCUMENT)

ASK_COOLDOWN = timedelta(days=3)  # the same condition is asked about at most every 3 days
ASK_DAILY_CAP = 1  # and at most one verification question per day
ANSWER_WINDOW = timedelta(hours=48)
DECLINED_COOLDOWN = timedelta(days=14)
MAX_ENTRIES = 12
_MAX_ANSWER_WORDS = 10


def enabled() -> bool:
    return os.getenv(DISABLED_ENV, "").strip().lower() not in ("1", "true", "yes")


@dataclass(frozen=True)
class Condition:
    name: str
    status: str = STATED

    @property
    def confirmed(self) -> bool:
        return self.status in CONFIRMED


def _norm(text: Any) -> str:
    return " ".join(str(text or "").replace("‌", " ").lower().split())


def _slug(name: str) -> str:
    return re.sub(r"[^\w؀-ۿ]+", "_", _norm(name)).strip("_")[:48]


def _now() -> datetime:
    return datetime.utcnow()


def _parse(value: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except Exception:  # noqa: BLE001
        return None


# ---- reading -------------------------------------------------------------------------------------------------------
def _stated_names(db: Any, user_id: int) -> list:
    out: list = []
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, user_id, domain=DOMAIN):
            if row.key != "health_concerns":
                continue
            try:
                value = json.loads(row.value_json or "null")
            except Exception:  # noqa: BLE001
                continue
            raw = value if isinstance(value, (list, tuple)) else re.split(r"[،,؛;]", value) if isinstance(value, str) else []
            for item in raw:
                text = " ".join(str(item or "").split())[:80]
                if text and text not in out:
                    out.append(text)
    except Exception:  # noqa: BLE001
        logger.info("condition_ledger_stated_read_failed")
    return out[:MAX_ENTRIES]


def _ledger(db: Any, user_id: int) -> dict:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, user_id, domain=DOMAIN):
            if row.key == KEY:
                data = json.loads(row.value_json or "null")
                return dict(data) if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        logger.info("condition_ledger_read_failed")
    return {}


def _write(db: Any, user_id: int, ledger: dict) -> bool:
    try:
        from backend.app.services.i6.memory_writes import write_fact

        trimmed = dict(list(ledger.items())[-MAX_ENTRIES:])
        write_fact(db, int(user_id), DOMAIN, KEY, trimmed, source="chat", sensitivity_class="high", commit=True)
        return True
    except Exception:  # noqa: BLE001 - no consent / any problem: nothing is claimed
        logger.info("condition_ledger_write_skipped")
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return False


def load(db: Any, user_id: int) -> tuple:
    """Every condition the user told Sedi, with its verification status (empty without memory-read consent or on any problem)."""
    if db is None or not user_id or not enabled():
        return ()
    names = _stated_names(db, user_id)
    if not names:
        return ()
    ledger = _ledger(db, user_id)
    out = []
    for name in names:
        entry = ledger.get(_slug(name)) or {}
        status = entry.get("status") if entry.get("status") in (STATED, DOCTOR, DOCUMENT) else STATED
        out.append(Condition(name=name, status=status))
    return tuple(out)


# ---- the one verification question + its deterministic answer ---------------------------------------------------------
def _next_to_ask(ledger: dict, conditions: Iterable[Condition], now: datetime) -> Optional[Condition]:
    asked_today = 0
    for entry in ledger.values():
        at = _parse(entry.get("asked_at"))
        if at is not None and now - at < timedelta(days=1):
            asked_today += 1
    if asked_today >= ASK_DAILY_CAP:
        return None
    for cond in conditions:
        if cond.confirmed:
            continue
        entry = ledger.get(_slug(cond.name)) or {}
        at = _parse(entry.get("asked_at"))
        cooldown = DECLINED_COOLDOWN if entry.get("declined") else ASK_COOLDOWN
        if at is None or now - at >= cooldown:
            return cond
    return None


_YES = re.compile(
    r"(?:^|\s)(?:بله|بلی|آره|اره|ارع|بله\s*دکتر|درسته|yes|yeah|yep|sure|نعم|أجل|اجل)(?:$|\s|[.!،,])",
    re.I,
)
_DOCTOR_SAID = re.compile(
    r"(?:(?:دکتر|پزشک|متخصص)\S{0,3}\s+(?:\S+\s+){0,3}?(?:گفته|گفت|تشخیص\s*داده|تشخیص\s*داد|تأیید\s*کرده|تایید\s*کرده|تأیید\s*کرد)"
    r"|doctor\s+(?:said|told|diagnosed|confirmed)|diagnosed\s+by|الطبيب\s+(?:قال|أكد|شخص))",
    re.I,
)
_NO = re.compile(
    r"(?:^|\s)(?:نه|نخیر|خیر|ن|نمی‌?دونم|نمیدونم|حدس|خودم|خودم\s*فکر|no|nope|not\s+yet|myself|لا|بنفسي)(?:$|\s|[.!،,])",
    re.I,
)
_DOCTOR_NEG = re.compile(r"(?:(?:دکتر|پزشک)\S{0,3}\s+(?:\S+\s+){0,3}?(?:نگفته|نگفت|تشخیص\s*نداده)|not\s+diagnosed|no\s+doctor)", re.I)
# Codex P1 (PR 263): «my doctor said I do NOT have it» is a denial, never a confirmation - any negation beside a yes/doctor-said answer
# means it is not a clean confirmation.
_NEG_WORDS = re.compile(
    r"(?:\bnot\b|\bno\b|\bnever\b|n't\b|\bnone\b|ندارم|ندارد|نداری|نیست|نبود|نمی[‌ ]?(?:دانم|دونم)|نه\b|هیچ|لا\s|ليس|لست|ما\s+عندي)", re.I
)


def classify_answer(message: str) -> Optional[bool]:
    """True = a doctor confirmed it, False = no / only a guess, None = not an answer (a long or unrelated message)."""
    text = " ".join((message or "").split())
    if not text or len(text.split()) > _MAX_ANSWER_WORDS:
        return None
    if _DOCTOR_NEG.search(text):
        return False
    negated = bool(_NEG_WORDS.search(f" {text} "))
    if _DOCTOR_SAID.search(text):
        return False if negated else True
    if _NO.search(f" {text} "):
        return False
    if _YES.search(f" {text} "):
        return None if negated else True
    return None


def _asked_in(last_assistant: str, name: str) -> bool:
    """Codex P1 (PR 263): the answer is bound only to a question Sedi REALLY just asked - her previous message is a question that names the condition."""
    text = (last_assistant or "").strip()
    return bool(text) and ("؟" in text or "?" in text) and _norm(name) in _norm(text)


def apply_answer(db: Any, user_id: int, message: str, now: Optional[datetime] = None, last_assistant: str = "") -> Optional[str]:
    """If Sedi's PREVIOUS message asked about a condition (within 48 h) and ``message`` is the short answer, record it; returns the name."""
    if db is None or not user_id or not enabled():
        return None
    moment = now or _now()
    verdict = classify_answer(message)
    if verdict is None:
        return None
    ledger = _ledger(db, user_id)
    pending = [(k, e) for k, e in ledger.items() if e.get("status", STATED) == STATED and _parse(e.get("asked_at")) is not None
               and moment - _parse(e.get("asked_at")) <= ANSWER_WINDOW and not e.get("answered_at")
               and _asked_in(last_assistant, str(e.get("name") or ""))]
    if not pending:
        return None
    key, entry = max(pending, key=lambda kv: _parse(kv[1].get("asked_at")))
    entry["answered_at"] = moment.isoformat()
    if verdict:
        entry["status"] = DOCTOR
        entry["source"] = "chat"
        entry.pop("declined", None)
    else:
        entry["declined"] = True
    ledger[key] = entry
    return entry.get("name") if _write(db, user_id, ledger) else None


def _mark_asked(db: Any, user_id: int, cond: Condition, now: datetime) -> None:
    ledger = _ledger(db, user_id)
    entry = ledger.get(_slug(cond.name)) or {"name": cond.name, "status": STATED}
    entry.update(name=cond.name, asked_at=now.isoformat())
    entry.pop("answered_at", None)
    ledger[_slug(cond.name)] = entry
    _write(db, user_id, ledger)


# ---- document support (the user's own confirmed lab sheet) ------------------------------------------------------------
# condition aliases -> ((marker aliases, direction), ...). Small and conservative: «the document flags a marker that fits», never a diagnosis.
_MARKERS = (
    (("دیابت", "قند خون", "diabet", "سكري"), (("hba1c", "a1c", "glycated", "گلیکوزیله"), "high"), (("glucose", "fbs", "قند", "گلوکز", "جلوكوز"), "high")),
    (("کم‌خونی", "کم خونی", "کمخونی", "anemi", "anaemi", "فقر آهن", "iron deficiency", "فقر الدم"), (("hemoglobin", "haemoglobin", "hb", "هموگلوبین", "هيموجلوبين"), "low"), (("ferritin", "فریتین"), "low")),
    (("کم‌کاری تیروئید", "کم کاری تیروئید", "hypothyroid", "قصور الغدة"), (("tsh",), "high")),
    (("پرکاری تیروئید", "hyperthyroid", "فرط نشاط الغدة"), (("tsh",), "low")),
    (("کلسترول", "چربی خون", "cholesterol", "hyperlipid", "dyslipid", "دهون"), (("ldl", "cholesterol", "کلسترول", "triglycer", "تری گلیسرید"), "high")),
    (("کلیه", "نارسایی کلیه", "kidney", "renal", "الكلى"), (("creatinine", "کراتینین", "كرياتينين", "urea", "اوره", "bun"), "high")),
)


def _supported_by(condition_name: str, flagged: Iterable[dict]) -> bool:
    cond = _norm(condition_name)
    flagged = [f for f in flagged if isinstance(f, dict)]
    for aliases, *rules in _MARKERS:
        if not any(_norm(a) in cond for a in aliases):
            continue
        for markers, direction in rules:
            for f in flagged:
                if f.get("flag") == direction and any(_norm(m) in _norm(f.get("name")) for m in markers):
                    return True
    return False


def refresh_document_support(db: Any, user_id: int, flagged: Iterable[dict]) -> list:
    """Codex P2 (PR 263): after a document is DELETED, every ``document_supported`` condition whose marker no longer appears in the remaining
    confirmed documents goes back to ``stated`` (a doctor-confirmed status is never touched). Returns the names that changed. Never raises."""
    changed: list = []
    try:
        if db is None or not user_id or not enabled():
            return changed
        flagged = list(flagged or [])
        ledger = _ledger(db, user_id)
        for key, entry in list(ledger.items()):
            if entry.get("status") == DOCUMENT and not _supported_by(str(entry.get("name") or ""), flagged):
                entry["status"] = STATED
                entry.pop("source", None)
                entry.pop("at", None)
                entry.pop("asked_at", None)  # a fresh verification question may be asked again
                ledger[key] = entry
                changed.append(entry.get("name"))
        if changed and not _write(db, user_id, ledger):
            return []
    except Exception:  # noqa: BLE001
        logger.info("condition_ledger_refresh_failed")
        return []
    return changed


def document_support(db: Any, user_id: int, flagged: Iterable[dict], now: Optional[datetime] = None) -> list:
    """After the user confirmed a document: every STATED condition whose fitting marker the document flags becomes ``document_supported``.
    Returns the names that changed. Never raises."""
    changed: list = []
    try:
        if db is None or not user_id or not enabled():
            return changed
        moment = now or _now()
        conditions = load(db, user_id)
        if not conditions:
            return changed
        flagged = list(flagged or [])
        ledger = _ledger(db, user_id)
        for cond in conditions:
            if cond.confirmed or not _supported_by(cond.name, flagged):  # a doctor-confirmed status is never downgraded
                continue
            entry = ledger.get(_slug(cond.name)) or {"name": cond.name}
            entry.update(name=cond.name, status=DOCUMENT, source="document", at=moment.isoformat())
            ledger[_slug(cond.name)] = entry
            changed.append(cond.name)
        if changed and not _write(db, user_id, ledger):
            return []
    except Exception:  # noqa: BLE001
        logger.info("condition_ledger_document_support_failed")
        return []
    return changed


# ---- the chat hint ---------------------------------------------------------------------------------------------------
def turn_hint(db: Any, user_id: int, message: str, language: str = "fa", now: Optional[datetime] = None, last_assistant: str = "") -> tuple:
    """(system hint or '', known condition names). Binds a short answer to Sedi's last verification question first, then lists the
    confirmed / stated-only conditions and - at most once a day per the cooldowns - asks Sedi to ask ONE verification question."""
    try:
        if db is None or not user_id or not enabled():
            return "", ()
        moment = now or _now()
        apply_answer(db, user_id, message, moment, last_assistant)
        conditions = load(db, user_id)
        if not conditions:
            return "", ()
        confirmed = [c.name for c in conditions if c.confirmed]
        unconfirmed = [c for c in conditions if not c.confirmed]
        lines = ["[USER_CONDITIONS] (what you already know - never ask the user what they have been diagnosed with)"]
        if confirmed:
            lines.append("Confirmed (a doctor diagnosed it, or the user's own lab sheet supports it): " + "; ".join(confirmed) + ". Give condition-specific guidance for these.")
        if unconfirmed:
            lines.append(
                "Stated by the user but NOT confirmed: " + "; ".join(c.name for c in unconfirmed) + ". Treat them as what the user says, never as a diagnosis: "
                "give only general, safe advice for them, and never state or imply a diagnosis."
            )
        ledger = _ledger(db, user_id)
        ask = _next_to_ask(ledger, conditions, moment)
        if ask is not None:
            _mark_asked(db, user_id, ask, moment)
            lines.append(
                f"[ASK_ONCE] After helping with what the user just said, ask ONE short question: has a doctor diagnosed «{ask.name}»? "
                "and, if they have a lab sheet or a prescription, they may attach it so you can confirm it. Do not ask anything else about it now."
            )
        return "\n".join(lines), tuple(c.name for c in conditions)
    except Exception:  # noqa: BLE001
        logger.info("condition_ledger_hint_failed")
        return "", ()
