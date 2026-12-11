# backend.app.services.i7.lab_why
"""R-178 am.1: the same «understand the WHY, record it, read the pattern» engine for LAB results (the sibling of ``medication_care.symptom_dialogue``).

``health_documents.analyse`` already lists what is outside its range and how a value moved since the previous sheet. This adds what was missing:
* every out-of-range value becomes a dated ``lab`` episode in ``health_episodes`` (same log as symptoms, so recurrence / persistence is read from one place);
* ONE question asks what changed before the test (food, sleep, medicines, health) and whether the value was outside its range before; the reply is understood
  (strict readers, no model), stored beside the value, and answered with what it means: a value that is outside its range AGAIN is a persisting pattern
  (a doctor's visit becomes important, Sedi follows the trend), a first time is compared at the next test.
Deterministic, consent-gated, fail-open; never a diagnosis, never a medicine change."""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Optional

from backend.app import sedi_copy
from backend.app.services.i7 import health_episodes as he
from backend.app.services.i8 import answer_meaning as am

logger = logging.getLogger(__name__)

MAX_TESTS = 3
MAX_CAUSE_WORDS = 40


def _topic(name: Any) -> str:
    return " ".join(am.norm(name).split())[:60]


def _test_day(doc_date: Any, today: Optional[date]) -> date:
    """The day of the TEST (the date printed on the sheet), never the day the sheet is opened; a missing / future date falls back to ``today``."""
    now = today or date.today()
    try:
        day = date.fromisoformat(str(doc_date or "")[:10])
        return day if day <= now else now
    except ValueError:
        return now


def open(db: Any, user_id: Optional[int], flagged: list[dict], lang: str = "fa", today: Optional[date] = None, doc_date: Any = "", doc_id: Any = None) -> bool:  # noqa: A001 - the module's verb
    """Record each out-of-range value as ONE lab episode of this document (test date + document id) and open the one «why» question. False = no question now:
    nothing flagged, no memory, the question was already answered, or another question of the user is open (never overwritten by merely opening a sheet)."""
    try:
        if db is None or not user_id:
            return False
        rows = [f for f in flagged if isinstance(f, dict) and str(f.get("name") or "").strip()][:MAX_TESTS]
        if not rows:
            return False
        doc = str(doc_id) if doc_id else ""
        day = _test_day(doc_date, today)
        if doc and any(e.get("c") or e.get("b") for e in he.doc_episodes(db, int(user_id), "lab", doc)):
            return False  # answered once; a sheet opened again does not ask again
        from backend.app.services.medication_care import pack_purpose as pk

        running = pk._read_draft(db, int(user_id))
        if running and running.get("step") not in ("lab_why", "status", "detail"):
            return False  # another conversation is open (a medicine interview, a reminder question ...): opening a document never takes it over
        names = []
        for f in rows:
            name = str(f["name"]).strip()
            value = " ".join(f"{f.get('value', '')} {f.get('unit') or ''} {f.get('flag') or ''}".split())
            if he.record(db, int(user_id), "lab", _topic(name), today=day, doc=doc, v=value):
                names.append(name)
        if not names:
            return False
        pk._write_draft(db, int(user_id), {"step": "lab_why", "tests": names, "date": day.isoformat(), "doc": doc})
        return True
    except Exception:  # noqa: BLE001 - consent denied / no memory: the card simply has no extra question
        logger.info("lab_why_open_failed")
        return False


def answer(db: Any, user_id: int, draft: dict, text: str, lang: str, today: Optional[date] = None) -> Optional[str]:
    """The reply to the «why» question, or None (not an answer: a greeting or an unrelated long message - the draft stays open for 24 h)."""
    try:
        from backend.app.services.interview import symptom_interview as si
        from backend.app.services.medication_care import pack_purpose as pk
        from backend.app.services.medication_care import symptom_dialogue as sd

        names = [str(n) for n in (draft.get("tests") or []) if str(n).strip()][:MAX_TESTS]
        if not names:
            pk._clear_draft(db, user_id)
            return None
        words = len(text.split())
        before = sd.read_before(text)
        if si.asks_new_topic(text):
            pk._clear_draft(db, user_id)
            return None
        if not before and (words < 2 or words > MAX_CAUSE_WORDS):
            return None
        cause = "" if before and words <= 4 else " ".join(text.split())[:80]
        unknown = bool(sd._UNKNOWN.search(am.norm(text)))
        day = _test_day(draft.get("date"), today)  # the episode of THIS test, whatever day the reply comes
        doc = str(draft.get("doc") or "")
        persisting = before == "yes"
        for name in names:
            he.record(db, user_id, "lab", _topic(name), today=day, doc=doc, b=before, c=("" if unknown else cause),
                      line=sedi_copy.t("episode.lab.line", lang, date=day.isoformat(), name=name, value=_value_of(db, user_id, name),
                                       before=sedi_copy.t(f"episode.before.{before}", lang) if before in ("yes", "first") else sedi_copy.t("episode.unknown", lang),
                                       cause=cause if cause and not unknown else sedi_copy.t("episode.unknown", lang)))
        rows = he.entries(db, user_id)
        persisting = persisting or any(sig == "persisting" for n in names for sig, _ in he.signals(rows, "lab", _topic(n), day))
        joined = ("، " if lang in ("fa", "ar") else ", ").join(names)
        parts = [sedi_copy.t("medpack.lab.why.repeat" if persisting else "medpack.lab.why.first", lang, names=joined)]
        if cause and not unknown and not (before and words <= 4):
            parts.insert(0, sedi_copy.t("medpack.ic.cause_noted", lang, cause=cause))
        pk._clear_draft(db, user_id)
        return "\n\n".join(parts)
    except Exception:  # noqa: BLE001
        logger.info("lab_why_answer_failed")
        return None


def _value_of(db: Any, user_id: int, name: str) -> str:
    for e in reversed(he.entries(db, user_id)):
        if e.get("k") == "lab" and e.get("t") == _topic(name) and e.get("v"):
            return str(e["v"])
    return ""
