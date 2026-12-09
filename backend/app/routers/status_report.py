# app/routers/status_report.py
"""R-110 amendment 1: the STATUS REPORT (health status / doctor visit / nutrition / lifestyle / exercise plan), read-only.

The app lets the user review and remove lines; the PDF (GET /pdf, same data, removed line ids left out) is handed back to the user, who shares it himself - the server never sends it anywhere.
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from backend.app import models
from backend.app.database import get_db
from backend.app.routers.auth_otp import get_current_user
from backend.app.schemas import APIResponse

logger = logging.getLogger(__name__)
router = APIRouter()


def _guard() -> None:
    from backend.app.services.status_report import builder

    if not builder.enabled():
        raise HTTPException(status_code=404, detail="status report is not available")


@router.get("/kinds", response_model=APIResponse)
def status_report_kinds(auth_user: models.User = Depends(get_current_user)):
    """The kinds of report Sedi can prepare, with their titles in the user's language."""
    _guard()
    from backend.app.services.status_report import builder

    return APIResponse(ok=True, data={"kinds": builder.kinds(getattr(auth_user, "preferred_language", None))})


@router.get("", response_model=APIResponse)
def status_report(
    kind: str = Query(..., description="health_status | doctor_visit | nutrition | lifestyle | exercise_plan"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The report as titled sections of short lines with stable ids (state: ready | empty | no_consent). Read-only, consent-gated."""
    _guard()
    from backend.app.services.plans import entitlements as _plans
    from backend.app.services.status_report import builder

    _plans.require(db, auth_user.id, "status_report")  # R-138: one counted task per report built (refusal only when enforcement is ON)
    try:
        data = builder.build_status_report(db, auth_user.id, kind, getattr(auth_user, "preferred_language", None))
    except ValueError:
        raise HTTPException(status_code=422, detail="unknown report kind")
    _plans.record(db, auth_user.id, "status_report")
    return APIResponse(ok=True, data=data)


@router.get("/pdf")
def status_report_pdf(
    kind: Optional[str] = Query(None, description="health_status | doctor_visit | nutrition | lifestyle | exercise_plan"),
    programme_id: Optional[str] = Query(None, description="R-148: the PDF of ONE programme (its plan, how to do it, its own progress)"),
    exclude: Optional[str] = Query(None, description="comma-separated line ids the user removed before making the file", max_length=2000),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-110 am.1 / R-148: the report (or one programme) as a PDF the user downloads and sends himself. Same data, same consent gate and same counted task as the JSON report;
    the lines the user removed in the app (``exclude``) are left out. 409 when there is nothing to put in the file (no consent / nothing recorded yet)."""
    _guard()
    from backend.app.services.plans import entitlements as _plans
    from backend.app.services.status_report import builder, pdf, programme_report

    if bool(kind) == bool(programme_id):
        raise HTTPException(status_code=422, detail="give exactly one of kind or programme_id")
    lang = getattr(auth_user, "preferred_language", None)
    _plans.require(db, auth_user.id, "status_report")
    if programme_id:
        data = programme_report.build(db, auth_user.id, programme_id, lang)
        if data is None:
            raise HTTPException(status_code=404, detail="PROGRAMME_NOT_FOUND")
    else:
        try:
            data = builder.build_status_report(db, auth_user.id, kind, lang)
        except ValueError:
            raise HTTPException(status_code=422, detail="unknown report kind")
    if data.get("state") != "ready":
        raise HTTPException(status_code=409, detail=f"REPORT_{str(data.get('state')).upper()}")
    removed = [part.strip() for part in (exclude or "").split(",") if part.strip()][:200]
    try:
        content = pdf.render(data, exclude=removed)
    except Exception:  # noqa: BLE001 - never a half file; the app shows an honest message
        logger.exception("[R-110] status report pdf failed")
        raise HTTPException(status_code=503, detail="PDF_UNAVAILABLE")
    _plans.record(db, auth_user.id, "status_report")
    return Response(content=content, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="sedi-report.pdf"', "Cache-Control": "no-store"})
