# app/routers/memory_attachments.py
"""R-021 / M4: upload documents / images / voice from the chat box (I7-owned, mounted under /memory).

JWT identity only; every call is ownership-scoped and consent-gated inside ``services/i7/attachments``.
The whole surface answers 404 FEATURE_DISABLED until SEDI_ATTACHMENTS_ENABLED is set.
"""
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app import models
from backend.app.database import get_db
from backend.app.routers.auth_otp import get_current_user
from backend.app.schemas import APIResponse
from backend.app.services.i7 import attachments as att

router = APIRouter()


def _guard() -> None:
    if not att.attachments_enabled():
        raise HTTPException(status_code=404, detail="FEATURE_DISABLED")


def _http(exc: att.AttachmentError) -> HTTPException:
    return HTTPException(status_code=exc.http, detail=exc.code)


def _lang(user: models.User) -> str:
    raw = (getattr(user, "preferred_language", None) or "fa").split("-")[0].lower()
    return raw if raw in ("fa", "en", "ar") else "fa"


@router.post("/attachments", response_model=APIResponse)
async def upload_attachment(
    file: UploadFile = File(...),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _guard()
    limit = max(att.MAX_BYTES.values()) + 1
    data = await file.read(limit)  # never buffer more than the biggest allowed file (+1 to detect overflow)
    try:
        return APIResponse(ok=True, data=att.store_attachment(db, auth_user.id, data, file.filename, file.content_type or ""))
    except att.AttachmentError as exc:
        raise _http(exc)


@router.get("/attachments", response_model=APIResponse)
def list_my_attachments(auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    _guard()
    return APIResponse(ok=True, data={"items": att.list_attachments(db, auth_user.id)})


@router.get("/attachments/{attachment_id}", response_model=APIResponse)
def get_my_attachment(
    attachment_id: int, auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    _guard()
    try:
        return APIResponse(ok=True, data=att.get_attachment(db, auth_user.id, attachment_id, language=_lang(auth_user)))
    except att.AttachmentError as exc:
        raise _http(exc)


@router.post("/attachments/{attachment_id}/process", response_model=APIResponse)
def process_my_attachment(
    attachment_id: int, auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Documents/images: read into a bounded summary. Voice: transcribe (the app then sends the transcript as the message)."""
    _guard()
    # R-138: reading a document/image is a counted «doc_analysis» task; voice transcription is the free «voice_message».
    from backend.app.services.plans import entitlements as _plans

    _row = db.query(models.UserAttachment.kind).filter(models.UserAttachment.id == attachment_id, models.UserAttachment.user_id == auth_user.id).first()
    _kind = "voice_message" if (_row and _row[0] == "audio") else "doc_analysis"
    _plans.require(db, auth_user.id, _kind)
    try:
        _out = APIResponse(ok=True, data=att.process_attachment(db, auth_user.id, attachment_id, language=_lang(auth_user)))
        _plans.record(db, auth_user.id, _kind)
        return _out
    except att.AttachmentError as exc:
        raise _http(exc)


@router.get("/attachments/{attachment_id}/audio")
def get_my_attachment_audio(
    attachment_id: int, auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """R-185 V1a: play a kept voice message. 410 AUDIO_NOT_KEPT once it was never kept / removed after the retention window (the transcript stays)."""
    _guard()
    try:
        data, mime = att.get_audio(db, auth_user.id, attachment_id)
    except att.AttachmentError as exc:
        raise _http(exc)
    return Response(content=data, media_type=mime, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


class LinkTurnBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: Optional[str] = Field(None, max_length=att.MAX_TRANSCRIPT_CHARS, description="The text actually sent (defaults to the transcript)")


@router.post("/attachments/{attachment_id}/link-turn", response_model=APIResponse)
def link_my_attachment_turn(
    attachment_id: int,
    body: Optional[LinkTurnBody] = None,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-185 V1a: after the app sent the voice message as a chat message, point that stored turn at the voice (history can then show the player)."""
    _guard()
    try:
        return APIResponse(ok=True, data=att.link_turn(db, auth_user.id, attachment_id, body.message if body else None))
    except att.AttachmentError as exc:
        raise _http(exc)


@router.post("/attachments/{attachment_id}/confirm", response_model=APIResponse)
def confirm_my_attachment(
    attachment_id: int, auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """«Yes, remember this»: the document is added to my life timeline."""
    _guard()
    try:
        return APIResponse(ok=True, data=att.confirm_attachment(db, auth_user.id, attachment_id, language=_lang(auth_user)))
    except att.AttachmentError as exc:
        raise _http(exc)


@router.delete("/attachments/{attachment_id}", response_model=APIResponse)
def delete_my_attachment(
    attachment_id: int, auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)
):
    _guard()
    try:
        return APIResponse(ok=True, data={"deleted": att.delete_attachment(db, auth_user.id, attachment_id)})
    except att.AttachmentError as exc:
        raise _http(exc)


@router.post("/attachments/{attachment_id}/accept-next-visit", response_model=APIResponse)
def accept_next_visit(
    attachment_id: int,
    time: Optional[str] = Query(None, pattern=r"^\d{2}:\d{2}$"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """«Yes, add the next visit printed on this document to my schedule» (confirmed documents only)."""
    _guard()
    try:
        return APIResponse(ok=True, data=att.accept_next_visit(db, auth_user.id, attachment_id, language=_lang(auth_user), time=time))
    except att.AttachmentError as exc:
        raise _http(exc)


@router.get("/previsit-checklist", response_model=APIResponse)
def previsit_checklist(auth_user: models.User = Depends(get_current_user), db: Session = Depends(get_db)):
    """What to bring and say at a doctor visit, built only from the user's own recorded picture."""
    _guard()
    from backend.app.services.i7.health_documents import previsit_checklist as build

    return APIResponse(ok=True, data=build(db, auth_user.id, _lang(auth_user)))
