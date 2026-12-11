"""R-181: learning consent (default off, own row, no migration) + the versioned, consent-filtered dataset export (extensible sources, structured only,
pseudonymous users, manifest + hashes, flag-gated, fail-safe). SQLite harness: the tables the export reads."""
import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import CheckConstraint, MetaData, create_engine
from sqlalchemy.orm import sessionmaker

from backend.app import models
from backend.app.services.gate5 import dataset_export as de
from backend.app.services.gate5 import ml_flags
from backend.app.services.i5 import health_research_store as hrs
from backend.app.services.i6 import consent_service as cs


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", future=True)
    names = ("User", "UserConsent", "UserConsentScope", "Notification", "NotificationFeedback", "CareFollowUpTask", "KnowledgeUnit", "KnowledgeProvenance",
             "GovernedSourceProfile", "UserPeriodSummary", "UserLifelongProfile", "UserMemoryFact", "Memory", "UserI7DerivedPattern", "UserMemoryExportJob")
    closure, todo = {}, [getattr(models, n).__table__ for n in names if hasattr(models, n)]
    while todo:  # the tables themselves plus every table they reference (so the foreign keys resolve)
        t = todo.pop()
        if t.name in closure:
            continue
        closure[t.name] = t
        todo.extend(fk.column.table for fk in t.foreign_keys)
    meta = MetaData()
    for t in closure.values():
        copy = t.to_metadata(meta)
        for c in [c for c in copy.constraints if isinstance(c, CheckConstraint)]:  # the Postgres-only regex checks cannot be created in SQLite
            copy.constraints.discard(c)
    meta.create_all(engine)
    session = sessionmaker(bind=engine, future=True)()
    for uid in (1, 2, 3):
        session.add(models.User(id=uid, name=f"User {uid}", secret_key="s", phone=f"+98912000000{uid}", preferred_language="fa"))
    session.commit()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def _flag(monkeypatch, tmp_path):
    monkeypatch.setenv("SEDI_GATE5_DATASET_EXPORT_ENABLED", "1")
    monkeypatch.setenv("SEDI_DATASET_DIR", str(tmp_path))


def _opt_in(db, uid):
    cs.grant_memory_consent(db, uid, commit=True)  # the one consent the profile shows; dataset use is a sub-set of it (R-181 am.2)


def _notification(db, uid, family="care", reason="wrong_timing", action="dislike"):
    n = models.Notification(user_id=uid, type="REMINDER", title="Take GELOPAIN at 9", body="PRIVATE BODY TEXT", category=family, template_key="t1", language="fa")
    db.add(n)
    db.flush()
    db.add(models.NotificationFeedback(notification_id=n.id, user_id=uid, action=action, meta_json=json.dumps({"reason": reason})))
    db.commit()


# ---- consent: ONLY the memory consent (Javad, R-181 am.2) ----------------------------------------------------------------------------------------------
def test_only_users_with_an_active_memory_consent_are_exportable(db):
    _opt_in(db, 1)
    assert de.consented_user_ids(db) == {1}  # users 2 and 3 never consented


def test_revoking_the_memory_consent_removes_the_user_from_later_snapshots(db):
    _opt_in(db, 1)
    _opt_in(db, 2)
    cs.revoke_memory_consent(db, 1)
    assert de.consented_user_ids(db) == {2}


def test_there_is_no_second_consent_to_manage():
    assert not hasattr(cs, "grant_learning_consent") and not hasattr(cs, "has_learning_consent")


# ---- the snapshot ----------------------------------------------------------------------------------------------------------------------------------
def _rows(manifest, tmp_path, key):
    entry = next(s for s in manifest["sources"] if s["source"] == key)
    path = tmp_path / manifest["dataset_id"] / entry["file"]
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_the_export_is_off_unless_the_flag_is_on(db, monkeypatch):
    monkeypatch.delenv("SEDI_GATE5_DATASET_EXPORT_ENABLED")
    assert ml_flags.dataset_export_enabled() is False
    with pytest.raises(PermissionError):
        de.build_snapshot(db)


def test_user_level_sources_contain_only_memory_consented_users_as_pseudonyms_and_no_text(db, tmp_path):
    _opt_in(db, 1)
    _notification(db, 1)
    _notification(db, 2)  # not consented
    manifest = de.build_snapshot(db, ["notification_outcomes"])
    rows = _rows(manifest, tmp_path, "notification_outcomes")
    assert len(rows) == 1 and rows[0]["user"] == hrs.requester_ref(1) and rows[0]["reason"] == "wrong_timing" and rows[0]["action"] == "dislike"
    blob = json.dumps(rows)
    assert "PRIVATE BODY TEXT" not in blob and "GELOPAIN" not in blob and "+9891200" not in blob and "User 1" not in blob and '"user": 1' not in blob


def test_no_consented_user_means_no_user_level_rows(db, tmp_path):
    _notification(db, 1)
    manifest = de.build_snapshot(db, ["notification_outcomes", "care_follow_ups"])
    assert all(s["rows"] == 0 and s["status"] == "ok" for s in manifest["sources"])


def test_care_follow_ups_export_kind_status_and_time_but_not_the_title(db, tmp_path):
    _opt_in(db, 1)
    t = models.CareFollowUpTask(user_id=1, title="Ask about my private knee", description="secret", status="done", source="commitment")
    t.created_at = datetime(2026, 12, 1, 9, 0)
    t.updated_at = t.created_at + timedelta(hours=5)
    db.add(t)
    db.commit()
    rows = _rows(de.build_snapshot(db, ["care_follow_ups"]), tmp_path, "care_follow_ups")
    assert rows[0]["kind"] == "commitment" and rows[0]["status"] == "done" and rows[0]["seconds_to_update"] == 5 * 3600
    assert "knee" not in json.dumps(rows) and "secret" not in json.dumps(rows)


def test_library_findings_need_no_consent_and_carry_only_the_pseudonymous_requester(db, tmp_path):
    hrs_flag = pytest.MonkeyPatch()
    hrs_flag.setenv(hrs.STORE_FLAG, "1")
    try:
        assert hrs.store_findings(db, "Ibuprofen", "en", [{"fact": "uses: pain relief", "source_url": "https://www.nhs.uk/x", "title": "T", "tier": 1}],
                                  lane="medicine", requested_by=1, reason="medicine_harms_question") == 1
    finally:
        hrs_flag.undo()
    rows = _rows(de.build_snapshot(db, ["library_findings"]), tmp_path, "library_findings")
    assert rows and rows[0]["requested_by"] == hrs.requester_ref(1) and rows[0]["reason"] == "medicine_harms_question" and rows[0]["site"] == "nhs.uk"
    assert rows[0]["eligibility"] != "ELIGIBLE" and "User 1" not in json.dumps(rows)


def test_free_text_that_looks_like_a_link_email_or_phone_is_dropped():
    assert de.scrub("see https://x.org/a") == "" and de.scrub("mail me a@b.org") == "" and de.scrub("call +98 912 345 6789") == "" and de.scrub("headache") == "headache"


def test_the_manifest_lists_counts_hashes_and_verifies(db, tmp_path):
    _opt_in(db, 1)
    _notification(db, 1)
    m = de.build_snapshot(db)
    assert m["schema_version"] == de.SCHEMA_VERSION and m["consented_users"] == 1 and {s["source"] for s in m["sources"]} == set(de.SOURCES)
    assert all(len(s["sha256"]) == 64 for s in m["sources"] if s["status"] == "ok")
    assert de.verify_snapshot(m["dataset_id"])["ok"] is True
    assert [x["dataset_id"] for x in de.list_snapshots()] == [m["dataset_id"]]
    f = tmp_path / m["dataset_id"] / "notification_outcomes.jsonl"
    f.write_text(f.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
    assert de.verify_snapshot(m["dataset_id"])["ok"] is False and de.verify_snapshot("../etc")["error"] == "bad_id"


def test_one_failing_source_never_stops_the_others(db, tmp_path, monkeypatch):
    def boom(db_, allowed):
        raise RuntimeError("x")
        yield  # pragma: no cover

    monkeypatch.setitem(de.SOURCES, "library_findings", de.DatasetSource("library_findings", "d", False, "none", boom))
    m = de.build_snapshot(db, ["library_findings", "care_follow_ups"])
    status = {s["source"]: s["status"] for s in m["sources"]}
    assert status == {"library_findings": "failed", "care_follow_ups": "ok"}
    assert not (tmp_path / m["dataset_id"] / "library_findings.jsonl").exists()


def test_a_later_version_adds_a_source_without_touching_the_export(db, tmp_path, monkeypatch):
    monkeypatch.setitem(de.SOURCES, "future_source", de.DatasetSource("future_source", "added by a later version", False, "none", lambda db_, allowed: [{"k": 1}]))
    m = de.build_snapshot(db, ["future_source"])
    assert _rows(m, tmp_path, "future_source") == [{"k": 1}]


def test_unknown_source_names_are_ignored(db):
    assert de.build_snapshot(db, ["nope"])["sources"] == []


# ---- Codex round, PR 302 ---------------------------------------------------------------------------------------------------------------------------
def test_a_free_text_feedback_reason_never_leaves_only_the_closed_vocabulary(db, tmp_path):
    _opt_in(db, 1)
    _notification(db, 1, reason="My name is Alice Smith and I have cancer")
    _notification(db, 1, reason="wrong_timing")
    rows = _rows(de.build_snapshot(db, ["notification_outcomes"]), tmp_path, "notification_outcomes")
    assert sorted(r["reason"] for r in rows) == ["other", "wrong_timing"] and "Alice" not in json.dumps(rows) and "cancer" not in json.dumps(rows)


def test_two_exports_in_the_same_second_get_different_ids(db, tmp_path):
    now = datetime(2026, 12, 11, 9, 0, 0)
    a, b = de.build_snapshot(db, ["care_follow_ups"], now=now), de.build_snapshot(db, ["care_follow_ups"], now=now)
    assert a["dataset_id"] != b["dataset_id"] and de._ID.match(a["dataset_id"]) and de._ID.match(b["dataset_id"])


def test_a_deleted_snapshot_file_is_a_failed_verification_not_an_error(db, tmp_path):
    _opt_in(db, 1)
    _notification(db, 1)
    m = de.build_snapshot(db, ["notification_outcomes"])
    (tmp_path / m["dataset_id"] / "notification_outcomes.jsonl").unlink()
    r = de.verify_snapshot(m["dataset_id"])
    assert r["ok"] is False and r["mismatched"] == ["notification_outcomes"]


def test_the_requester_reference_is_an_hmac_and_empty_without_any_secret(monkeypatch):
    monkeypatch.setenv("SEDI_LIBRARY_REF_SALT", "secret-a")
    a = hrs.requester_ref(5)
    monkeypatch.setenv("SEDI_LIBRARY_REF_SALT", "secret-b")
    b = hrs.requester_ref(5)
    assert a != b and a.startswith("u-") and len(a) == 14
    import hashlib

    assert a != "u-" + hashlib.sha256(b"sedi-library-ref-v1:5").hexdigest()[:12]  # never the hash of the bare id
    monkeypatch.delenv("SEDI_LIBRARY_REF_SALT")
    monkeypatch.setattr("backend.app.core.security.SECRET_KEY", "")
    assert hrs.requester_ref(5) == ""
