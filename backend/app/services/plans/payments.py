"""R-138: provider-agnostic payment layer. A gateway (Zarinpal / IDPay / Bazaar / Myket ...) is ONE adapter class registered here;
nothing else in the app changes. Everything is OFF until SEDI_PAYMENTS_ENABLED is set and a plan price is set in plans.yaml.
"""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Optional, Protocol

from sqlalchemy.orm import Session

from backend.app import models
from backend.app.services.plans import catalog, entitlements

PERIOD_DAYS = {"monthly": 30, "yearly": 365}


class PaymentError(Exception):
    """args[0] is a stable machine code (FEATURE_DISABLED, PLAN_INVALID, PRICE_NOT_SET, PROVIDER_UNKNOWN, TX_NOT_FOUND, VERIFY_FAILED)."""


@dataclass
class StartResult:
    provider_ref: str
    redirect_url: Optional[str] = None  # where the app sends the user (None for in-app/store billing)


class PaymentProvider(Protocol):
    name: str

    def start(self, tx: models.PaymentTransaction) -> StartResult: ...

    def verify(self, tx: models.PaymentTransaction, payload: Dict[str, str]) -> bool: ...


class ManualProvider:
    """No real gateway: the transaction stays pending until an operator confirms it (tests, early pilot)."""

    name = "manual"

    def start(self, tx: models.PaymentTransaction) -> StartResult:
        return StartResult(provider_ref=f"manual-{tx.idempotency_key[:12]}", redirect_url=None)

    def verify(self, tx: models.PaymentTransaction, payload: Dict[str, str]) -> bool:
        return payload.get("operator_confirmed") == "1"


_REGISTRY: Dict[str, PaymentProvider] = {"manual": ManualProvider()}


def register(provider: PaymentProvider) -> None:
    _REGISTRY[provider.name] = provider


def enabled() -> bool:
    return os.environ.get("SEDI_PAYMENTS_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def default_provider() -> str:
    return os.environ.get("SEDI_PAYMENT_PROVIDER", "manual").strip() or "manual"


def start_checkout(db: Session, user_id: int, plan_id: str, period: str = "monthly", provider: Optional[str] = None) -> Dict[str, object]:
    if not enabled():
        raise PaymentError("FEATURE_DISABLED")
    if plan_id not in ("plus", "pro") or period not in PERIOD_DAYS:
        raise PaymentError("PLAN_INVALID")
    price = (catalog.plan(plan_id).get("price_rial") or {}).get(period)
    if not price or int(price) <= 0:
        raise PaymentError("PRICE_NOT_SET")
    prov = _REGISTRY.get(provider or default_provider())
    if prov is None:
        raise PaymentError("PROVIDER_UNKNOWN")
    tx = models.PaymentTransaction(user_id=user_id, plan=plan_id, period=period, amount_rial=int(price), provider=prov.name,
                                   idempotency_key=uuid.uuid4().hex, status="created")
    db.add(tx)
    db.commit()
    db.refresh(tx)
    res = prov.start(tx)
    tx.provider_ref, tx.status = res.provider_ref, "pending"
    db.commit()
    return {"transaction_id": tx.id, "status": tx.status, "redirect_url": res.redirect_url, "amount_rial": tx.amount_rial}


def confirm(db: Session, transaction_id: int, payload: Dict[str, str]) -> Dict[str, object]:
    """Apply a verified payment ONCE (a repeated callback returns the same result and grants nothing twice)."""
    tx = db.query(models.PaymentTransaction).filter(models.PaymentTransaction.id == transaction_id).with_for_update().first()
    if tx is None:
        raise PaymentError("TX_NOT_FOUND")
    if tx.status == "paid":
        return {"transaction_id": tx.id, "status": "paid", "already": True}
    prov = _REGISTRY.get(tx.provider)
    if prov is None or not prov.verify(tx, payload):
        tx.status = "failed"
        tx.meta_json = json.dumps({"verify": "failed"})
        db.commit()
        raise PaymentError("VERIFY_FAILED")
    # ONE transaction: «paid» and the plan activation are committed together, so a crash can never leave a paid
    # transaction without a plan (and a repeated callback then finds «paid» only when the plan really exists).
    try:
        tx.status, tx.paid_at = "paid", datetime.utcnow()
        sub = entitlements.grant(db, tx.user_id, tx.plan, PERIOD_DAYS.get(tx.period, 30), provider=tx.provider,
                                 provider_ref=tx.provider_ref, commit=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise PaymentError("ACTIVATION_FAILED") from exc
    return {"transaction_id": tx.id, "status": "paid", "already": False, "plan": sub.plan, "period_end": sub.period_end.isoformat()}
