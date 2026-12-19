# app/main.py
import os
from asyncio import to_thread
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime
from backend.app.routers import (
    auth,
    auth_otp,
    interact,
    health,
    lifestyle,
    notifications,
    ai_core,
    conditions,
    device,
    devices,
    decision,
    memory,
    user_knowledge,
    user_medications,
    user_places,
    plans as plans_router,
    user_profile_facts,
    user_caregivers,
    user_dependents,
    user_gate2,
    knowledge,
    knowledge_admin,
    knowledge_base,
    care_gate3,
    health_care,
    health_subjects,
    system,
    i5_iran_directory,
    i8_actions,
)
from backend.app.routers import memory_attachments, ops, schedule_done, status_report, voice
from backend.app.core import api_surface
from backend.app.core.process_role import should_start_scheduler
from backend.app.core.scheduler import start_scheduler  # For automatic notifications
from backend.app.services.voice.mana_pilot import prepare_mana_pilot

# ------------------ Create FastAPI Application ------------------
@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.mana_pilot = await to_thread(prepare_mana_pilot)
    yield


app = FastAPI(
    title="Sedi Intelligent Health Assistant",
    description=(
        "Sedi is an AI-based health assistant that provides continuous, personalized care. "
        "It supports multilingual interaction (English base + Persian + Arabic) "
        "and integrates GPT-powered intelligence, adaptive memory, and emotional engagement."
    ),
    version="2.0.1",
    lifespan=lifespan,
    # Pilot hardening: the API documentation is off unless SEDI_EXPOSE_DOCS is true (app.openapi() still works).
    **api_surface.docs_urls(os.environ),
)

# R-138: a refused heavy task (only when SEDI_ENTITLEMENT_ENFORCE_ENABLED) answers 429 with a stable code; the internal fair-use cap is never exposed.
from fastapi.responses import JSONResponse  # noqa: E402
from backend.app.services.plans.entitlements import PlanLimitReached  # noqa: E402


@app.exception_handler(PlanLimitReached)
async def _plan_limit_reached(request: Request, exc: PlanLimitReached):
    from backend.app.services.plans.entitlements import limit_payload

    return JSONResponse(status_code=429, content=limit_payload(exc.decision))


# ------------------ CORS Configuration ------------------
# Pilot hardening: the native app needs no CORS; browsers only for origins listed in CORS_ALLOW_ORIGINS.
origins = api_surface.cors_origins(os.environ)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    """nosniff / frame deny / no referrer / no-store on every response; HSTS only over real HTTPS."""
    response = await call_next(request)
    https = api_surface.request_is_https(request.url.scheme, request.headers.get("x-forwarded-proto"))
    for name, value in api_surface.security_headers(https=https).items():
        response.headers.setdefault(name, value)
    return response


@app.middleware("http")
async def capacity_request_observability(request: Request, call_next):
    """Lightweight request duration + inflight (no body/PHI logging)."""
    from backend.app.core.capacity_observability import track_request

    route = request.url.path
    with track_request(route):
        return await call_next(request)


# ------------------ Main Routes (Routers) ------------------
app.include_router(system.router, tags=["System"])  # GET /health for monitoring (Freeze B1)
app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(auth_otp.router, prefix="/auth", tags=["Authentication"])
app.include_router(interact.router, prefix="/interact", tags=["Interaction"])
app.include_router(health.router, prefix="/health", tags=["Health Data"])
app.include_router(lifestyle.router, prefix="/lifestyle", tags=["Lifestyle Data"])
app.include_router(status_report.router, prefix="/status-report", tags=["Status Report"])
app.include_router(notifications.router, prefix="/notifications", tags=["Notifications"])
app.include_router(ai_core.router, prefix="/ai_core", tags=["AI Core"])
app.include_router(conditions.router, prefix="/conditions", tags=["Medical Conditions"])
app.include_router(device.router, prefix="/device", tags=["Device"])
app.include_router(devices.router, prefix="/devices", tags=["Devices"])
app.include_router(health_subjects.router, prefix="/health-subjects", tags=["Health Subjects"])
app.include_router(decision.router)
app.include_router(memory.router, prefix="/memory", tags=["Memory"])
app.include_router(memory_attachments.router, prefix="/memory", tags=["Memory"])
app.include_router(voice.router, prefix="/voice", tags=["Voice"])
app.include_router(user_knowledge.router, prefix="/user", tags=["User"])
app.include_router(user_medications.router, prefix="/user", tags=["User"])
app.include_router(schedule_done.router, prefix="/user", tags=["User"])  # R-031: user-done actions -> I7
app.include_router(user_profile_facts.router, prefix="/user", tags=["User"])
app.include_router(user_places.router, prefix="/user", tags=["User"])
app.include_router(plans_router.router, prefix="/plans", tags=["Plans"])  # R-138
app.include_router(user_caregivers.router, prefix="/user", tags=["User"])
app.include_router(user_dependents.router, prefix="/user", tags=["User"])
app.include_router(user_gate2.router, prefix="/user", tags=["User"])
app.include_router(knowledge.router, prefix="/knowledge", tags=["Knowledge"])
app.include_router(knowledge_admin.router, prefix="/knowledge/admin", tags=["Knowledge Admin"])
app.include_router(knowledge_base.router, prefix="/knowledge-base", tags=["Knowledge Base"])
app.include_router(care_gate3.router, prefix="/care", tags=["Care Intelligence"])
app.include_router(health_care.router, prefix="/health", tags=["Health Care"])
app.include_router(ops.router)
app.include_router(i5_iran_directory.router)
app.include_router(i8_actions.router)

# ------------------ Activate Scheduler ------------------
# Capacity: API workers set SEDI_DISABLE_SCHEDULER=1 or SEDI_PROCESS_ROLE=api
# so only one scheduler/background process runs recurring jobs.
def _should_start_scheduler() -> bool:
    """Return False if tests, API role, or SEDI_DISABLE_SCHEDULER; True otherwise."""
    return should_start_scheduler()


if _should_start_scheduler():
    start_scheduler()

# ------------------ Root Endpoint for Testing ------------------
@app.get("/")
def root():
    return {
        "status": "Sedi AI Backend Running ✅",
        "version": "2.0.1",
        "base_language": "en",
        "supported_languages": ["en", "fa", "ar"],
        "server_time": datetime.utcnow(),
        "message": "Welcome to Sedi – your intelligent, caring, and proactive health companion 🌿"
    }
