"""R-138: plans catalog, today's usage (profile icon) and checkout. Every write path is flag-gated; reading is always safe."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.app import models
from backend.app.database import get_db
from backend.app.routers.auth_otp import get_current_user
from backend.app.routers.jwt_guards import reject_legacy_user_id_query
from backend.app.schemas import APIResponse
from backend.app.services.plans import catalog, entitlements, payments

router = APIRouter()


class CheckoutIn(BaseModel):
    plan: str
    period: str = "monthly"


@router.get("", response_model=APIResponse)
def get_plans(language: str = "fa", auth_user: models.User = Depends(get_current_user), _: None = Depends(reject_legacy_user_id_query)):
    return APIResponse(ok=True, data=catalog.public_view(language))


@router.get("/usage", response_model=APIResponse)
def get_usage(language: str = "fa", auth_user: models.User = Depends(get_current_user), _: None = Depends(reject_legacy_user_id_query),
              db: Session = Depends(get_db)):
    return APIResponse(ok=True, data=entitlements.usage_view(db, auth_user.id, language))


@router.post("/checkout", response_model=APIResponse)
def post_checkout(body: CheckoutIn, auth_user: models.User = Depends(get_current_user), _: None = Depends(reject_legacy_user_id_query),
                  db: Session = Depends(get_db)):
    try:
        return APIResponse(ok=True, data=payments.start_checkout(db, auth_user.id, body.plan, body.period))
    except payments.PaymentError as exc:
        code = str(exc.args[0]) if exc.args else "PAYMENT_ERROR"
        raise HTTPException(status_code=404 if code == "FEATURE_DISABLED" else 422, detail=code) from exc
