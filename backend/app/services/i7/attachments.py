# backend.app.services.i7.attachments
"""R-021 / M4: documents, images and voice the user gives Sedi from the chat box (I7 memory sources).

Principles
- Owner-scoped, consent-gated (memory.write to store, memory.forget to delete), size/type/magic-byte checked, SHA-256 deduped.
- ``AttachmentStore`` is the only place that touches bytes (PostgreSQL bytea today; object storage later, no reader change).
- Documents/images are READ by a vision model into a bounded, validated structure (summary + printed findings); nothing
  becomes a fact automatically. The user CONFIRMS it and only then it lands on the I7 timeline (kind medical_document).
- Audio is TRANSCRIBED; the transcript goes back to the chat as the user's message and the audio bytes are dropped.
- The whole feature is off unless SEDI_ATTACHMENTS_ENABLED is set (router level).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.app import models

MAX_BYTES = {"image": 5 * 1024 * 1024, "audio": 5 * 1024 * 1024, "document": 8 * 1024 * 1024}
MAX_UPLOADS_PER_DAY = 40
MAX_TOTAL_BYTES_PER_USER = 120 * 1024 * 1024
MAX_TRANSCRIPT_CHARS = 4000
MAX_SUMMARY_CHARS = 600
MAX_FINDINGS = 40
READ_ATTEMPTS = 2  # R-174: one automatic retry of a failed / unreadable document read
MAX_FIELD_CHARS = 60

_MIME_KIND = {
    "image/jpeg": "image", "image/png": "image", "image/webp": "image",
    "application/pdf": "document",
    "audio/mpeg": "audio", "audio/mp4": "audio", "audio/m4a": "audio", "audio/x-m4a": "audio", "audio/aac": "audio",
    "audio/wav": "audio", "audio/x-wav": "audio", "audio/webm": "audio", "audio/ogg": "audio",
}


class AttachmentError(Exception):
    def __init__(self, code: str, http: int = 400):
        super().__init__(code)
        self.code = code
        self.http = http


def attachments_enabled() -> bool:
    return os.environ.get("SEDI_ATTACHMENTS_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _has(db: Session, user_id: int, perm: str) -> bool:
    from backend.app.services.i6.consent_service import has_permission

    try:
        return bool(has_permission(db, user_id, perm))
    except Exception:
        return False


def sniff_kind(data: bytes) -> Optional[str]:
    """Kind from the file's own magic bytes (never trust the declared MIME alone)."""
    h = data[:16]
    if h[:3] == b"\xff\xd8\xff" or h[:8] == b"\x89PNG\r\n\x1a\n" or (h[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        return "image"
    if h[:5] == b"%PDF-":
        return "document"
    if (
        h[:3] == b"ID3" or h[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf1", b"\xff\xf9") or data[4:8] == b"ftyp"
        or h[:4] == b"OggS" or h[:4] == b"\x1a\x45\xdf\xa3" or (h[:4] == b"RIFF" and data[8:12] == b"WAVE")
    ):
        return "audio"
    return None


def _safe_name(name: Optional[str]) -> Optional[str]:
    n = os.path.basename((name or "").replace("\\", "/")).strip()
    n = "".join(c for c in n if c.isalnum() or c in " ._-()")[:128]
    return n or None


def _meta(row: models.UserAttachment, *, with_findings: bool = False) -> dict[str, Any]:
    out = {
        "id": int(row.id),
        "kind": row.kind,
        "mime": row.mime,
        "filename": row.filename,
        "size_bytes": int(row.size_bytes),
        "status": row.status,
        "summary": row.summary,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "processed_at": row.processed_at.isoformat() if row.processed_at else None,
        "confirmed": row.status == "confirmed",
    }
    if row.kind == "audio":  # R-185 V1a: the words always stay; the sound may or may not still be there
        from backend.app.services.i7 import media_tier

        out["transcript"] = row.summary
        out["audio_available"] = row.content is not None
        out["audio_expires_at"] = (
            (row.created_at + timedelta(days=media_tier.audio_retention_days())).isoformat()
            if row.content is not None and row.created_at else None
        )
    if with_findings:
        try:
            out["findings"] = json.loads(row.extracted_json) if row.extracted_json else None
        except ValueError:
            out["findings"] = None
    return out


class AttachmentStore:
    """Byte storage seam. Replace the two methods to move files to object storage; nothing else changes."""

    @staticmethod
    def put(row: models.UserAttachment, data: bytes) -> None:
        from backend.app.services.i7 import media_tier

        row.content = media_tier.seal(data)  # R-185 M1: sealed at rest when the media tier is on; plain (legacy) otherwise

    @staticmethod
    def get(row: models.UserAttachment) -> Optional[bytes]:
        from backend.app.services.i7 import media_tier

        return media_tier.unseal(row.content)

    @staticmethod
    def drop(row: models.UserAttachment) -> None:
        row.content = None


def store_attachment(
    db: Session, user_id: int, data: bytes, filename: Optional[str], declared_mime: str
) -> dict[str, Any]:
    from backend.app.services.i6.consent_service import PERM_WRITE

    if not _has(db, user_id, PERM_WRITE):
        raise AttachmentError("MEMORY_WRITE_NOT_GRANTED", 403)
    mime = (declared_mime or "").split(";")[0].strip().lower()
    kind = _MIME_KIND.get(mime)
    if kind is None:
        raise AttachmentError("UNSUPPORTED_TYPE", 415)
    if not data:
        raise AttachmentError("EMPTY_FILE", 400)
    if len(data) > MAX_BYTES[kind]:
        raise AttachmentError("FILE_TOO_LARGE", 413)
    if sniff_kind(data) != kind:
        raise AttachmentError("CONTENT_DOES_NOT_MATCH_TYPE", 415)
    since = _utcnow() - timedelta(days=1)
    today = db.query(func.count(models.UserAttachment.id)).filter(
        models.UserAttachment.user_id == user_id, models.UserAttachment.created_at >= since
    ).scalar() or 0
    if today >= MAX_UPLOADS_PER_DAY:
        raise AttachmentError("DAILY_LIMIT", 429)
    total = db.query(func.coalesce(func.sum(models.UserAttachment.size_bytes), 0)).filter(
        models.UserAttachment.user_id == user_id, models.UserAttachment.content.isnot(None)  # R-185 M1: dropped/purged audio no longer counts
    ).scalar() or 0
    if int(total) + len(data) > MAX_TOTAL_BYTES_PER_USER:
        raise AttachmentError("STORAGE_LIMIT", 413)
    digest = hashlib.sha256(data).hexdigest()
    existing = (
        db.query(models.UserAttachment)
        .filter(models.UserAttachment.user_id == user_id, models.UserAttachment.sha256 == digest)
        .first()
    )
    if existing is not None:
        return _meta(existing, with_findings=True)
    now = _utcnow()
    row = models.UserAttachment(
        user_id=user_id, kind=kind, mime=mime, filename=_safe_name(filename), size_bytes=len(data),
        sha256=digest, status="stored", created_at=now, updated_at=now,
    )
    AttachmentStore.put(row, data)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _meta(row)


def _owned(db: Session, user_id: int, attachment_id: int) -> models.UserAttachment:
    row = (
        db.query(models.UserAttachment)
        .filter(models.UserAttachment.id == attachment_id, models.UserAttachment.user_id == user_id)
        .first()
    )
    if row is None:
        raise AttachmentError("NOT_FOUND", 404)
    return row


def list_attachments(db: Session, user_id: int, limit: int = 50) -> list[dict[str, Any]]:
    from backend.app.services.i6.consent_service import PERM_READ

    if not _has(db, user_id, PERM_READ):
        return []
    rows = (
        db.query(models.UserAttachment)
        .filter(models.UserAttachment.user_id == user_id)
        .order_by(models.UserAttachment.created_at.desc())
        .limit(max(1, min(limit, 200)))
        .all()
    )
    return [_meta(r) for r in rows]


def _with_analysis(db: Session, user_id: int, row: models.UserAttachment, out: dict[str, Any], language: str) -> dict[str, Any]:
    """R-074 step 4: plain-words analysis of a read document (deterministic, fail-open: the plain meta stays if it fails)."""
    try:
        if row.kind != "audio" and row.status in ("ready", "confirmed") and isinstance(out.get("findings"), dict):
            from backend.app.services.i7.health_documents import analyse

            out["analysis"] = analyse(
                db, user_id, out["findings"], attachment_id=int(row.id), language=language, confirmed=row.status == "confirmed"
            )
    except Exception:
        db.rollback()
    return out


def get_attachment(db: Session, user_id: int, attachment_id: int, language: str = "fa") -> dict[str, Any]:
    from backend.app.services.i6.consent_service import PERM_READ

    if not _has(db, user_id, PERM_READ):
        raise AttachmentError("MEMORY_READ_NOT_GRANTED", 403)
    row = _owned(db, user_id, attachment_id)
    return _with_analysis(db, user_id, row, _meta(row, with_findings=True), language)


def can_access_audio(db: Session, requester_id: int, row: models.UserAttachment) -> bool:
    """R-185 am.2: the ONE place that decides who may listen to a stored voice. Today: the owner, with memory read consent.
    Doctor / physiotherapist / Sedi-side access (HealthSubject grants + a listen audit) is added HERE later, nowhere else."""
    from backend.app.services.i6.consent_service import PERM_READ

    return int(row.user_id) == int(requester_id) and _has(db, requester_id, PERM_READ)


def get_audio(db: Session, user_id: int, attachment_id: int) -> tuple[bytes, str]:
    """(bytes, mime) of a kept voice. AUDIO_NOT_KEPT (410) once it was never kept / deleted after the retention window — the transcript stays."""
    row = (
        db.query(models.UserAttachment)
        .filter(models.UserAttachment.id == attachment_id, models.UserAttachment.kind == "audio")
        .first()
    )
    if row is None or not can_access_audio(db, user_id, row):
        raise AttachmentError("NOT_FOUND", 404)  # never reveal that someone else's clip exists
    data = AttachmentStore.get(row)
    if data is None:
        raise AttachmentError("AUDIO_NOT_KEPT", 410)
    return data, row.mime


def link_turn(db: Session, user_id: int, attachment_id: int, message: Optional[str] = None) -> dict[str, Any]:
    """The chat turn the user just sent from this voice message keeps a pointer to it (``provenance_json["voice"]``), so a reloaded history can
    show the player. Matches the newest turn of this user in the last 30 minutes whose text equals ``message`` (default: the transcript).
    Additive, fail-open: {"linked": False} when nothing matches; chat itself never depends on it."""
    from backend.app.services.i6.consent_service import PERM_WRITE
    from backend.app.services.i7.governed_raw import _load_provenance

    if not _has(db, user_id, PERM_WRITE):  # Codex P2: this writes into durable memory, so it needs the same consent as every other memory write
        raise AttachmentError("MEMORY_WRITE_NOT_GRANTED", 403)
    row = _owned(db, user_id, attachment_id)
    if row.kind != "audio" or not row.summary:
        raise AttachmentError("NOT_A_VOICE_WITH_TEXT", 409)
    wanted = " ".join((message if message is not None else row.summary).split())
    if not wanted:
        return {"linked": False}
    try:
        since = _utcnow() - timedelta(minutes=30)
        turns = (
            db.query(models.Memory)
            .filter(models.Memory.user_id == user_id, models.Memory.created_at >= since)
            .order_by(models.Memory.id.desc())
            .limit(6)
            .all()
        )
        for t in turns:
            if " ".join((t.user_message or "").split()) == wanted:
                prov = _load_provenance(t)
                prov["voice"] = {"attachment_id": int(row.id)}
                t.provenance_json = json.dumps(prov, sort_keys=True)
                db.commit()
                return {"linked": True, "turn_id": int(t.id)}
    except Exception:  # noqa: BLE001
        db.rollback()
    return {"linked": False}


# ---------------------------------------------------------------------------------------------- model calls (injected in tests)
_ANALYZE_PROMPT = """You read ONE medical/health document or photo a user gave their health companion. Output JSON only:
{"document_type":"lab_result|prescription|report|imaging|medicine_package|other","summary":"<=500 chars, neutral, in the user's language",
 "date":"YYYY-MM-DD or empty","findings":[{"name":"","value":"","unit":"","flag":"low|high|normal|"}],"medications":["names as printed"],"medication_details":[{"name":"","strength":"as printed e.g. 500 mg","form":"tablet|capsule|syrup... as printed","frequency":"as printed e.g. twice a day","duration":"as printed e.g. 30 days"}] (prescriptions only, same medicines as above, empty fields when not printed),"modality":"mammography|bone_density|sonography|ecg|xray|mri_ct|other, ONLY for an imaging/scan report, else empty","impression":"the report's own conclusion/impression sentence copied as printed, <=400 chars, else empty",
 "package":{"brand":"trade name as printed in any script","generic":"active ingredient as printed","strength":"as printed e.g. 400 mg","form":"tablet|capsule|syrup|cream... as printed","maker":"manufacturer as printed"} (ONLY for a photo of a medicine box / blister / bottle = document_type medicine_package: it is ONE medicine, never list the brand and the generic name as two medicines; else empty),
 "next_visit_date":"YYYY-MM-DD of the next appointment/follow-up/re-test ONLY if printed, else empty","next_visit_time":"HH:MM if printed, else empty","instructions":["short instructions exactly as printed, at most 5"]}
Rules: copy only what is PRINTED or clearly visible; never interpret, diagnose or advise; unknown fields stay empty;
at most 40 findings; if the image is not a health document, set document_type "other" and describe it in one neutral sentence."""


def _analyze_with_openai(data: bytes, mime: str, language: str) -> str:
    from backend.app.core.conversation import prompts

    b64 = base64.b64encode(data).decode("ascii")
    part: dict[str, Any]
    if mime == "application/pdf":
        part = {"type": "input_file", "filename": "document.pdf", "file_data": f"data:application/pdf;base64,{b64}"}
    else:
        part = {"type": "input_image", "image_url": f"data:{mime};base64,{b64}"}
    model = (os.environ.get("SEDI_ATTACHMENT_VISION_MODEL") or "").strip() or prompts.resolve_openai_chat_model()
    resp = prompts.client.responses.create(
        model=model,
        input=[
            {"role": "system", "content": _ANALYZE_PROMPT},
            {"role": "user", "content": [{"type": "input_text", "text": f"Language: {language}"}, part]},
        ],
        reasoning={"effort": "low"},
    )
    return (resp.output_text or "").strip()


def _read_with_retry(analyzer: Any, data: bytes, mime: str, language: str, attempts: int = READ_ATTEMPTS) -> dict[str, Any]:
    """R-174 (Javad, phone test): the FIRST read of a photo failed and the second worked - one model hiccup must not reach the user as «could not read it».
    The reader gets ``attempts`` tries (a model error and an unreadable answer both count); the last failure is raised as before."""
    last: Exception = ValueError("unreadable document")
    for _ in range(max(1, int(attempts))):
        try:
            parsed = validate_document_findings(analyzer(data, mime, language))
        except Exception as exc:  # noqa: BLE001 - retried; the final one is raised
            last = exc
            continue
        if parsed is not None:
            return parsed
        last = ValueError("unreadable document")
    raise last


def _transcribe_with_openai(data: bytes, filename: str, mime: str, language: str) -> str:
    from backend.app.core.conversation import prompts

    model = (os.environ.get("SEDI_TRANSCRIBE_MODEL") or "").strip() or "gpt-4o-mini-transcribe"
    kwargs: dict[str, Any] = {"model": model, "file": (filename or "voice.m4a", data, mime)}
    if language in ("fa", "ar", "en"):
        kwargs["language"] = language
    from backend.app.services.i7 import voice_text

    hint = voice_text.stt_hint(language)
    if hint:  # R-185 V1a: tell the model the assistant's name; a model that refuses a prompt must not break transcription
        try:
            return (prompts.client.audio.transcriptions.create(**kwargs, prompt=hint).text or "").strip()
        except Exception:  # noqa: BLE001
            pass
    return (prompts.client.audio.transcriptions.create(**kwargs).text or "").strip()


def validate_document_findings(raw: str) -> Optional[dict[str, Any]]:
    """Strict, bounded structure or None. Anything unexpected is dropped, never repaired."""
    try:
        data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(data, dict):
        return None

    def s(v: Any, n: int = MAX_FIELD_CHARS) -> str:
        return " ".join(str(v or "").split())[:n]

    doc_type = s(data.get("document_type"), 20)
    if doc_type not in ("lab_result", "prescription", "report", "imaging", "medicine_package", "other"):
        doc_type = "other"
    summary = s(data.get("summary"), MAX_SUMMARY_CHARS)
    if not summary:
        return None
    date = s(data.get("date"), 10)
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        date = ""
    findings = []
    for f in (data.get("findings") or [])[:MAX_FINDINGS]:
        if not isinstance(f, dict) or not s(f.get("name")):
            continue
        flag = s(f.get("flag"), 6)
        findings.append({"name": s(f.get("name")), "value": s(f.get("value")), "unit": s(f.get("unit"), 20),
                         "flag": flag if flag in ("low", "high", "normal") else ""})
    meds = [s(m) for m in (data.get("medications") or [])[:20] if s(m)]
    next_visit = s(data.get("next_visit_date"), 10)
    try:
        datetime.strptime(next_visit, "%Y-%m-%d")
    except ValueError:
        next_visit = ""
    next_time = s(data.get("next_visit_time"), 5)
    try:
        datetime.strptime(next_time, "%H:%M")
    except ValueError:
        next_time = ""
    instructions = [s(i, 160) for i in (data.get("instructions") or [])[:5] if s(i, 160)]
    details = []
    for d in (data.get("medication_details") or [])[:15]:
        if isinstance(d, dict) and s(d.get("name"), 60):
            details.append({"name": s(d.get("name"), 60), "strength": s(d.get("strength"), 40), "form": s(d.get("form"), 40),
                            "frequency": s(d.get("frequency"), 40), "duration": s(d.get("duration"), 40)})
    if details and not meds:
        meds = [d["name"] for d in details]
    modality = s(data.get("modality"), 20)
    if modality not in ("mammography", "bone_density", "sonography", "ecg", "xray", "mri_ct", "other"):
        modality = ""
    impression = s(data.get("impression"), 400)
    package: dict[str, str] = {}
    raw_pack = data.get("package")
    if doc_type == "medicine_package" and isinstance(raw_pack, dict):  # R-172: a pack is ONE medicine (brand + generic are two names of it)
        package = {k: s(raw_pack.get(k), 80) for k in ("brand", "generic", "strength", "form", "maker")}
        if not (package["brand"] or package["generic"]):
            package = {}
    if doc_type == "medicine_package":
        if not package:
            doc_type = "other"
        else:
            name = package["brand"] or package["generic"]
            meds = [name]
            details = [{"name": name, "strength": package["strength"], "form": package["form"], "frequency": "", "duration": ""}]
    return {"package": package, "document_type": doc_type, "summary": summary, "date": date, "findings": findings, "medications": meds,
            "next_visit_date": next_visit, "next_visit_time": next_time, "instructions": instructions,
            "modality": modality, "impression": impression, "medication_details": details}


def process_attachment(
    db: Session,
    user_id: int,
    attachment_id: int,
    *,
    language: str = "fa",
    analyzer: Optional[Callable[[bytes, str, str], str]] = None,
    transcriber: Optional[Callable[[bytes, str, str], str]] = None,
) -> dict[str, Any]:
    from backend.app.services.i6.consent_service import PERM_WRITE

    if not _has(db, user_id, PERM_WRITE):
        raise AttachmentError("MEMORY_WRITE_NOT_GRANTED", 403)
    row = _owned(db, user_id, attachment_id)
    data = AttachmentStore.get(row)
    if data is None:
        raise AttachmentError("CONTENT_NOT_AVAILABLE", 409)
    row.status = "processing"
    db.commit()
    try:
        if row.kind == "audio":
            text = (transcriber or (lambda b, n, m: _transcribe_with_openai(b, n, m, language)))(
                data, row.filename or "voice.m4a", row.mime
            )
            from backend.app.services.i7 import voice_text

            text = voice_text.fix_brand(" ".join(text.split())[:MAX_TRANSCRIPT_CHARS], language)  # R-007: «سدی» -> «صدی» where she is addressed
            if not text:
                raise ValueError("empty transcript")
            row.summary = text
            row.status = "ready"
            from backend.app.services.i7 import media_tier

            if not media_tier.should_keep_audio(db, row):  # R-185 M1: kept (sealed, 90 days) only when retention is on and within the cap
                AttachmentStore.drop(row)  # otherwise the voice itself is not kept — only the words the user said
        else:
            parsed = _read_with_retry(analyzer or (lambda b, m, lang: _analyze_with_openai(b, m, lang)), data, row.mime, language)
            row.summary = parsed["summary"]
            row.extracted_json = json.dumps(parsed, ensure_ascii=False)
            row.status = "ready"
    except Exception:
        row.status = "failed"
        row.processed_at = _utcnow()
        db.commit()
        raise AttachmentError("PROCESSING_FAILED", 502)
    row.processed_at = _utcnow()
    db.commit()
    db.refresh(row)
    out = _meta(row, with_findings=True)
    if row.kind == "audio":
        out["transcript"] = row.summary
    else:
        _with_analysis(db, user_id, row, out, language)
    return out


def confirm_attachment(db: Session, user_id: int, attachment_id: int, language: str = "fa") -> dict[str, Any]:
    """The user says «yes, remember this»: the document lands on the I7 timeline (never automatic)."""
    from backend.app.services.i7.life_events import record_life_event

    row = _owned(db, user_id, attachment_id)
    if row.kind == "audio" or row.status not in ("ready", "confirmed") or not row.summary:
        raise AttachmentError("NOT_CONFIRMABLE", 409)
    if row.confirmed_event_id:
        return _meta(row, with_findings=True)
    findings = json.loads(row.extracted_json) if row.extracted_json else {}
    when = None
    if findings.get("date"):
        try:
            when = datetime.strptime(findings["date"], "%Y-%m-%d")
        except ValueError:
            when = None
    ev = record_life_event(
        db, user_id, kind="medical_document", summary=row.summary[:140], occurred_at=when,
        precision="day" if when else "approx", subject="self", source="document",
        evidence=findings.get("document_type"),
    )
    if ev is None:
        raise AttachmentError("MEMORY_WRITE_NOT_GRANTED", 403)
    row.confirmed_event_id = ev["id"]
    row.status = "confirmed"
    db.commit()
    db.refresh(row)
    try:
        # R-074 step 4: the confirmed document becomes part of the overall health picture (I6, read back into chat context)
        from backend.app.services.i7.health_documents import record_into_picture

        record_into_picture(db, user_id, findings, attachment_id=int(row.id))
    except Exception:
        db.rollback()
    return _with_analysis(db, user_id, row, _meta(row, with_findings=True), language)


def delete_attachment(db: Session, user_id: int, attachment_id: int) -> bool:
    from backend.app.services.i6.consent_service import PERM_FORGET
    from backend.app.services.i7.life_events import delete_life_event

    if not _has(db, user_id, PERM_FORGET):
        raise AttachmentError("MEMORY_FORGET_NOT_GRANTED", 403)
    row = _owned(db, user_id, attachment_id)
    if row.confirmed_event_id:
        delete_life_event(db, user_id, int(row.confirmed_event_id))  # forgetting a document forgets what came from it
    was_confirmed = row.status == "confirmed"
    db.delete(row)
    db.commit()
    if was_confirmed:
        try:
            from backend.app.services.i7.health_documents import forget_from_picture

            forget_from_picture(db, user_id)  # R-074 step 4: forgetting a document forgets what the picture took from it
        except Exception:
            db.rollback()
    return True


def accept_next_visit(
    db: Session, user_id: int, attachment_id: int, language: str = "fa", time: Optional[str] = None
) -> dict[str, Any]:
    """R-074 step 3b: the user says «yes, put the next visit in my schedule» - only for a CONFIRMED document, through the event owner."""
    row = _owned(db, user_id, attachment_id)
    if row.kind == "audio" or row.status != "confirmed" or not row.extracted_json:
        raise AttachmentError("NOT_CONFIRMED", 409)
    from backend.app.services.i7.health_documents import create_next_visit_event

    result = create_next_visit_event(db, user_id, json.loads(row.extracted_json), language=language, time=time)
    if result is None:
        raise AttachmentError("NO_NEXT_VISIT", 404)
    return result
