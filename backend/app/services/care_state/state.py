"""R-108 / R-074 step 2 - the ONE typed read contract for «what is going on in this user's care right now» (the care view of Sedi's brain).

The brain is three stores read through different owners: I6 facts (complaints, episodes), I10 (follow-up chains, the done / not-done
ledger) and the user's events (appointments) + medicines. Before this module every consumer re-counted and re-interpreted them
(``journey._journey_open``, ``guide.open_care_follow_ups``, the status report ...), so chat, notifications and reports could disagree
(chat says «nothing is wrong» while an acute follow-up is open).

``CareState`` is the deterministic, frozen, read-only view they share (the sibling of ``UserState`` for «who is this user»):
  * built ONLY through the owners that hold the data (``i6.memory_writes`` consent-gated reader, ``i10.commitment_followup`` public
    reads, ``UserEvent``, ``user_medication_service``) - no new store, no schema, no write path;
  * memory-read consent gates everything (no consent -> an empty state, nothing read);
  * fail-open per section; ``get_care_state`` returns None only when nothing at all could be read.
A guard test lists the consumers; new code that needs the care picture uses ``get_care_state`` / ``summary_line``.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.app import sedi_copy

logger = logging.getLogger(__name__)

MAX_EVENTS = 3
MAX_ISSUES = 3  # R-114: the primary issue first, then the user's other stated concerns (a person can bring two problems)
RESOLVED_WINDOW = timedelta(days=7)
_STATUS_NOTE_KEYS = {"better": "journey.status_note.better", "worse": "journey.status_note.worse"}
_LANGS = ("fa", "ar", "en")


@dataclass(frozen=True)
class CareIssue:
    text: str
    status: str = "open"  # open | better | worse (from the user's own later «it got better / worse»)


@dataclass(frozen=True)
class CareFollowUp:
    kind: str  # journey | commitment
    tier: Optional[str] = None  # acute | soon | routine (journey only)
    next_due: Optional[datetime] = None  # naive UTC
    attempt: int = 1


@dataclass(frozen=True)
class CareEvent:
    title: str
    starts_at: datetime


@dataclass(frozen=True)
class CareState:
    user_id: int
    consent: bool = True
    issues: tuple[CareIssue, ...] = ()
    follow_ups: tuple[CareFollowUp, ...] = ()
    events: tuple[CareEvent, ...] = ()
    medications: int = 0
    resolved_recent: int = 0
    home_city: Optional[str] = None  # R-114: the user's own stated residence (I6 social.home_city / home_area) - never asked again
    home_area: Optional[str] = None
    preferences: tuple = ()  # R-124: ((field, ((slot, text), …)), …) - what the user told Sedi about pool / gym / salon …
    household: Optional[str] = None  # R-124: «مجرد است», «فرزند ندارد», «با همسرم زندگی می‌کند» (I6 social.household_context)
    conditions: tuple = ()  # R-153: ((name, status), ...) - what the user said about their diseases and how it is verified (stated / doctor_confirmed / document_supported)
    programme_plan: tuple = ()  # R-166: one content line per ACTIVE programme (days, time, moves / meals) - notifications, openers and reports read the same plan
    programmes: tuple = ()  # R-149: the titles of the user's ACTIVE exercise / nutrition programmes (I8 store) - every consumer can continue them

    @property
    def has_open_journey(self) -> bool:
        return any(f.kind == "journey" for f in self.follow_ups)

    @property
    def is_acute(self) -> bool:
        return any(f.kind == "journey" and f.tier == "acute" for f in self.follow_ups)

    @property
    def is_empty(self) -> bool:
        return not (self.issues or self.follow_ups or self.events or self.medications or self.resolved_recent)


def _clip(text: Any, limit: int = 90) -> str:
    return " ".join(str(text or "").split())[:limit].strip()


def _status_of(note: str) -> Optional[str]:
    """«better» / «worse» when ``note`` is one of the catalog status notes the care journey writes (any language)."""
    flat = _clip(note, 200)
    for status, key in _STATUS_NOTE_KEYS.items():
        for lang in _LANGS:
            base = _clip(sedi_copy.t(key, lang), 200)
            if flat == base or flat.startswith(base + " ·"):  # the journey writes «note · YYYY-MM-DD»
                return status
    return None


def _items(value: Any) -> list[str]:
    raw = list(value) if isinstance(value, (list, tuple)) else ([value] if isinstance(value, str) and value.strip() else [])
    return [t for t in (_clip(i) for i in raw) if t]


def _issues(db: Any, user_id: int) -> tuple[CareIssue, ...]:
    """The user's primary open complaint: the stated concern (else the newest episode) and where it stands now."""
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        concerns: list[str] = []
        episodes: list[str] = []
        for row in list_facts_readonly_or_empty(db, user_id) or []:
            if (row.domain, row.key) not in (("medical", "health_concerns"), ("medical", "symptom_episodes")):
                continue
            try:
                value = json.loads(row.value_json)
            except Exception:  # noqa: BLE001
                continue
            (concerns if row.key == "health_concerns" else episodes).extend(_items(value))
        status = "open"
        story: list[str] = []
        for note in episodes:  # chronological: a status note describes the story BEFORE it; a later story line starts «open» again
            marked = _status_of(note)
            if marked:
                if story or concerns:  # the stated concern is the story the note is about
                    status = marked
            else:
                story.append(note)
                status = "open"  # a new statement is not yet reported better/worse (Codex P2, PR 202)
        text = concerns[0] if concerns else (story[-1] if story else "")
        if not text:
            return ()
        others = [c for c in concerns[1:] if c != text][: MAX_ISSUES - 1]
        return (CareIssue(text=text, status=status), *(CareIssue(text=c) for c in others))
    except Exception:  # noqa: BLE001
        logger.exception("[R-108] care issues not read")
        return ()


def _home(db: Any, user_id: int) -> tuple[Optional[str], Optional[str]]:
    """(area, city) the user stated about where they live (I6 social facts, consent-gated reader), else (None, None)."""
    try:
        from backend.app.services.i6.memory_writes import list_facts_readonly_or_empty

        found: dict[str, str] = {}
        for row in list_facts_readonly_or_empty(db, user_id) or []:
            if row.domain == "social" and row.key in ("home_area", "home_city"):
                try:
                    value = json.loads(row.value_json)
                except Exception:  # noqa: BLE001
                    continue
                text = _clip(value if isinstance(value, str) else "", 60)
                if text:
                    found[row.key] = text
        return found.get("home_area"), found.get("home_city")
    except Exception:  # noqa: BLE001
        return None, None


def _follow_ups(db: Any, user_id: int) -> tuple[CareFollowUp, ...]:
    try:
        from backend.app.services.i10 import commitment_followup as cf

        rows = cf.open_follow_ups(db, user_id)
        return tuple(
            CareFollowUp(kind=r["kind"], tier=r.get("tier"), next_due=r.get("due_at"), attempt=int(r.get("attempt") or 1)) for r in rows
        )
    except Exception:  # noqa: BLE001
        return ()


def _events(db: Any, user_id: int, now: datetime) -> tuple[CareEvent, ...]:
    try:
        from backend.app import models

        rows = (
            db.query(models.UserEvent)
            .filter(models.UserEvent.user_id == user_id, models.UserEvent.status == "scheduled", models.UserEvent.starts_at >= now)
            .order_by(models.UserEvent.starts_at.asc())
            .limit(MAX_EVENTS)
            .all()
        )
        return tuple(CareEvent(title=_clip(r.title, 80), starts_at=r.starts_at) for r in rows if _clip(r.title, 80))
    except Exception:  # noqa: BLE001
        return ()


def _medications(db: Any, user_id: int) -> int:
    try:
        from backend.app.services.user_medication_service import list_user_medications

        return len(list_user_medications(db, user_id))
    except Exception:  # noqa: BLE001
        return 0


def _resolved(db: Any, user_id: int, now: datetime) -> int:
    try:
        from backend.app.services.i10 import commitment_followup as cf

        return int(cf.resolved_journeys_since(db, user_id, now - RESOLVED_WINDOW))
    except Exception:  # noqa: BLE001
        return 0


def _has_read_consent(db: Any, user_id: int) -> bool:
    try:
        from backend.app.services.i6.consent_service import PERM_READ, has_permission_readonly

        return bool(has_permission_readonly(db, user_id, PERM_READ))
    except Exception:  # noqa: BLE001
        return False


def _household(db: Any, user_id: int) -> Optional[str]:
    try:
        from backend.app.services.i6.memory_writes import get_readonly_fact_or_none

        fact = get_readonly_fact_or_none(db, user_id, "social", "household_context")
        value = json.loads(fact.value_json) if fact is not None and fact.value_json else None
        return _clip(value, 60) if isinstance(value, str) and value.strip() else None
    except Exception:  # noqa: BLE001
        return None


def _conditions(db: Any, user_id: int) -> tuple:
    try:
        from backend.app.services.care_state import conditions as _c

        return tuple((c.name, c.status) for c in _c.load(db, user_id))
    except Exception:  # noqa: BLE001
        return ()


def _programmes(db: Any, user_id: int) -> tuple:
    try:
        from backend.app.services.i8 import programmes as pg

        return tuple(_clip(c["title"], 60) for c in pg.list_programmes(db, user_id)[:3] if c.get("status") == "active")
    except Exception:  # noqa: BLE001
        return ()


def _programme_plan(db: Any, user_id: int) -> tuple:
    try:
        from backend.app.services.i8 import programmes as pg

        return tuple(_clip(line, 320) for line in pg.content_lines(db, user_id)[:3])
    except Exception:  # noqa: BLE001
        return ()


def get_care_state(db: Any, user_id: int, *, now: Optional[datetime] = None) -> Optional[CareState]:
    """The user's care state through its owners; an empty state without memory-read consent; None when ``db`` is missing or on error."""
    if db is None:
        return None
    try:
        moment = now or datetime.utcnow()
        if not _has_read_consent(db, user_id):
            return CareState(user_id=user_id, consent=False)
        area, city = _home(db, user_id)
        from backend.app.services.care_journey import preferences as _prefs

        prefs = tuple((f, tuple(sorted(s.items()))) for f, s in sorted(_prefs.read(db, user_id).items()))
        return CareState(
            conditions=_conditions(db, user_id),
            preferences=prefs,
            household=_household(db, user_id),
            programmes=_programmes(db, user_id),
            programme_plan=_programme_plan(db, user_id),
            user_id=user_id,
            consent=True,
            home_area=area,
            home_city=city,
            issues=_issues(db, user_id),
            follow_ups=_follow_ups(db, user_id),
            events=_events(db, user_id, moment),
            medications=_medications(db, user_id),
            resolved_recent=_resolved(db, user_id, moment),
        )
    except Exception:  # noqa: BLE001 - every consumer already degrades without it
        logger.exception("[R-108] care state not built")
        return None


def summary_line(state: Optional[CareState], language: Optional[str] = None) -> str:
    """One deterministic line (catalog text, no model) for chat / notification / report consumers; «» when there is nothing to say."""
    if state is None or not state.consent:
        return ""
    raw = str(language or "").strip().lower()
    lang = next((c for c in _LANGS if raw.startswith(c)), "fa")
    parts: list[str] = []
    for issue in state.issues[:1]:
        parts.append(sedi_copy.t(f"care_state.issue.{issue.status}", lang, text=issue.text))
    if state.follow_ups:
        parts.append(sedi_copy.t("care_state.followup", lang))
    for event in state.events[:1]:
        parts.append(sedi_copy.t("care_state.event", lang, title=event.title))
    if state.resolved_recent:
        parts.append(sedi_copy.t("care_state.resolved", lang, n=state.resolved_recent))
    for title in state.programmes[:1]:
        parts.append(sedi_copy.t("care_state.programme", lang, title=title))
    return " · ".join(parts)
