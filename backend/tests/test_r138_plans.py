"""R-138 / D-658: plans catalog, Tehran day, entitlement decisions, cost estimate, payment layer (pure + in-memory SQLite)."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app import models
from backend.app.services.plans import catalog, entitlements, payments


@pytest.fixture()
def db():
    from backend.app.database import Base

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[models.UsageLedger.__table__, models.PlanSubscription.__table__, models.PaymentTransaction.__table__])
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    yield s
    s.close()


@pytest.fixture(autouse=True)
def _flags(monkeypatch):
    monkeypatch.setenv("SEDI_USAGE_METERING_ENABLED", "1")
    monkeypatch.delenv("SEDI_ENTITLEMENT_ENFORCE_ENABLED", raising=False)
    monkeypatch.delenv("SEDI_PAYMENTS_ENABLED", raising=False)
    catalog.reload()


def test_catalog_values_match_javad():
    assert catalog.plan("free")["daily_limit"] == 3
    assert catalog.plan("plus")["daily_limit"] == 10
    assert catalog.plan("pro")["daily_limit"] is None
    assert catalog.plan("pro")["internal_abuse_cap"] == 100
    assert [p["id"] for p in catalog.public_view("fa")["plans"]] == ["free", "plus", "pro"]
    names = {p["id"]: p["name"] for p in catalog.public_view("fa")["plans"]}
    assert names == {"free": "رایگان", "plus": "پلن پلاس", "pro": "پلن پرو"}


def test_public_view_never_exposes_internal_cap():
    assert "internal_abuse_cap" not in str(catalog.public_view("en"))


@pytest.mark.parametrize("kind", ["chat", "notification", "voice_message", "gadget_connect", "gadget_data"])
def test_free_kinds_are_never_counted(kind):
    assert catalog.is_free_kind(kind)


@pytest.mark.parametrize("kind", ["nutrition_program", "exercise_program", "physio_program", "physio_link", "status_report",
                                  "provider_search", "parent_gadget_link", "web_search", "voice_assistant", "doc_analysis",
                                  "visual_chat", "image_gen", "motion_gen"])
def test_heavy_kinds_are_counted(kind):
    assert not catalog.is_free_kind(kind) and catalog.kind_weight(kind) >= 1


def test_weights_and_unknown_kind():
    assert catalog.kind_weight("image_gen") == 2
    assert catalog.kind_weight("motion_library") == 0
    assert catalog.kind_weight("something_new") == 1


def test_tehran_day_boundary():
    # 20:29 UTC = 23:59 Tehran (UTC+3:30, no DST since 2022); 20:31 UTC = 00:01 next day
    assert str(entitlements.tehran_day(datetime(2026, 12, 1, 20, 29))) == "2026-12-01"
    assert str(entitlements.tehran_day(datetime(2026, 12, 1, 20, 31))) == "2026-12-02"


def test_cost_estimate_uses_price_table_and_fixed():
    assert entitlements.estimate_cost_micro("provider_search", "gpt-6-luna", 1_000_000, 0) == 100000 + 10000
    assert entitlements.estimate_cost_micro("chat", None, None, None) is None
    assert entitlements.estimate_cost_micro("image_gen", None, None, None) == 60000


def test_payment_layer_is_off_by_default():
    with pytest.raises(payments.PaymentError) as e:
        payments.start_checkout(None, 1, "plus", "monthly")
    assert e.value.args[0] == "FEATURE_DISABLED"


def test_payment_price_not_set(monkeypatch):
    monkeypatch.setenv("SEDI_PAYMENTS_ENABLED", "1")
    with pytest.raises(payments.PaymentError) as e:
        payments.start_checkout(None, 1, "plus", "monthly")
    assert e.value.args[0] == "PRICE_NOT_SET"
    with pytest.raises(payments.PaymentError) as e2:
        payments.start_checkout(None, 1, "free", "monthly")
    assert e2.value.args[0] == "PLAN_INVALID"


def test_yaml_failure_falls_back_to_defaults(monkeypatch, tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text(": : :", encoding="utf-8")
    monkeypatch.setenv("SEDI_PLANS_FILE", str(bad))
    catalog.reload()
    assert catalog.plan("free")["daily_limit"] == 3
    monkeypatch.delenv("SEDI_PLANS_FILE")
    catalog.reload()


def _use(db, user, kind, n=1):
    for _ in range(n):
        assert entitlements.record(db, user, kind)


def test_free_plan_three_per_day_then_refused(db):
    _use(db, 1, "provider_search", 3)
    d = entitlements.check(db, 1, "nutrition_program")
    assert (d.plan, d.allowed, d.used, d.limit, d.reason) == ("free", False, 3, 3, "limit_reached")
    # free kinds are never refused, even at the limit
    assert entitlements.check(db, 1, "chat").allowed and entitlements.check(db, 1, "gadget_data").allowed


def test_free_kinds_are_not_recorded(db):
    assert entitlements.record(db, 1, "chat") is False
    assert entitlements.used_today(db, 1) == 0


def test_weighted_image_gen_counts_two(db):
    _use(db, 1, "image_gen")
    d = entitlements.check(db, 1, "image_gen")  # 2 used + 2 > 3
    assert d.allowed is False and d.used == 2
    assert entitlements.check(db, 1, "web_search").allowed  # 2 + 1 <= 3


def test_library_motion_is_free_of_charge(db):
    _use(db, 1, "motion_library", 5)
    assert entitlements.used_today(db, 1) == 0
    assert entitlements.check(db, 1, "motion_library").allowed


def test_plus_ten_per_day_and_pro_unlimited(db):
    entitlements.grant(db, 1, "plus", 30)
    _use(db, 1, "provider_search", 10)
    assert entitlements.check(db, 1, "provider_search").allowed is False
    entitlements.grant(db, 2, "pro", 30)
    _use(db, 2, "provider_search", 50)
    assert entitlements.check(db, 2, "provider_search").allowed is True


def test_pro_internal_fair_use_cap(db):
    entitlements.grant(db, 3, "pro", 30)
    _use(db, 3, "web_search", 100)
    d = entitlements.check(db, 3, "web_search")
    assert d.allowed is False and d.reason == "fair_use" and d.limit is None


def test_expired_subscription_falls_back_to_free(db):
    sub = entitlements.grant(db, 4, "plus", 30)
    sub.period_end = datetime.utcnow() - timedelta(days=1)
    db.commit()
    assert entitlements.current_plan(db, 4) == "free"


def test_grant_replaces_previous_active(db):
    entitlements.grant(db, 5, "plus", 30)
    entitlements.grant(db, 5, "pro", 30)
    active = db.query(models.PlanSubscription).filter_by(user_id=5, status="active").all()
    assert [a.plan for a in active] == ["pro"]


def test_limits_are_per_user(db):
    _use(db, 6, "web_search", 3)
    assert entitlements.check(db, 7, "web_search").allowed


def test_yesterday_does_not_count(db):
    db.add(models.UsageLedger(user_id=8, kind="web_search", weight=1, day=entitlements.tehran_day() - timedelta(days=1)))
    db.commit()
    assert entitlements.used_today(db, 8) == 0


def test_require_only_raises_when_enforcement_on(db, monkeypatch):
    _use(db, 9, "web_search", 3)
    assert entitlements.require(db, 9, "web_search").allowed is False  # enforcement OFF: decision only, no raise
    monkeypatch.setenv("SEDI_ENTITLEMENT_ENFORCE_ENABLED", "1")
    with pytest.raises(entitlements.PlanLimitReached):
        entitlements.require(db, 9, "web_search")
    assert entitlements.require(db, 9, "chat").allowed


def test_metering_off_records_nothing(db, monkeypatch):
    monkeypatch.delenv("SEDI_USAGE_METERING_ENABLED")
    assert entitlements.record(db, 10, "web_search") is False
    assert entitlements.used_today(db, 10) == 0


def test_record_stores_cost_estimate(db):
    entitlements.record(db, 11, "provider_search", model="gpt-6-luna", tokens_in=2000, tokens_out=500)
    row = db.query(models.UsageLedger).filter_by(user_id=11).one()
    assert row.cost_micro == int(round(2000 * 0.10 + 500 * 0.50 + 10000))


def test_check_fails_open_on_db_error():
    class Broken:
        def query(self, *a, **k):
            raise RuntimeError("down")

    d = entitlements.check(Broken(), 1, "web_search")
    assert d.allowed is True and d.reason in ("unmetered", "ok")


def test_usage_view_shape(db):
    _use(db, 12, "web_search", 2)
    v = entitlements.usage_view(db, 12, "fa")
    assert (v["plan"], v["plan_name"], v["daily_limit"], v["used_today"], v["remaining_today"]) == ("free", "رایگان", 3, 2, 1)
    assert v["used_this_month"] == 2 and "internal_abuse_cap" not in str(v)


def _priced(monkeypatch, tmp_path):
    import yaml

    cfg = yaml.safe_load(open(catalog.Path(catalog.__file__).with_name("plans.yaml"), encoding="utf-8"))
    cfg["plans"]["plus"]["price_rial"] = {"monthly": 1000000, "yearly": 10000000}
    f = tmp_path / "p.yaml"
    f.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv("SEDI_PLANS_FILE", str(f))
    monkeypatch.setenv("SEDI_PAYMENTS_ENABLED", "1")
    catalog.reload()


def test_checkout_confirm_grants_plan_once(db, monkeypatch, tmp_path):
    _priced(monkeypatch, tmp_path)
    r = payments.start_checkout(db, 20, "plus", "monthly")
    assert r["status"] == "pending" and r["amount_rial"] == 1000000
    out = payments.confirm(db, r["transaction_id"], {"operator_confirmed": "1"})
    assert out["status"] == "paid" and out["plan"] == "plus" and entitlements.current_plan(db, 20) == "plus"
    again = payments.confirm(db, r["transaction_id"], {"operator_confirmed": "1"})
    assert again["already"] is True
    assert db.query(models.PlanSubscription).filter_by(user_id=20).count() == 1


def test_failed_verification_grants_nothing(db, monkeypatch, tmp_path):
    _priced(monkeypatch, tmp_path)
    r = payments.start_checkout(db, 21, "plus", "yearly")
    with pytest.raises(payments.PaymentError) as e:
        payments.confirm(db, r["transaction_id"], {})
    assert e.value.args[0] == "VERIFY_FAILED" and entitlements.current_plan(db, 21) == "free"


def test_unknown_provider_and_register(db, monkeypatch, tmp_path):
    _priced(monkeypatch, tmp_path)
    with pytest.raises(payments.PaymentError) as e:
        payments.start_checkout(db, 22, "plus", "monthly", provider="nope")
    assert e.value.args[0] == "PROVIDER_UNKNOWN"

    class Fake:
        name = "fake"

        def start(self, tx):
            return payments.StartResult("ref-1", "https://pay.example/1")

        def verify(self, tx, payload):
            return True

    payments.register(Fake())
    r = payments.start_checkout(db, 22, "plus", "monthly", provider="fake")
    assert r["redirect_url"] == "https://pay.example/1"


def test_router_registered_and_flags_in_allowlist():
    from pathlib import Path

    from backend.app.main import app

    paths = set(app.openapi()["paths"])
    assert {"/plans", "/plans/usage", "/plans/checkout"} <= paths
    root = Path(__file__).resolve().parents[2]
    script = (root / "backend/ops/db03/db_prod_i5_directory_web_flag_remote.sh").read_text(encoding="utf-8")
    wf = (root / ".github/workflows/db-prod-i5-directory-web-flag.yml").read_text(encoding="utf-8")
    for flag in ("SEDI_USAGE_METERING_ENABLED", "SEDI_ENTITLEMENT_ENFORCE_ENABLED", "SEDI_PAYMENTS_ENABLED"):
        assert flag in script and flag in wf


def test_flags_off_check_never_touches_the_database(monkeypatch):
    """Codex P1: on a database still at revision 090 (no 091 tables) a flag-off request must not run any query."""
    monkeypatch.delenv("SEDI_USAGE_METERING_ENABLED")
    monkeypatch.delenv("SEDI_ENTITLEMENT_ENFORCE_ENABLED", raising=False)

    class Untouchable:
        def __getattr__(self, name):
            raise AssertionError("database touched while flags are OFF: " + name)

    d = entitlements.require(Untouchable(), 1, "doc_analysis")
    assert d.allowed is True and d.reason == "unmetered"
    assert entitlements.record(Untouchable(), 1, "doc_analysis") is False


def test_failed_query_rolls_back_the_session(monkeypatch):
    calls = []

    class Broken:
        def query(self, *a, **k):
            raise RuntimeError("relation does not exist")

        def rollback(self):
            calls.append("rollback")

    assert entitlements.check(Broken(), 1, "web_search").allowed is True
    assert "rollback" in calls


def test_usage_view_survives_missing_tables():
    class Broken:
        def query(self, *a, **k):
            raise RuntimeError("relation does not exist")

        def rollback(self):
            pass

    v = entitlements.usage_view(Broken(), 1, "fa")
    assert v["plan"] == "free" and v["used_today"] == 0


def test_payment_and_activation_commit_together(db, monkeypatch, tmp_path):
    """Codex P1: if activation fails, the transaction is NOT left marked paid."""
    _priced(monkeypatch, tmp_path)
    r = payments.start_checkout(db, 30, "plus", "monthly")

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(entitlements, "grant", boom)
    with pytest.raises(payments.PaymentError) as e:
        payments.confirm(db, r["transaction_id"], {"operator_confirmed": "1"})
    assert e.value.args[0] == "ACTIVATION_FAILED"
    tx = db.query(models.PaymentTransaction).filter_by(id=r["transaction_id"]).one()
    assert tx.status == "pending" and tx.paid_at is None


def test_limit_box_text_per_plan_and_language():
    """Javad (R-138 am.3): a used-up FREE limit shows «upgrade your plan or wait a day» in all three languages."""
    d = entitlements.Decision(False, "free", "web_search", 1, 3, 3, 0, "limit_reached")
    p = entitlements.limit_payload(d)
    assert p["detail"] == "PLAN_LIMIT_REACHED" and p["message_key"] == "plans.limit.free" and (p["limit"], p["used"]) == (3, 3)
    assert "ارتقا" in p["messages"]["fa"] and "صبر" in p["messages"]["fa"]
    assert "ترقية" in p["messages"]["ar"] and "upgrade" in p["messages"]["en"].lower() and "one day" in p["messages"]["en"]
    assert p["cta"]["upgrade"]["fa"] == "ارتقای پلن"
    plus = entitlements.limit_payload(entitlements.Decision(False, "plus", "web_search", 1, 10, 10, 0, "limit_reached"))
    assert plus["message_key"] == "plans.limit.plus"


def test_fair_use_payload_hides_numbers_and_cta():
    p = entitlements.limit_payload(entitlements.Decision(False, "pro", "web_search", 1, None, 100, None, "fair_use"))
    assert p["detail"] == "FAIR_USE_LIMIT" and p["limit"] is None and p["used"] is None and p["cta"] is None
    assert "100" not in str(p)


def test_429_handler_returns_the_box_body(db, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app.main import app

    @app.get("/_r138_probe")
    def _probe():
        raise entitlements.PlanLimitReached(entitlements.Decision(False, "free", "web_search", 1, 3, 3, 0, "limit_reached"))

    try:
        r = TestClient(app).get("/_r138_probe")
        assert r.status_code == 429 and r.json()["messages"]["fa"].startswith("سهمیهٔ امروزت تمام شد")
    finally:  # keep the shared app (and its OpenAPI contract) untouched for the other tests
        app.router.routes[:] = [x for x in app.router.routes if getattr(x, "path", None) != "/_r138_probe"]
        app.openapi_schema = None
