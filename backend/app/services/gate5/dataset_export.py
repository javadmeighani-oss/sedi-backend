"""R-181: versioned, consent-filtered DATASET EXPORT - the one place where what Sedi stores becomes a dataset for later development (evaluation sets, and
one day her own training). Owner: gate5 ML ops (it already holds the model registry whose ``training_dataset`` field names the dataset a model came from).

Design (Javad's approved defaults, 2026-12-11):
  * EXTENSIBLE: every data source is one ``DatasetSource`` registered in ``SOURCES``; a later version adds a source by registering it - no change here.
  * STRUCTURED ONLY in v1: ids / codes / counts / dates / public web facts; NEVER the user's free text, name, phone, e-mail or address (raw redacted chat
    is a later decision after a privacy review).
  * CONSENT: a source that touches a user's own records is read only for users with an active MEMORY consent (the only consent in the profile; R-181 am.2:
    dataset use is a sub-set of memory); revoking it removes the user from every later snapshot. Library findings carry only the pseudonymous requester (R-180).
  * PSEUDONYMS: users appear only as ``u-…`` (``health_research_store.requester_ref``, the same scheme as the library) - the raw id never leaves.
  * VERSIONED + VERIFIABLE: a snapshot is a folder of JSONL files + ``manifest.json`` (schema version, row counts, SHA-256 per file, consent filter, flags).
  * ENCRYPTED + K-ANONYMOUS (R-181 debts): files are Fernet-encrypted at rest (key: SEDI_DATASET_KEY or derived from the server secret); user-level sources are withheld
    when fewer than SEDI_DATASET_K_MIN (default 5) users are in the snapshot.
  * SERVER-ONLY: files go to ``SEDI_DATASET_DIR`` on the server; there is no download route. Admin-only, flag ``SEDI_GATE5_DATASET_EXPORT_ENABLED`` (default OFF).
  * FAIL-SAFE: one failing source is reported in the manifest and never stops the others; the export never touches live data (read-only queries)."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "r181-v1"
DEFAULT_DIR = "data/datasets"
MAX_ROWS_PER_SOURCE = 50000
DEFAULT_K_MIN = 5  # DEBT-R181-7: user-level sources are withheld when fewer users than this are in the snapshot (re-identification guard)
_ID = re.compile(r"^ds-\d{8}T\d{6}Z-[0-9a-f]{6}$")
_FREE_TEXT_GUARD = re.compile(r"(?:https?://\S+|\b[\w.+-]+@[\w-]+\.[\w.]+\b|\+?\d[\d\s().-]{6,}\d)")


@dataclass(frozen=True)
class DatasetSource:
    key: str
    description: str
    needs_consent: bool  # True = reads a user's own records: only users with an active memory consent
    pii_level: str  # "none" (public / aggregated) | "pseudonymous" (a u-… reference + coded fields)
    read: Callable[[Any, Optional[set]], Iterable[dict]]  # (db, allowed user ids or None) -> rows


SOURCES: dict[str, DatasetSource] = {}


def register(source: DatasetSource) -> None:
    """A later Sedi version adds a data source here; nothing else in this module changes."""
    SOURCES[source.key] = source


def enabled() -> bool:
    from backend.app.services.gate5.ml_flags import dataset_export_enabled

    return dataset_export_enabled()


def base_dir() -> Path:
    return Path(os.getenv("SEDI_DATASET_DIR", DEFAULT_DIR))


def scrub(value: Any) -> Any:
    """Last line of defence: a string that looks like a link, an e-mail or a phone number is dropped from every exported field."""
    if isinstance(value, str):
        return "" if _FREE_TEXT_GUARD.search(value) else value
    return value


def k_min() -> int:
    try:
        return max(1, int(os.getenv("SEDI_DATASET_K_MIN", str(DEFAULT_K_MIN))))
    except ValueError:
        return DEFAULT_K_MIN


def _cipher():
    """DEBT-R181-2: encryption at rest. Fernet with ``SEDI_DATASET_KEY`` when set, otherwise a key derived (HKDF-SHA256) from the server's existing signing secret;
    None when no key material or no library is available (then the files are written plain, 0600, and the manifest says so)."""
    try:
        from cryptography.fernet import Fernet

        raw = os.getenv("SEDI_DATASET_KEY", "")
        if raw:
            return Fernet(raw.encode("utf-8"))
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        from backend.app.core.security import SECRET_KEY

        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"sedi-dataset-export-v1").derive(str(SECRET_KEY).encode("utf-8"))
        return Fernet(base64.urlsafe_b64encode(key))
    except Exception:  # noqa: BLE001
        return None


def read_rows(dataset_id: str, source: str, directory: Optional[Path] = None) -> Iterable[dict]:
    """The rows of one source of a snapshot (decrypted when the snapshot is encrypted) - the one way a later training job reads a dataset. Admin/server side only."""
    if not _ID.match(dataset_id or ""):
        raise ValueError("bad_id")
    folder = (directory or base_dir()) / dataset_id
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    entry = next((x for x in manifest["sources"] if x["source"] == source and x.get("file")), None)
    if entry is None:
        return
    cipher = _cipher() if manifest.get("encryption") == "fernet" else None
    if manifest.get("encryption") == "fernet" and cipher is None:
        raise PermissionError("dataset_key_unavailable")
    with (folder / entry["file"]).open("rb") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads((cipher.decrypt(line) if cipher else line).decode("utf-8"))


def consented_user_ids(db: Any) -> set:
    """Users with an ACTIVE MEMORY consent - the one consent the profile shows (Javad, R-181 am.2: the dataset use is a sub-set of the memory consent).
    Read-only; unknown = not consented. Revoking the memory consent removes the user from every later snapshot."""
    from backend.app import models
    from backend.app.services.i6 import consent_service as cs

    ids = {r[0] for r in db.query(models.UserConsent.subject_user_id).filter(
        models.UserConsent.consent_type == cs.MEMORY_CONSENT_TYPE, models.UserConsent.purpose == cs.MEMORY_PURPOSE,
        models.UserConsent.status == "active").all()}
    return {uid for uid in ids if cs.has_permission_readonly(db, uid, cs.PERM_READ)}


def _ref(user_id: Any) -> str:
    from backend.app.services.i5.health_research_store import requester_ref

    return requester_ref(user_id)


# ---- the sources of schema r181-v1 ---------------------------------------------------------------------------------------------------------------------
def _library_findings(db: Any, allowed: Optional[set]) -> Iterable[dict]:
    """What Sedi's searches stored in the knowledge library: the public finding, its site, who asked (pseudonym) and why (code)."""
    from backend.app import models

    q = (db.query(models.KnowledgeUnit, models.KnowledgeProvenance)
         .join(models.KnowledgeProvenance, models.KnowledgeProvenance.knowledge_unit_id == models.KnowledgeUnit.id)
         .filter(models.KnowledgeProvenance.retrieval_method.isnot(None), models.KnowledgeUnit.topic_taxonomy.like("web_research/%"))
         .order_by(models.KnowledgeUnit.id).limit(MAX_ROWS_PER_SOURCE))
    for ku, prov in q.all():
        try:
            meta = json.loads(prov.attribution_data or "{}")
        except (ValueError, TypeError):
            meta = {}
        yield {
            "unit": ku.canonical_unit_id, "domain": ku.domain, "topic": scrub(ku.disease_or_health_condition), "language": ku.language,
            "statement": scrub(ku.normalized_statement), "site": meta.get("site", ""), "tier": meta.get("tier"), "observed": meta.get("observed_date", ""),
            "requested_by": meta.get("requested_by", ""), "reason": meta.get("reason", ""), "review_state": ku.review_state,
            "eligibility": ku.runtime_eligibility, "created": ku.created_at.isoformat() if getattr(ku, "created_at", None) else "",
        }


def _notification_outcomes(db: Any, allowed: Optional[set]) -> Iterable[dict]:
    """How users reacted to Sedi's notifications: the notification family, the action and the bounded reason code - never its text."""
    from backend.app import models

    if not allowed:
        return
    q = (db.query(models.NotificationFeedback, models.Notification)
         .join(models.Notification, models.Notification.id == models.NotificationFeedback.notification_id)
         .filter(models.NotificationFeedback.user_id.in_(allowed)).order_by(models.NotificationFeedback.id).limit(MAX_ROWS_PER_SOURCE))
    for fb, n in q.all():
        try:
            reason = (json.loads(fb.meta_json or "{}") or {}).get("reason", "")
        except (ValueError, TypeError):
            reason = ""
        from backend.app.services.i10.interaction_vocabulary import BOUNDED_DISLIKE_REASONS

        # Codex P1, PR 302: only the closed reason vocabulary leaves; a free-text reason becomes «other» (never exported, never scrubbed-and-kept)
        reason = reason if isinstance(reason, str) and reason in BOUNDED_DISLIKE_REASONS else ("other" if reason else "")
        yield {"user": _ref(fb.user_id), "family": n.category or n.type, "template": n.template_key or "", "channel": n.channel or "", "language": n.language or "",
               "action": fb.action, "reason": reason, "at": fb.created_at.isoformat() if fb.created_at else ""}


def _care_follow_ups(db: Any, allowed: Optional[set]) -> Iterable[dict]:
    """The outcome of the care follow-ups Sedi opened: kind, status, how long it took - never the title or description."""
    from backend.app import models

    if not allowed:
        return
    q = db.query(models.CareFollowUpTask).filter(models.CareFollowUpTask.user_id.in_(allowed)).order_by(models.CareFollowUpTask.id).limit(MAX_ROWS_PER_SOURCE)
    for t in q.all():
        took = (t.updated_at - t.created_at).total_seconds() if t.updated_at and t.created_at else None
        yield {"user": _ref(t.user_id), "kind": t.source, "status": t.status, "created": t.created_at.isoformat() if t.created_at else "",
               "seconds_to_update": int(took) if took is not None else None, "linked_recommendation": bool(t.linked_recommendation_id)}


_OUTCOMES = frozenset({"better", "not_better"})
_SEVERITY = re.compile(r"^(?:\d{1,2}/10|mild|moderate|severe)$")


def _episode_topic(kind: str, topic: str) -> str:
    """Codex P1, PR 303: a closed vocabulary, never user-authored text. Symptom topics are the interview's own categories; a lab topic is the lab's NAME as
    read from a document, so it is not exported (kind «lab» alone)."""
    if kind != "symptom":
        return ""
    from backend.app.services.medication_care import medicine_answer as ma

    return topic if topic in {c[0] for c in ma._CATEGORIES} else "other"


def _episode_signs(raw: str) -> str:
    from backend.app.services.medication_care import symptom_dialogue as sd

    return ",".join(x for x in (t.strip() for t in str(raw or "").split(",")) if x in sd._SIGNS)


def _health_episodes(db: Any, allowed: Optional[set]) -> Iterable[dict]:
    """ADVICE -> OUTCOME, medicine / symptom / lab: the dated episodes Sedi recorded (I7 episode log, read through its owner and the memory consent). EVERY field
    is a code from a closed vocabulary (Codex P1, PR 303): kind, symptom category, sign codes, severity code, how it ended, registry medicine. Never the onset
    phrase, cause, hypothesis, value, lab name or document id (user-authored or document text)."""
    from backend.app.services.i7 import health_episodes as he
    from backend.app.services.medication_care import otc_knowledge

    for uid in sorted(allowed or ()):
        for e in he.entries(db, uid):
            kind = str(e.get("k") or "")
            if kind not in he.KINDS:
                continue
            med = str(e.get("m") or "")
            entry = otc_knowledge.find("", med) if med else None
            severity = str(e.get("s") or "")
            outcome = str(e.get("o") or "")
            yield {"user": _ref(uid), "kind": kind, "topic": _episode_topic(kind, str(e.get("t") or "")), "date": e.get("d"),
                   "signs": _episode_signs(e.get("a")), "severity": severity if _SEVERITY.match(severity) else "", "outcome": outcome if outcome in _OUTCOMES else "",
                   "medicine": (entry.key if entry is not None else ("other" if med else ""))}


def _medication_adherence(db: Any, allowed: Optional[set]) -> Iterable[dict]:
    """ADVICE -> OUTCOME, medicine reminders: per dose the state, the hour, the time to confirm and the confirmation channel - never the medicine name."""
    from backend.app import models

    if not allowed:
        return
    q = db.query(models.MedicationDoseOccurrence).filter(models.MedicationDoseOccurrence.user_id.in_(allowed)).order_by(models.MedicationDoseOccurrence.id).limit(MAX_ROWS_PER_SOURCE)
    for o in q.all():
        took = (o.confirmed_at - o.scheduled_for).total_seconds() if o.confirmed_at and o.scheduled_for else None
        yield {"user": _ref(o.user_id), "state": o.state, "scheduled": o.scheduled_for.isoformat() if o.scheduled_for else "",
               "seconds_to_confirm": int(took) if took is not None else None, "source": o.confirmation_source or "", "from_notification": bool(o.source_notification_id)}


def _plan_action_outcomes(db: Any, allowed: Optional[set]) -> Iterable[dict]:
    """ADVICE -> OUTCOME, nutrition / exercise / routine plans: the I8 action's domain, type and final status - never its summary text."""
    from backend.app import models

    if not allowed:
        return
    q = db.query(models.I8OperationalPlanAction).filter(models.I8OperationalPlanAction.user_id.in_(allowed)).order_by(models.I8OperationalPlanAction.id).limit(MAX_ROWS_PER_SOURCE)
    for a in q.all():
        took = (a.updated_at - a.created_at).total_seconds() if a.updated_at and a.created_at else None
        yield {"user": _ref(a.user_id), "domain": a.action_domain, "type": a.action_type, "status": a.status, "importance": a.advisory_importance or "",
               "safety": a.safety_state, "created": a.created_at.isoformat() if a.created_at else "", "seconds_to_update": int(took) if took is not None else None}


register(DatasetSource("library_findings", "Findings Sedi's searches stored in the knowledge library (public facts, who asked as a pseudonym, why as a code)", False, "pseudonymous", _library_findings))
register(DatasetSource("notification_outcomes", "User reactions to notifications (family, action, bounded reason code)", True, "pseudonymous", _notification_outcomes))
register(DatasetSource("health_episodes", "Advice -> outcome: dated symptom / lab episodes (signs, severity, how it ended, registry medicine)", True, "pseudonymous", _health_episodes))
register(DatasetSource("medication_adherence", "Advice -> outcome: per-dose reminder state, hour and time to confirm (no medicine name)", True, "pseudonymous", _medication_adherence))
register(DatasetSource("plan_action_outcomes", "Advice -> outcome: I8 plan action domain, type and final status (no text)", True, "pseudonymous", _plan_action_outcomes))
register(DatasetSource("care_follow_ups", "Outcomes of care follow-ups (kind, status, time to update)", True, "pseudonymous", _care_follow_ups))


# ---- the snapshot --------------------------------------------------------------------------------------------------------------------------------------
def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class _isolated:
    """A SAVEPOINT around one read: on PostgreSQL an error aborts the whole transaction unless it is rolled back to a savepoint (DEBT-R181-9).
    Without savepoint support (a plain fake session) it is a no-op."""

    def __init__(self, db: Any) -> None:
        self.db, self.sp = db, None

    def __enter__(self):
        try:
            self.sp = self.db.begin_nested()
        except Exception:  # noqa: BLE001
            self.sp = None
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.sp is not None:
            try:
                self.sp.rollback() if exc_type is not None else self.sp.commit()
            except Exception as err:  # noqa: BLE001
                # Codex P2, PR 303: releasing an aborted savepoint (an owner swallowed the database error) fails - roll back so the session is usable, and fail THIS source
                logger.info("dataset_export_savepoint_close_failed")
                try:
                    self.sp.rollback()
                except Exception:  # noqa: BLE001
                    pass
                if exc_type is None:
                    raise RuntimeError("source_savepoint_failed") from err
        return False


def build_snapshot(db: Any, sources: Optional[list] = None, *, now: Optional[datetime] = None, directory: Optional[Path] = None) -> dict:
    """Write one dataset snapshot and return its manifest. Raises PermissionError when the export flag is off."""
    if not enabled():
        raise PermissionError("dataset_export_disabled")
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    for _ in range(5):  # Codex P2, PR 302: two exports in the same second never collide (random suffix + retry)
        dataset_id = f"ds-{stamp}-{secrets.token_hex(3)}"
        folder = (directory or base_dir()) / dataset_id
        try:
            folder.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            continue
    else:
        raise RuntimeError("dataset_id_unavailable")
    wanted = [k for k in (sources or list(SOURCES)) if k in SOURCES]
    allowed = None
    try:
        with _isolated(db):
            allowed = consented_user_ids(db)
    except Exception:  # noqa: BLE001 - no consent information = no user-level source is exported
        logger.info("dataset_export_consent_unavailable")
        allowed = set()
    report = []
    cipher = _cipher()
    k = k_min()
    for key in wanted:
        src = SOURCES[key]
        suffix = ".jsonl.enc" if cipher else ".jsonl"
        path = folder / f"{key}{suffix}"
        entry: dict[str, Any] = {"source": key, "description": src.description, "needs_consent": src.needs_consent, "pii_level": src.pii_level}
        if src.needs_consent and len(allowed or ()) < k:  # DEBT-R181-7: too few users to export user-level rows without re-identification risk
            entry.update(rows=0, file=None, sha256=None, status="withheld_k", k_min=k)
            report.append(entry)
            continue
        try:
            count = 0
            contributors: set = set()
            with _isolated(db), path.open("wb") as fh:  # DEBT-R181-9: a database error in one source never poisons the next one's transaction
                for row in src.read(db, allowed if src.needs_consent else None):
                    line = json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")
                    fh.write((cipher.encrypt(line) if cipher else line) + b"\n")
                    count += 1
                    contributors.add(row.get("user"))
            if src.needs_consent and count and len(contributors) < k:  # the k-threshold counts THIS source's own contributors, not all consented users
                path.unlink(missing_ok=True)
                entry.update(rows=0, file=None, sha256=None, status="withheld_k", k_min=k)
                report.append(entry)
                continue
            entry.update(rows=count, file=path.name, sha256=_sha256(path), status="ok")
        except Exception as exc:  # noqa: BLE001 - one source failing never stops the others
            logger.info("dataset_export_source_failed")
            entry.update(rows=0, file=None, sha256=None, status="failed", error=type(exc).__name__)
            path.unlink(missing_ok=True)
        report.append(entry)
    manifest = {
        "dataset_id": dataset_id, "schema_version": SCHEMA_VERSION, "created_at": (now or datetime.now(timezone.utc)).isoformat(),
        "consented_users": len(allowed or ()), "k_min": k, "encryption": "fernet" if cipher else "none", "pseudonym_scheme": "u-+12hex salted SHA-256 (health_research_store.requester_ref)",
        "free_text": "excluded (structured fields only)", "sources": report,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    try:
        os.chmod(folder, 0o700)  # owner only (a no-op on Windows)
    except OSError:
        pass
    return manifest


def list_snapshots(directory: Optional[Path] = None, limit: int = 50) -> list:
    """The manifests of the snapshots on this server, newest first."""
    root = directory or base_dir()
    if not root.exists():
        return []
    out = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir() and _ID.match(p.name)), reverse=True)[:limit]:
        try:
            out.append(json.loads((folder / "manifest.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out


def verify_snapshot(dataset_id: str, directory: Optional[Path] = None) -> dict:
    """Re-hash every file of a snapshot against its manifest (a model that names this dataset can prove what it was trained on)."""
    if not _ID.match(dataset_id or ""):
        return {"ok": False, "error": "bad_id"}
    folder = (directory or base_dir()) / dataset_id
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": False, "error": "not_found"}
    bad = []
    for s in manifest.get("sources", []):
        if not s.get("file"):
            continue
        try:
            if _sha256(folder / s["file"]) != s.get("sha256"):
                bad.append(s["source"])
        except OSError:  # Codex P2, PR 302: a deleted / unreadable file is a failed verification of that source, not a server error
            bad.append(s["source"])
    return {"ok": not bad, "dataset_id": dataset_id, "mismatched": bad}
