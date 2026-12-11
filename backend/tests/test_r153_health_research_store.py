"""R-153 brick 2b-2: findings of an explicit health search are KEPT as candidates (never ELIGIBLE, nothing about the user). DB-less: a fake session."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.app import models
from backend.app.services.i5 import health_research as hr
from backend.app.services.i5 import health_research_store as st
from backend.app.services.i5.know05 import write_path_guard as wpg


class _Q:
    def __init__(self, db, model):
        self.db, self.model = db, model

    def filter_by(self, **kw):
        self.kw = kw
        return self

    def filter(self, *a):
        return self

    def first(self):
        rows = self.db.rows.get(self.model, [])
        kw = getattr(self, "kw", {})
        for r in rows:
            if all(getattr(r, k, None) == v for k, v in kw.items()):
                return r
        return None

    def count(self):
        return len(self.db.rows.get(self.model, []))


class FakeDB:
    def __init__(self, fail_on_add=False):
        self.rows: dict = {}
        self.fail_on_add = fail_on_add
        self._id = 0
        self.nested = 0

    def query(self, model):
        return _Q(self, model)

    def add(self, obj):
        if self.fail_on_add and isinstance(obj, models.KnowledgeUnit):
            raise RuntimeError("boom")
        self.rows.setdefault(type(obj), []).append(obj)

    def flush(self):
        for rows in self.rows.values():
            for r in rows:
                if getattr(r, "id", None) is None:
                    self._id += 1
                    r.id = self._id

    @contextmanager
    def begin_nested(self):
        self.nested += 1
        yield


GOOD = [
    {"title": "Diabetes", "fact": "Regular walking and balanced meals help keep blood sugar steady.", "observed_date": "2025-03-01", "source_url": "https://www.nhs.uk/conditions/diabetes/", "tier": 1},
    {"title": "Diet", "fact": "Choose whole grains and vegetables.", "observed_date": "", "source_url": "https://doctor-site.example.com/diabetes-diet", "tier": 2},
]


@pytest.fixture(autouse=True)
def _flags(monkeypatch):
    hr._cache.clear()
    hr._usage.clear()
    monkeypatch.setenv(st.STORE_FLAG, "1")
    monkeypatch.delenv(st.DAILY_CAP_ENV, raising=False)


def _units(db):
    return db.rows.get(models.KnowledgeUnit, [])


def test_flag_off_stores_nothing(monkeypatch):
    monkeypatch.delenv(st.STORE_FLAG)
    db = FakeDB()
    assert st.store_findings(db, "diabetes", "en", GOOD) == 0
    assert _units(db) == []


def test_findings_are_candidates_never_eligible():
    db = FakeDB()
    assert st.store_findings(db, "Diabetes", "en", GOOD) == 2
    for ku in _units(db):
        assert ku.runtime_eligibility == "REVIEW_REQUIRED" != "ELIGIBLE"
        assert ku.review_state == "NOT_REVIEWED"
        assert ku.publication_state == "DRAFT"
        assert ku.provenance_complete is False
        assert ku.domain == st.DOMAIN
        assert ku.disease_or_health_condition == "Diabetes"
        assert ku.topic_taxonomy == "web_research/diabetes"
        assert ku.normalized_statement.startswith("Diabetes: ")
        assert len(ku.canonical_hash) == 64 and len(ku.deduplication_key) == 64


def test_provenance_carries_source_url_site_tier_and_no_user_data():
    db = FakeDB()
    st.store_findings(db, "diabetes", "fa", GOOD)
    prov = db.rows[models.KnowledgeProvenance]
    assert len(prov) == 2
    first = json.loads(prov[0].attribution_data)
    assert first["site"] == "nhs.uk" and first["tier"] == 1 and first["url"].startswith("https://www.nhs.uk/")
    assert first["raw_retention"] == "DENIED"
    assert prov[0].retrieval_method == st.RETRIEVAL_METHOD
    blob = json.dumps(first) + (prov[0].source_document_id or "")
    assert "user" not in blob.lower()
    assert db.rows[models.GovernedSourceProfile][0].canonical_key == "web_research:nhs.uk"


def test_same_finding_is_not_stored_twice():
    db = FakeDB()
    assert st.store_findings(db, "diabetes", "en", GOOD) == 2
    assert st.store_findings(db, "diabetes", "en", GOOD) == 0
    assert len(_units(db)) == 2


def test_daily_cap(monkeypatch):
    monkeypatch.setenv(st.DAILY_CAP_ENV, "1")
    db = FakeDB()
    assert st.store_findings(db, "diabetes", "en", GOOD) == 1
    assert st.store_findings(db, "asthma", "en", GOOD) == 0  # cap reached


def test_unusable_items_are_skipped():
    db = FakeDB()
    bad = [{"fact": "", "source_url": "https://www.nhs.uk/x"}, {"fact": "ok", "source_url": ""}]
    assert st.store_findings(db, "diabetes", "en", bad) == 0


def test_failure_never_raises():
    db = FakeDB(fail_on_add=True)
    assert st.store_findings(db, "diabetes", "en", GOOD) == 0
    assert st.store_findings(None, "diabetes", "en", GOOD) == 0


def test_writer_is_registered_in_the_write_path_guard():
    assert "health_research_store.py" in wpg.ALLOWED_WRITER_FILES
    root = Path(wpg.__file__).resolve().parents[1]
    assert (root / "health_research_store.py").exists()


class _Client:
    def __init__(self, results):
        self.responses = SimpleNamespace(create=lambda **kw: SimpleNamespace(output_text=json.dumps({"results": results})))


RAW = [{"title": "Diabetes", "fact": "Regular walking helps keep blood sugar steady.", "observed_date": "2025-03-01", "source_url": "https://www.nhs.uk/conditions/diabetes/"}]


def test_research_turn_stores_and_still_answers(monkeypatch):
    monkeypatch.setenv(hr.FLAG, "1")
    db = FakeDB()
    block, links = hr.research_turn(db, None, "search for diabetes", "en", _Client(RAW))
    assert block and "nhs.uk" in block
    assert len(_units(db)) == 1 and _units(db)[0].disease_or_health_condition


def test_a_failing_store_does_not_touch_the_answer(monkeypatch):
    monkeypatch.setenv(hr.FLAG, "1")
    block, links = hr.research_turn(FakeDB(fail_on_add=True), None, "search for diabetes", "en", _Client(RAW))
    assert block and "nhs.uk" in block


def test_store_flag_off_research_turn_unchanged(monkeypatch):
    monkeypatch.setenv(hr.FLAG, "1")
    monkeypatch.delenv(st.STORE_FLAG)
    db = FakeDB()
    block, _ = hr.research_turn(db, None, "search for diabetes", "en", _Client(RAW))
    assert block and _units(db) == []


def test_real_database_accepts_candidates_and_dedupes(db):
    """CI (real Postgres): the CHECK constraints (hash formats, vocab, eligible-needs-provenance) accept the candidate rows; a second call adds nothing."""
    assert st.store_findings(db, "diabetes", "en", GOOD) == 2
    db.commit()
    rows = db.query(models.KnowledgeUnit).filter(models.KnowledgeUnit.domain == st.DOMAIN).all()
    assert len(rows) == 2 and all(r.runtime_eligibility == "REVIEW_REQUIRED" for r in rows)
    assert st.store_findings(db, "diabetes", "en", GOOD) == 0
    db.commit()
    assert db.query(models.KnowledgeUnit).filter(models.KnowledgeUnit.domain == st.DOMAIN).count() == 2
    prov = db.query(models.KnowledgeProvenance).filter(models.KnowledgeProvenance.retrieval_method == st.RETRIEVAL_METHOD).count()
    assert prov == 2


def test_real_database_accepts_exercise_lane_candidates(db):
    """R-158 (CI, real Postgres): the exercise lane writes its own domain with the same candidate guarantees."""
    item = {"title": "Plank", "fact": "Keep a straight line from head to heels.", "observed_date": "", "source_url": "https://www.nhs.uk/live-well/exercise/plank/", "tier": 1}
    assert st.store_findings(db, "Plank", "en", [item], lane="exercise") == 1
    db.commit()
    rows = db.query(models.KnowledgeUnit).filter(models.KnowledgeUnit.domain == st.EXERCISE_DOMAIN).all()
    assert len(rows) == 1 and rows[0].runtime_eligibility == "REVIEW_REQUIRED"


# ---- R-180: who asked and why, in the library's provenance --------------------------------------------------------------------------------------------
def test_provenance_records_the_pseudonymous_requester_and_the_reason_code():
    db = FakeDB()
    st.store_findings(db, "diabetes", "fa", GOOD, requested_by=42, reason="explicit_search_request:health")
    for p in db.rows[models.KnowledgeProvenance]:
        data = json.loads(p.attribution_data)
        assert data["reason"] == "explicit_search_request:health"
        assert data["requested_by"] == st.requester_ref(42) and data["requested_by"].startswith("u-") and len(data["requested_by"]) == 14
        assert '"user_id"' not in p.attribution_data and "name" not in data


def test_the_requester_reference_is_stable_distinct_and_never_the_raw_id():
    assert st.requester_ref(7) == st.requester_ref("7") != st.requester_ref(8) and st.requester_ref(None) == "" and st.requester_ref(0) == ""
    assert "7" != st.requester_ref(7)[2:] and len(st.requester_ref(7)) == 14


def test_a_missing_requester_leaves_empty_fields_not_an_error():
    db = FakeDB()
    assert st.store_findings(db, "diabetes", "en", GOOD) == 2
    data = json.loads(db.rows[models.KnowledgeProvenance][0].attribution_data)
    assert data["requested_by"] == "" and data["reason"] == ""
