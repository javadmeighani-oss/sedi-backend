# backend.app.services.i7.health_episodes
"""R-178: ONE dated episode log for «something happened to the user's health» - a symptom told with a medicine pack, a lab value outside its range, a
medicine the user took for a complaint. Every kind uses the same record, so Sedi can answer «is this common for THIS user, and why?» and read early signals
(recurrence, persistence) from continuous behaviour (R-178 am.1: medicines AND labs, one engine, no per-medicine / per-test code).

Storage = I6 ``medical.episode_log`` (machine JSON, newest 40, consent-gated, fail-open, vocabulary-only memory-contract key) PLUS one readable line per
episode in ``medical.symptom_episodes`` (the existing list fact the status report, care state and chat context already read).
Signals are deterministic rules - never a diagnosis, never a medicine change."""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any, Optional

logger = logging.getLogger(__name__)

LOG_DOMAIN, LOG_KEY = "medical", "episode_log"
READABLE_DOMAIN, READABLE_KEY = "medical", "symptom_episodes"
MAX_EPISODES = 40
RECUR_DAYS, RECUR_COUNT = 14, 3  # three of the same complaint within two weeks
MONTH_DAYS, MONTH_COUNT = 30, 4  # or four within a month
PROLONGED_DAYS = 3  # reported «not better» and still open this many days later
KINDS = ("symptom", "lab")
_FIELDS = ("on", "a", "b", "c", "s", "h", "o", "m", "v", "i")  # onset, associated signs, before, cause, severity, hypothesis, outcome, medicine, value, document id


def _today() -> date:
    return date.today()


def _load(db: Any, user_id: int) -> list[dict]:
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        for row in list_facts_readonly_or_empty(db, int(user_id), domain=LOG_DOMAIN):
            if row.key == LOG_KEY:
                raw = row.value_json
                val = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(val, list):
                    return [e for e in val if isinstance(e, dict) and e.get("d") and e.get("k") and e.get("t")]
    except Exception:  # noqa: BLE001
        logger.info("health_episodes_read_failed")
    return []


def entries(db: Any, user_id: int) -> list[dict]:
    """Every recorded episode, oldest first (empty on no memory / no consent / any problem)."""
    return sorted(_load(db, user_id), key=lambda e: str(e.get("d")))


def _day(e: dict) -> Optional[date]:
    try:
        return date.fromisoformat(str(e.get("d")))
    except ValueError:
        return None


def _same(e: dict, kind: str, topic: str) -> bool:
    return e.get("k") == kind and str(e.get("t")) == topic


def count_within(rows: list[dict], kind: str, topic: str, days: int, today: Optional[date] = None) -> int:
    """Episodes of the same kind + topic on DISTINCT days within the last ``days`` days (today included)."""
    now = today or _today()
    seen = {d for e in rows if _same(e, kind, topic) and (d := _day(e)) is not None and 0 <= (now - d).days < days}
    return len(seen)


def known_before(db: Any, user_id: int, kind: str, topic: str, days: int = 90, today: Optional[date] = None) -> int:
    """How many EARLIER days (not today) the user already had this - what memory already knows, so Sedi never asks it again (R-170)."""
    now = today or _today()
    seen = {d for e in _load(db, user_id) if _same(e, kind, topic) and (d := _day(e)) is not None and 0 < (now - d).days <= days}
    return len(seen)


def record(db: Any, user_id: int, kind: str, topic: str, *, line: str = "", today: Optional[date] = None, doc: str = "", **fields: Any) -> bool:
    """Add the episode. The SAME observation is updated, never duplicated: the same kind + topic on the same day, or - for a document - the same document id
    whatever day it is read again (Codex P1, PR 296: opening one lab sheet on two days is ONE test). ``line`` = the readable sentence for ``symptom_episodes``.
    Nothing is written when nothing changed. Consent-gated and fail-open: False when nothing could be stored."""
    try:
        if db is None or not user_id or kind not in KINDS or not (topic or "").strip():
            return False
        from backend.app.services.i6.memory_writes import write_fact

        now = (today or _today()).isoformat()
        topic = " ".join(topic.split())[:60]
        rows = _load(db, user_id)
        doc = str(doc or "")[:40]
        if doc:
            mine = next((e for e in rows if _same(e, kind, topic) and e.get("i") == doc), None)
        else:
            mine = next((e for e in rows if e.get("d") == now and _same(e, kind, topic)), None)
        changed = mine is None
        if mine is None:
            mine = {"d": now, "k": kind, "t": topic}
            if doc:
                mine["i"] = doc
            rows.append(mine)
        for key, value in fields.items():
            if key in _FIELDS and value not in (None, "") and mine.get(key) != str(value)[:80]:
                mine[key] = str(value)[:80]
                changed = True
        if changed:
            rows = sorted(rows, key=lambda e: str(e.get("d")))[-MAX_EPISODES:]
            write_fact(db, int(user_id), LOG_DOMAIN, LOG_KEY, rows, source="chat", sensitivity_class="high", commit=True)
        if line:
            _readable(db, int(user_id), line)
        return True
    except Exception:  # noqa: BLE001 - ConsentDenied, no table, anything: the conversation goes on
        logger.info("health_episodes_write_failed")
        return False


def doc_episodes(db: Any, user_id: int, kind: str, doc: str) -> list[dict]:
    """The episodes recorded from ONE document (empty without an id)."""
    return [e for e in _load(db, user_id) if doc and e.get("k") == kind and e.get("i") == str(doc)[:40]]


def _readable(db: Any, user_id: int, line: str) -> None:
    from backend.app.services.candidate_promotion_service import _merge_list_value
    from backend.app.services.i6.memory_writes import write_fact

    try:
        value = _merge_list_value(db, user_id, READABLE_DOMAIN, READABLE_KEY, " ".join(line.split())[:300])
        write_fact(db, user_id, READABLE_DOMAIN, READABLE_KEY, value, source="chat", provenance_class="USER_STATED", commit=True)
    except Exception:  # noqa: BLE001
        logger.info("health_episodes_readable_failed")


def set_outcome(db: Any, user_id: int, medicine: str, outcome: str, today: Optional[date] = None) -> bool:
    """«better» / «not_better» on the newest episode that was told with this medicine (the 12 h / next-day answer)."""
    try:
        rows = _load(db, user_id)
        mine = [e for e in rows if (e.get("m") or "").strip().lower() == (medicine or "").strip().lower() and e.get("k") == "symptom"]
        if not mine or outcome not in ("better", "not_better"):
            return False
        mine[-1]["o"] = outcome
        from backend.app.services.i6.memory_writes import write_fact

        write_fact(db, int(user_id), LOG_DOMAIN, LOG_KEY, sorted(rows, key=lambda e: str(e.get("d"))), source="chat", sensitivity_class="high", commit=True)
        return True
    except Exception:  # noqa: BLE001
        logger.info("health_episodes_outcome_failed")
        return False


def signals(rows: list[dict], kind: str, topic: str, today: Optional[date] = None) -> list[tuple[str, dict]]:
    """Early-detection signals for ONE topic, from the user's own recorded behaviour (R-178 M3, deterministic):
    * ``recurring``  - the same complaint on 3 distinct days in 14 days (or 4 in 30);
    * ``persisting`` - the same lab value outside its range on 2+ distinct days;
    * ``prolonged``  - an episode reported «not better» and still the newest one 3+ days later."""
    now = today or _today()
    out: list[tuple[str, dict]] = []
    if kind == "symptom":
        n14 = count_within(rows, kind, topic, RECUR_DAYS, now)
        n30 = count_within(rows, kind, topic, MONTH_DAYS, now)
        if n14 >= RECUR_COUNT:
            out.append(("recurring", {"n": n14, "days": RECUR_DAYS}))
        elif n30 >= MONTH_COUNT:
            out.append(("recurring", {"n": n30, "days": MONTH_DAYS}))
        mine = sorted((e for e in rows if _same(e, kind, topic)), key=lambda e: str(e.get("d")))
        if mine and mine[-1].get("o") == "not_better":
            d = _day(mine[-1])
            if d is not None and (now - d).days >= PROLONGED_DAYS:
                out.append(("prolonged", {"days": (now - d).days}))
    elif kind == "lab":
        n = count_within(rows, kind, topic, 365, now)
        if n >= 2:
            out.append(("persisting", {"n": n}))
    return out
