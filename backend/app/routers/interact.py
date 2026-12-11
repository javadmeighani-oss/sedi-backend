"""
Interaction Router - Thin API Layer

RESPONSIBILITY:
- Receives API request
- Calls Conversation Brain
- Returns response
- NO logic, NO decisions
"""

from fastapi import APIRouter, HTTPException, Query, Depends, Request, Response, Body
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime
import asyncio
import json
import logging
import os
import re
import uuid

from backend.app.database import get_db
from backend.app.models import User, Memory
from backend.app.core.conversation.brain import ConversationBrain, _is_gpt_related_error, _redact_secrets
from backend.app.schemas import InteractionResponse
from backend.app.schemas.chat import ChatRequest, SessionOpenRequest
from backend.app.schemas.onboarding import OnboardingRequest
from backend.app.routers.auth_otp import get_current_user

router = APIRouter()
logger = logging.getLogger(__name__)

# Presentation-only SSE pacing after governed final answer is complete.
_PRESENTATION_WORD_PACE_S = 0.133
_WORD_DELTA_RE = re.compile(r"\S+|\s+")


def _terminal_turn_key(user_message):
    """One key per (message, minute): a client retry of the same request is deduplicated, a later repeat of the same words is a NEW
    disclosure and is recorded (Codex P2, PR 187)."""
    import hashlib
    import time

    digest = hashlib.sha256((user_message or "").encode("utf-8")).hexdigest()[:24]
    return f"i4t:{digest}:{int(time.time() // 60)}"


def _record_terminal_turn(db, user_id, user_message, reply, language):
    """A turn answered by the I4 terminal reply never reaches the orchestrator, so it was never stored: the NEXT turn could not
    know the person had just spoken about hurting themselves (Codex P1, PR 187). Consent-gated governed raw write, idempotent,
    fail-open."""
    try:
        # The governed writer directly (consent-gated, idempotent): ConversationMemory.save_conversation prints a snippet of the
        # message to the application log, which a crisis disclosure must never reach (Codex P1, PR 187).
        from backend.app.services.i7.governed_raw import try_durable_raw_write

        try_durable_raw_write(
            db,
            user_id=user_id,
            user_message=user_message,
            sedi_response=(reply or "").strip(),
            language=language,
            actor_user_id=user_id,
            idempotency_key=_terminal_turn_key(user_message),
            commit=True,
        )
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass


def _with_local_lines(message, assessment, db, user_id):
    """F1/F3 (D-402): country help line + anonymous crisis count on an I4 terminal reply; fail-open."""
    try:
        from backend.app.services.intelligence.emergency_lines import finalize_terminal_message

        return finalize_terminal_message(message, assessment, db, user_id)
    except Exception:
        return message


def presentation_word_deltas(approved: str) -> list[str]:
    """Split approved governed text at word/whitespace boundaries.

    Concatenation of returned deltas equals ``approved`` exactly.
    Never used for ungoverned raw model tokens.
    """
    if not approved:
        return []
    return _WORD_DELTA_RE.findall(approved)


def _legacy_onboarding_enabled() -> bool:
    # Prefreeze: default DISABLED. Alembic is sole schema authority;
    # runtime schema mutation on this path is forbidden.
    v = os.getenv("SEDI_LEGACY_ONBOARDING_ENABLED", "false").strip().lower()
    return v in ("1", "true", "yes", "on")


# ---------------- Introduce User ----------------


def _turn_id_of(db: Session, user_id: int, message: str, after_id: int = 0, reply: Optional[str] = None) -> Optional[int]:
    """R-185 V1c: id of the turn stored by THIS request for the app's «listen» button (a turn with id <= ``after_id`` is an older one;
    fail-open, None when this reply was not stored or on any error)."""
    from backend.app.services.i7.governed_raw import latest_turn_id

    return latest_turn_id(db, user_id, message, after_id=after_id, reply=reply)


@router.post("/introduce", response_model=InteractionResponse)
def introduce_user(
    secret_key: str = Query(...),
    lang: str = Query("en"),
    user_id: Optional[int] = Query(None),
    db: Session = Depends(get_db)
):
    """
    Introduce user with secret key.
    AUTH-LEGACY-01: existing-user secret_key mutation requires authentication;
    unauthenticated callers may only create a new user.
    """
    user = None

    if user_id is not None:
        existing = db.query(User).filter(User.id == user_id).first()
        if existing is not None:
            raise HTTPException(
                status_code=401,
                detail="Authentication required to introduce an existing user",
            )

    if not user:
        new_user = User(
            secret_key=secret_key,
            preferred_language=lang
        )
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        user = new_user

    brain = ConversationBrain(db, language=lang)
    greeting = brain.get_greeting(user.id)

    return InteractionResponse(
        message=greeting,
        language=lang,
        user_id=user.id,
        timestamp=datetime.utcnow()
    )


# ---------------- A3 session open (first contact + proactive opener) ----------------
@router.post("/session/open", response_model=InteractionResponse)
def open_session(
    payload: SessionOpenRequest = Body(default_factory=SessionOpenRequest),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Server-authoritative A3 open: durable intro once + optional proactive opener.

    Optional ``source_notification_id`` verifies ownership and yields a bounded
    notification-origin continuation (after first-intro priority). Does not mint Memory.
    """
    from backend.app.services.a3_session_open import open_a3_session

    try:
        data = open_a3_session(
            db,
            user,
            source_notification_id=payload.source_notification_id,
            device_timezone=payload.timezone,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Notification not found")
    except PermissionError:
        raise HTTPException(
            status_code=403,
            detail="Notification does not belong to user",
        )
    return InteractionResponse(
        message=data["message"],
        language=data["language"],
        user_id=data["user_id"],
        timestamp=datetime.utcnow(),
        first_intro=data["first_intro"],
        intro_completed=data["intro_completed"],
        proactive_opener=data.get("proactive_opener"),
        followup_ask=data.get("followup_ask"),
        continued_from_notification=data.get("continued_from_notification") or None,
        source_notification_id=data.get("source_notification_id"),
    )


# ---------------- Chat with Sedi ----------------  
@router.post("/chat", response_model=InteractionResponse)
async def chat(
    request: Request,
    payload: ChatRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    Chat endpoint - Thin API layer.
    All conversation logic handled by Conversation Brain.
    
    CRITICAL VALIDATION:
    - message: Required, non-empty (from JSON body)
    - user_id: Optional in body; JWT is source of truth when omitted
    - Language: Detected ONLY from message content (no query params)
    - Name: Retrieved from memory/context (no query params)
    """
    # STEP 3: HARDEN CHAT FLOW - Validate payload
    if not payload.message or not payload.message.strip():
        raise HTTPException(
            status_code=400,
            detail="Message cannot be empty"
        )
    
    message = payload.message.strip()
    from backend.app.services.i7.governed_raw import last_turn_id as _last_turn_id

    _turn_baseline = _last_turn_id(db, user.id)  # R-185 V1c: only a turn stored AFTER this point can be the reply's turn

    # JWT is source of truth; body user_id is kept for contract compatibility only.
    if payload.user_id and payload.user_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="user_id does not match authenticated user",
        )
    user_id = user.id

    # Locale helper available before subject gate (OTHER fail-closed needs lang).
    from backend.app.services.i18n.request_lang import resolve_request_lang

    # Subject authority: JWT Account + AHSA; OTHER chat fail-closed (no SELF mix).
    resolved_health_subject_id = None
    if payload.health_subject_id is not None:
        from backend.app.services.i9.health_subject_service import (
            HealthSubjectAccessDenied,
            require_account_subject_access,
            resolve_canonical_active_self_subject,
        )

        try:
            subject = require_account_subject_access(
                db, user.id, int(payload.health_subject_id)
            )
        except HealthSubjectAccessDenied:
            raise HTTPException(
                status_code=403,
                detail="health_subject_id not authorized for authenticated account",
            )
        resolved_health_subject_id = subject.id
        self_subject = resolve_canonical_active_self_subject(db, user.id)
        is_self = (
            self_subject is not None
            and int(self_subject.id) == int(subject.id)
        ) or (
            subject.subject_kind == "self"
            and subject.linked_user_id == user.id
        )
        if not is_self:
            # OTHER_CHAT=BLOCKED_CONTEXT — do not silently fall back to SELF memory/chat.
            lang = resolve_request_lang(request, db=db, user_id=user.id)
            blocked = {
                "en": (
                    "I can only chat about your own health context for now. "
                    "Switch back to yourself, or use Health/Gadgets for this person."
                ),
                "fa": (
                    "فعلاً فقط می‌توانم دربارهٔ خودتان گفتگو کنم. "
                    "به خودتان برگردید یا از بخش سلامت/گجت برای این فرد استفاده کنید."
                ),
                "ar": (
                    "يمكنني حالياً الدردشة حول سياقك الصحي فقط. "
                    "ارجع إلى نفسك أو استخدم الصحة/الأجهزة لهذا الشخص."
                ),
            }
            msg = blocked.get(lang, blocked["en"])
            try:
                from backend.app.services.i6.relationship_discovery import (
                    expire_relationship_discovery_marker_on_early_return,
                )

                expire_relationship_discovery_marker_on_early_return(db, user.id)
            except Exception:
                pass
            return InteractionResponse(
                message=msg,
                language=lang,
                user_id=user.id,
                timestamp=datetime.utcnow(),
                health_subject_id=resolved_health_subject_id,
                other_chat_blocked=True,
                conversation_id=payload.conversation_id,
            )

    response_language = resolve_request_lang(request, db=db, user_id=user.id)

    from backend.app.services.intelligence.contracts import OrchestrationError
    from backend.app.services.intelligence.orchestrator import IntelligenceOrchestrator
    from backend.app.services.intelligence.safety_risk import (
        build_fail_closed_response,
        build_safety_response_safe,
        fail_closed_assessment,
        requires_terminal_safety_response,
    )

    orchestrator = IntelligenceOrchestrator(db=db)
    try:
        safety_assessment = orchestrator.precheck_safety_risk(
            message=message,
            language=response_language,
        )
    except Exception:
        safety_assessment = fail_closed_assessment(
            language=response_language  # type: ignore[arg-type]
        )
    if requires_terminal_safety_response(safety_assessment):
        try:
            safety_resp = build_safety_response_safe(safety_assessment)
        except Exception:
            safety_resp = build_fail_closed_response(
                language=response_language  # type: ignore[arg-type]
            )
        try:
            from backend.app.services.section10.i4_emergency_escalation import (
                attempt_i4_emergency_escalation_from_interact,
            )

            attempt_i4_emergency_escalation_from_interact(
                db,
                authenticated_user_id=user_id,
                risk_assessment=safety_assessment,
            )
        except Exception:
            logger.exception("I4_ESCALATION_SEAM_FAILED")
            try:
                db.rollback()
            except Exception:
                logger.exception("I4_ESCALATION_SEAM_ROLLBACK_FAILED")
        try:
            from backend.app.services.i6.relationship_discovery import (
                expire_relationship_discovery_marker_on_early_return,
            )

            expire_relationship_discovery_marker_on_early_return(db, user_id)
        except Exception:
            pass
        terminal_text = _with_local_lines(safety_resp.localized_message, safety_assessment, db, user_id)
        _record_terminal_turn(db, user_id, message, terminal_text, response_language)
        return InteractionResponse(
            message=terminal_text,
            language=response_language,
            user_id=user_id,
            timestamp=datetime.utcnow(),
            requires_security_check=False,
            detected_name=None,
            continued_from_notification=None,
            source_notification_id=None,
            conversation_id=payload.conversation_id,
            turn_id=_turn_id_of(db, user_id, message, _turn_baseline, terminal_text),
        )

    # Legacy gate4.user_chat_reminder demoted: canonical I3/I1 REMINDER→UserEvent
    # path lives inside IntelligenceOrchestrator (one event-creation path).

    notification_context = None
    continued_from_notification = False
    response_source_notification_id = None
    response_conversation_id = None

    if payload.source_notification_id is not None:
        from backend.app.services.gate4.interaction_event_service import (
            create_chat_message_event,
            verify_notification_belongs_to_user,
        )
        from backend.app.services.gate4.notification_chat_context import build_safe_chat_context

        try:
            notification = verify_notification_belongs_to_user(
                db,
                user_id=user_id,
                notification_id=payload.source_notification_id,
            )
        except LookupError:
            raise HTTPException(status_code=404, detail="Notification not found")
        except PermissionError:
            raise HTTPException(
                status_code=403,
                detail="Notification does not belong to user",
            )

        notification_context = build_safe_chat_context(
            notification,
            db=db,
            viewer_user_id=user_id,
        )
        # R-052: the chat continues the push - the model is told the exact opening message Sedi spoke (rebuilt
        # deterministically, never stored) and a short answer to a commitment opener updates the commitment.
        try:
            from backend.app import models as _models
            from backend.app.services import a3_session_open as _a3
            from backend.app.services.notification_openers import apply_chat_answer

            _opener_user = db.query(_models.User).filter(_models.User.id == user_id).first()
            if _opener_user is not None:
                _opening = _a3.build_notification_origin_opener(
                    db, _opener_user, notification, language=_a3._lang(_opener_user)
                )
                if _opening:
                    notification_context["opening_message"] = _opening[:256]
                _answered = apply_chat_answer(db, notification, user_id, message)
                if _answered:
                    notification_context["followup_result"] = _answered
        except Exception:
            pass
        create_chat_message_event(
            db,
            user_id=user_id,
            source_notification_id=payload.source_notification_id,
            conversation_id=payload.conversation_id,
            thread_id=payload.thread_id,
            interaction_source=payload.interaction_source,
            metadata={"message_length": len(message)},
        )
        db.flush()
        continued_from_notification = True
        response_source_notification_id = payload.source_notification_id
        response_conversation_id = payload.conversation_id
    else:
        # R-070 / R-072: the first message after Sedi's follow-up question (why? / did you do it?) is the answer to it.
        try:
            from backend.app.services.notification_followup_ask import answer_pending

            notification_context = answer_pending(db, user_id, message)
        except Exception:
            notification_context = None

    try:
        # STEP 3: HARDEN CHAT FLOW - Validate message before GPT call
        if not isinstance(message, str) or not message.strip():
            raise HTTPException(
                status_code=400,
                detail="Message must be a non-empty string"
            )

        print(f"[CHAT] ===== BEFORE GPT CALL =====")
        print(f"[CHAT] User ID: {user.id}")
        print(f"[CHAT] Message: '{message[:100]}...'")
        print(f"[CHAT] Response language: {response_language}")
        print(f"[CHAT] ===== END BEFORE GPT =====")

        # Stage 16.6.5: Try notification settings commands first (no GPT)
        from backend.app.services.chat_commands import detect_and_handle_user_settings_command
        from backend.app.core.conversation.memory import ConversationMemory

        override = detect_and_handle_user_settings_command(user.id, message, db, language=response_language)
        if override is None:  # R-126 P3a: the «امروز» model in the chat - a report is recorded once, «what is my target today?» is answered (no model)
            from backend.app.services.chat_commands import ChatResponseOverride
            from backend.app.services.i8.today_chat import handle as _today_chat

            _today_text = _today_chat(db, user.id, message, response_language)
            if _today_text:
                override = ChatResponseOverride(assistant_message=_today_text, links=list(getattr(_today_text, "links", None) or []) or None)
        if override is not None:
            mem_obj = None
            try:
                mem = ConversationMemory(db)
                mem_obj = mem.save_conversation(user.id, message, override.assistant_message, response_language)
            except Exception as mem_err:
                print(f"[CHAT WARNING] Could not save command response to memory (non-critical): {mem_err}")
            try:
                from backend.app.services.knowledge.conversation_extraction_service import process_message as kc_process_message
                kc_process_message(
                    db=db,
                    user_id=user.id,
                    text=message,
                    language=response_language or "fa",
                    source_message_id=str(mem_obj.id) if mem_obj else None,
                )
            except Exception:
                pass
            try:
                from backend.app.services.i6.relationship_discovery import (
                    expire_relationship_discovery_marker_on_early_return,
                )

                expire_relationship_discovery_marker_on_early_return(db, user.id)
            except Exception:
                pass
            _override_links = None
            if override.links:  # R-158 am.2: the move's pictures / videos below the bubble (also kept with the stored turn for the history view)
                try:
                    from backend.app.services.i5.provider_links import reply_with_links
                    from backend.app.services.i7.governed_raw import attach_reply_links

                    _override_text, _override_links = reply_with_links(override.assistant_message, override.links, payload.supports_links, response_language)
                    attach_reply_links(db, user_id=user.id, sedi_response=override.assistant_message.strip(), links=list(override.links))
                except Exception:  # noqa: BLE001
                    _override_links = None
            return InteractionResponse(
                message=override.assistant_message,
                language=response_language,
                user_id=user.id,
                timestamp=datetime.utcnow(),
                requires_security_check=False,
                detected_name=None,
                continued_from_notification=continued_from_notification or None,
                source_notification_id=response_source_notification_id,
                conversation_id=response_conversation_id,
                links=_override_links,
                turn_id=_turn_id_of(db, user.id, message, _turn_baseline, override.assistant_message),
            )

        # Section 15-I1/I4: connected orchestration gateway (always invoked).
        # Reuse precomputed I4 assessment — do not classify twice on the product path.
        # Capacity: offload sync orchestrator+OpenAI to a worker thread so the
        # async event loop is not blocked by the external AI network call.
        # Session is not touched on the event-loop thread during the offload.
        try:
            import asyncio

            from backend.app.core.capacity_observability import log_event, track_span

            def _run_orchestration():
                with track_span("gpt_orchestration", route="/interact/chat"):
                    return orchestrator.process(
                        authenticated_user_id=user.id,
                        message=message,
                        language=response_language,
                        conversation_id=payload.conversation_id,
                        interaction_source=payload.interaction_source,
                        source_notification_id=response_source_notification_id,
                        notification_context=notification_context,
                        precomputed_assessment=safety_assessment,
                    )

            orch_result = await asyncio.to_thread(_run_orchestration)
            log_event("chat_orchestration_offload", route="/interact/chat", mode="to_thread")
        except OrchestrationError as orch_err:
            raise HTTPException(
                status_code=500,
                detail={
                    "error": "orchestration_error",
                    "detail": orch_err.error_code,
                },
            ) from orch_err

        result = orch_result.public_brain_dict()

        print(f"[CHAT] ===== AFTER GPT CALL =====")
        print(f"[CHAT] Response received: {result.get('message', '')[:100]}...")
        print(f"[CHAT] Response language: {result.get('language', 'unknown')}")
        print(f"[CHAT] ===== END AFTER GPT =====")

        from backend.app.services.i5.provider_links import reply_with_links

        # R-107 am.3: doctor links go BELOW the bubble; an app that says it can show them gets the bubble text without raw URLs
        reply_text, reply_links = reply_with_links(result["message"], result.get("links"), payload.supports_links, result["language"])
        return InteractionResponse(
            message=reply_text,
            language=result["language"],
            user_id=user.id,
            timestamp=datetime.utcnow(),
            requires_security_check=False,
            detected_name=result.get("detected_name"),
            continued_from_notification=continued_from_notification or None,
            source_notification_id=response_source_notification_id,
            conversation_id=response_conversation_id,
            links=reply_links,
            turn_id=_turn_id_of(db, user.id, message, _turn_baseline, reply_text),
        )
    except HTTPException:
        # Re-raise HTTP exceptions (validation errors, etc.)
        raise
    except ValueError as validation_error:
        # STEP 3: Validation errors from message construction - return 400
        print(f"[CHAT ERROR] Validation error: {validation_error}")
        raise HTTPException(
            status_code=400,
            detail={
                "error": "validation_error",
                "detail": str(validation_error)
            }
        )
    except Exception as e:
        # STEP 4: ERROR TRANSPARENCY - Log and return real errors
        print(f"[CHAT ERROR] ===== ERROR PROCESSING MESSAGE =====")
        print(f"[CHAT ERROR] Error type: {type(e).__name__}")
        print(f"[CHAT ERROR] Error message: {_redact_secrets(str(e))[:300]}")
        import traceback
        print(f"[CHAT ERROR] Traceback: {traceback.format_exc()}")
        print(f"[CHAT ERROR] Message: '{message[:100]}...'")
        print(f"[CHAT ERROR] User ID: {user_id}")
        print(f"[CHAT ERROR] User found: {user is not None}")
        print(f"[CHAT ERROR] ===== END ERROR =====")
        
        if _is_gpt_related_error(e):
            print(
                f"[CHAT ERROR] GPT-related error detected - returning 502 gpt_failure "
                f"(error_type={type(e).__name__})"
            )
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=502,
                content={
                    "error": "gpt_failure",
                    "detail": "AI service is temporarily unavailable. Please try again.",
                },
            )
        else:
            # Return 500 for other internal errors
            raise HTTPException(
                status_code=500,
                detail=f"Error processing message: {str(e)[:200]}. Please try again."
            )


# ---------------- Chat stream (SSE) — same orchestration core as /chat ----------------
@router.post("/chat/stream")
async def chat_stream(
    request: Request,
    payload: ChatRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    SSE transport over the canonical /chat orchestration core.
    Safety: never stream ungoverned raw model output — obtain governed final
    answer first, then stream approved text chunks only.
    """
    result = await chat(request, payload, db, user)

    from fastapi.responses import JSONResponse

    if isinstance(result, JSONResponse):
        async def err_gen():
            body = result.body.decode("utf-8") if isinstance(result.body, (bytes, bytearray)) else str(result.body)
            yield f"event: error\ndata: {body}\n\n"

        return StreamingResponse(err_gen(), media_type="text/event-stream")

    if not isinstance(result, InteractionResponse):
        async def bad_gen():
            yield 'event: error\ndata: {"error":"unexpected_response"}\n\n'

        return StreamingResponse(bad_gen(), media_type="text/event-stream")

    approved = result.message or ""
    meta = {
        "language": result.language,
        "source_notification_id": result.source_notification_id,
        "continued_from_notification": result.continued_from_notification,
        "conversation_id": result.conversation_id,
        "first_intro": result.first_intro,
        "intro_completed": result.intro_completed,
        "proactive_opener": result.proactive_opener,
    }

    async def event_gen():
        yield f"event: start\ndata: {json.dumps({'ok': True}, ensure_ascii=False)}\n\n"
        yield f"event: metadata\ndata: {json.dumps(meta, ensure_ascii=False, default=str)}\n\n"
        pieces = presentation_word_deltas(approved)
        for i, piece in enumerate(pieces):
            yield f"event: delta\ndata: {json.dumps({'text': piece}, ensure_ascii=False)}\n\n"
            if i < len(pieces) - 1:
                await asyncio.sleep(_PRESENTATION_WORD_PACE_S)
        final_payload = result.model_dump(mode="json")
        yield f"event: final\ndata: {json.dumps(final_payload, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


# ---------------- Onboarding - Setup User ----------------
# DEPRECATED (Phase V1.1A): Prefer JWT PATCH /auth/me for unified profile updates.
# Kept for backward compatibility with legacy frontend onboarding flow.
@router.post("/onboarding")
def setup_onboarding(
    request: Request,
    payload: OnboardingRequest,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    DEPRECATED legacy onboarding (no JWT). Prefer OTP auth + PATCH /auth/me.
    Disabled when SEDI_LEGACY_ONBOARDING_ENABLED=false (returns 410).
    """
    if not _legacy_onboarding_enabled():
        raise HTTPException(
            status_code=410,
            detail="Legacy onboarding is disabled. Use OTP authentication and PATCH /auth/me.",
        )
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = '</auth/me>; rel="successor-version"'
    # Step 1: Validate payload
    name = payload.name.strip()
    
    # Validate name (REQUIRED, non-empty) - ONLY validation needed
    if not name or len(name) == 0:
        raise HTTPException(
            status_code=400,
            detail="Name is required and cannot be empty"
        )

    # Schema is Alembic-owned. No runtime schema sync or constraint repair here.
    new_user = None
    user_id = None
    
    try:
        print(f"[ONBOARDING] ========== USER CREATION START ==========")
        print(f"[ONBOARDING] Step 1: Input validation")
        print(f"[ONBOARDING]   - Name: '{name}' (length: {len(name)})")
        
        # Step 2: Create user object - password removed, using dummy value for secret_key
        print(f"[ONBOARDING] Step 2: Creating User object...")
        print(f"[ONBOARDING]   - name: '{name}'")
        print(f"[ONBOARDING]   - secret_key: '<ignored>' (password removed, using placeholder)")
        print(f"[ONBOARDING]   - preferred_language: 'en' (default)")
        
        # Create user with explicit values
        from datetime import datetime
        
        # Set default language
        user_language = "en"
        
        # Create timestamp explicitly
        now = datetime.utcnow()
        
        print(f"[ONBOARDING] Creating User with:")
        print(f"[ONBOARDING]   - name: '{name}' (length: {len(name)})")
        print(f"[ONBOARDING]   - secret_key: '<ignored>' (placeholder, not used)")
        print(f"[ONBOARDING]   - preferred_language: '{user_language}'")
        print(f"[ONBOARDING]   - created_at: {now}")
        
        # Create user - secret_key is set to placeholder since column exists but is ignored
        new_user = User(
            name=name.strip(),  # ALWAYS save user name (required, non-empty, stripped)
            secret_key="<ignored>",  # Placeholder - password removed, column ignored
            preferred_language=user_language,  # Default to English
            created_at=now  # Explicitly set created_at
        )
        
        print(f"[ONBOARDING] ✅ User object created")
        print(f"[ONBOARDING]   - name: '{new_user.name}'")
        print(f"[ONBOARDING]   - preferred_language: '{new_user.preferred_language}'")
        print(f"[ONBOARDING]   - created_at: {new_user.created_at}")
        
        # Verify required fields are set and not None
        if not new_user.name or not new_user.name.strip():
            raise ValueError("name cannot be empty or whitespace")
        if new_user.created_at is None:
            raise ValueError("created_at cannot be None")
        
        print(f"[ONBOARDING] ✅ All required fields verified and not None")
        
        # Step 3: Add to session
        print(f"[ONBOARDING] Step 3: Adding to session...")
        db.add(new_user)
        print(f"[ONBOARDING] ✅ User added to session")
        
        # Step 4: Flush to catch constraint errors early
        print(f"[ONBOARDING] Step 4: Flushing (checking constraints)...")
        try:
            db.flush()
            print(f"[ONBOARDING] ✅ Flush successful - no constraint errors")
        except Exception as flush_error:
            print(f"[ONBOARDING] ❌ FLUSH ERROR: {flush_error}")
            print(f"[ONBOARDING] Flush error type: {type(flush_error).__name__}")
            print(f"[ONBOARDING] Flush error class: {flush_error.__class__.__name__}")
            print(f"[ONBOARDING] Flush error module: {flush_error.__class__.__module__}")
            import traceback
            print(f"[ONBOARDING] Flush error traceback:\n{traceback.format_exc()}")
            try:
                db.rollback()
                print(f"[ONBOARDING] Rolled back after flush error")
            except:
                pass
            raise  # Re-raise to be caught by outer except
        
        # Step 5: Commit transaction
        print(f"[ONBOARDING] Step 5: Committing transaction...")
        db.commit()
        print(f"[ONBOARDING] ✅ Transaction committed successfully")
        
        # Step 6: Refresh to get ID
        print(f"[ONBOARDING] Step 6: Refreshing user to get ID...")
        db.refresh(new_user)
        user_id = new_user.id
        print(f"[ONBOARDING] ✅ User refreshed - user_id: {user_id}")
        print(f"[ONBOARDING] ========== USER CREATION SUCCESS ==========")
        
    except Exception as e:
        print(f"[ONBOARDING] ========== USER CREATION ERROR ==========")
        print(f"[ONBOARDING] ❌ ERROR: {e}")
        print(f"[ONBOARDING] Error type: {type(e).__name__}")
        print(f"[ONBOARDING] Error class: {e.__class__.__name__}")
        print(f"[ONBOARDING] Error module: {e.__class__.__module__}")
        import traceback
        print(f"[ONBOARDING] Full traceback:\n{traceback.format_exc()}")
        
        try:
            db.rollback()
            print(f"[ONBOARDING] ✅ Transaction rolled back")
        except Exception as rollback_error:
            print(f"[ONBOARDING] ⚠️ Rollback error: {rollback_error}")
        
        # Determine specific error message with detailed analysis
        error_str = str(e).lower()
        error_detail = "Error creating account. Please try again."
        
        # Check error type first (most reliable)
        error_type_name = type(e).__name__.lower()
        error_module = e.__class__.__module__.lower()
        
        print(f"[ONBOARDING] Error analysis:")
        print(f"[ONBOARDING]   - Type name: {error_type_name}")
        print(f"[ONBOARDING]   - Module: {error_module}")
        print(f"[ONBOARDING]   - Error string (first 200 chars): {error_str[:200]}")
        
        if "integrityerror" in error_type_name or "integrity" in error_module:
            # Constraint violation — fail closed; never mutate schema at runtime.
            print(f"[ONBOARDING] Detected: IntegrityError (constraint violation)")
            if "users_name_key" in error_str or ("unique" in error_str and "name" in error_str):
                error_detail = "Registration failed. Please try again."
            elif "foreign key" in error_str or "fk_" in error_str or "references" in error_str:
                error_detail = "Database foreign key constraint error. Please contact support."
            elif "check" in error_str or "check constraint" in error_str:
                error_detail = "Database check constraint error. Please contact support."
            elif "not null" in error_str or "null value" in error_str or "null constraint" in error_str:
                error_detail = "Required field is missing. Please contact support."
            else:
                # Generic constraint error - don't leak details
                error_detail = "Registration failed. Please try again."
        elif "operationalerror" in error_type_name or "operational" in error_module:
            print(f"[ONBOARDING] Detected: OperationalError")
            if "connection" in error_str or "connect" in error_str or "could not connect" in error_str:
                error_detail = "Cannot connect to database. Please check if the database server is running."
            elif "timeout" in error_str:
                error_detail = "Database connection timeout. Please try again."
            else:
                error_detail = "Database operation error. Please try again."
        elif "programmingerror" in error_type_name or "programming" in error_module:
            print(f"[ONBOARDING] Detected: ProgrammingError")
            if "relation" in error_str and "does not exist" in error_str:
                error_detail = "Database table not found. Please run database migrations."
            elif "column" in error_str and "does not exist" in error_str:
                error_detail = "Database column not found. Please run database migrations."
            else:
                error_detail = "Database schema error. Please contact support."
        elif "connection" in error_str or "connect" in error_str or "could not connect" in error_str:
            error_detail = "Cannot connect to database. Please check if the database server is running."
        elif "relation" in error_str and "does not exist" in error_str:
            error_detail = "Database table not found. Please run database migrations."
        elif "unique" in error_str or "duplicate" in error_str or "already exists" in error_str:
            # Multiple users with same name are allowed - this should not happen
            error_detail = "Database constraint error. Please try again."
        elif "permission" in error_str or "access" in error_str:
            error_detail = "Database permission error. Please contact support."
        elif "timeout" in error_str:
            error_detail = "Database connection timeout. Please try again."
        
        print(f"[ONBOARDING] Final error detail: {error_detail}")
        print(f"[ONBOARDING] ========== END ERROR ANALYSIS ==========")
        raise HTTPException(status_code=500, detail=error_detail)
    
    # Step 4: Generate greeting message - NEVER FAILS
    initial_message = ""
    
    if user_id:
        try:
            print(f"[ONBOARDING] Step 7: Generating greeting from GPT for user_id: {user_id}")
            print(f"[ONBOARDING] User name from payload: '{name}'")
            # STEP 2: Use name from payload (always available, required)
            user_name_for_gpt = name.strip()
            # V1 language policy: default English, but fully support fa/ar via Accept-Language or user preference.
            from backend.app.services.i18n.request_lang import resolve_request_lang

            greeting_lang = resolve_request_lang(request, db=db, user_id=user_id)
            brain = ConversationBrain(db, language=greeting_lang)
            initial_message = brain.get_initial_message(user_id, user_name_for_gpt, greeting_lang)
            print(f"[ONBOARDING] ✅ GPT greeting generated successfully")
        except Exception as gpt_error:
            print(f"[ONBOARDING] ⚠️ GPT failed (non-critical), using fallback: {gpt_error}")
            # GPT failure is NOT critical - use fallback
            from backend.app.services.i18n.request_lang import resolve_request_lang
            greeting_lang = resolve_request_lang(request, db=db, user_id=user_id)
            if greeting_lang == "fa":
                initial_message = "سلام! من صدی‌ام و خیلی خوشحالم که اینجایی. کنارت هستم؛ امروز چطوره؟"
            elif greeting_lang == "ar":
                initial_message = "أهلاً! أنا صدي وسعيدة جداً بوجودك. أنا بجانبك؛ كيف يومك؟"
            else:
                initial_message = "Hi! I'm Sedi, and I'm really glad you're here. I'm by your side. How is your day going?"
            print(f"[ONBOARDING] ✅ Using fallback greeting")
    else:
        # Fallback if user_id is None (shouldn't happen, but just in case)
        print(f"[ONBOARDING] ⚠️ WARNING: user_id is None, using fallback greeting")
        # Use default English greeting
        initial_message = "Hi! I'm Sedi, and I'm really glad you're here. I'm by your side. How is your day going?"
    
    # Step 5: Return success - ALWAYS with user_id
    if user_id is None:
        print(f"[ONBOARDING] ❌ CRITICAL: user_id is None after user creation!")
        raise HTTPException(
            status_code=500,
            detail="User created but could not retrieve user ID. Please try again."
        )
    
    print(f"[ONBOARDING] ✅ SUCCESS - Returning response with user_id: {user_id}")
    from backend.app.services.i18n.request_lang import resolve_request_lang
    response_lang = resolve_request_lang(request, db=db, user_id=user_id)
    return {
        "user_id": user_id,
        "message": initial_message,
        "language": response_lang
    }


# ---------------- Get Greeting ----------------
@router.get("/greeting")
def get_greeting(
    auth_user: User = Depends(get_current_user),
    user_id: Optional[int] = Query(None),
    lang: str = Query("en"),
    name: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    Get personalized greeting for user. Requires Bearer JWT.
    user_id query is optional (defaults to authenticated user); if provided must match JWT.
    """
    effective_user_id = user_id if user_id is not None else auth_user.id
    if effective_user_id != auth_user.id:
        raise HTTPException(
            status_code=403,
            detail="user_id does not match authenticated user",
        )

    print(f"[GREETING] Getting greeting for user_id: {auth_user.id}, name: '{name}', lang: {lang}")

    brain = ConversationBrain(db, language=lang)
    greeting_result = brain.get_greeting(auth_user.id, user_name=name)
    
    # get_greeting returns dict with message
    greeting_message = greeting_result.get("message", "") if isinstance(greeting_result, dict) else str(greeting_result)
    
    print(f"[GREETING] Greeting generated: '{greeting_message[:50]}...'")
    
    return {
        "message": greeting_message,
        "language": lang,
        "user_id": auth_user.id
    }


# ---------------- Get User History ----------------
@router.get("/history")
def get_user_history(
    user: User = Depends(get_current_user),
    user_id: Optional[int] = Query(None),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """
    Get conversation history for user. Requires Bearer JWT.
    user_id query is optional (defaults to authenticated user); if provided must match JWT.
    """
    effective_user_id = user_id if user_id is not None else user.id
    if effective_user_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="user_id does not match authenticated user",
        )

    from backend.app.services.i7.governed_raw import links_of_turn, voice_of_turn
    from backend.app.services.i7.retention import query_eligible_raw

    memories = query_eligible_raw(db, user.id, limit=limit)

    return {
        "user_id": user.id,
        "messages": [
            {
                "id": m.id,
                "user_message": m.user_message,
                "sedi_response": m.sedi_response,
                "language": m.language,
                "created_at": m.created_at.isoformat(),
                **({"links": _turn_links} if (_turn_links := links_of_turn(m)) else {}),  # R-107 am.3
                **({"voice": _turn_voice} if (_turn_voice := voice_of_turn(m)) else {}),  # R-185 V1a: the turn came from a voice message
            }
            for m in memories
        ]
    }
