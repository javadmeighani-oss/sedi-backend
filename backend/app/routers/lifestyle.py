# app/routers/lifestyle.py
import os
from fastapi import APIRouter, Depends, Query, HTTPException, Request
from sqlalchemy.orm import Session
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, ConfigDict, Field

from backend.app.database import get_db
from backend.app import models
from backend.app.schemas import APIResponse, ErrorInfo
from backend.app.services.memory import build_memory_context
from backend.app.services.lifestyle.summary_service import generate_summary
from backend.app.services.i6.consent_service import ConsentDenied
from backend.app.services.i6.memory_writes import MemoryWriteError, write_fact
from backend.app.routers.auth_otp import get_current_user


router = APIRouter()


@router.get("/health-hr", response_model=APIResponse)
def lifestyle_health_hr(
    range_key: str = Query("7d", description="7d|30d|3m|1y"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """SELF-only I9 HR status + latest value + bounded rollup history (presentation)."""
    from backend.app.services.lifestyle.a3_health_hr_projection import (
        build_lifestyle_hr_projection,
    )

    return APIResponse(
        ok=True,
        data=build_lifestyle_hr_projection(db, auth_user.id, range_key=range_key),
    )


@router.get("/schedule-actions", response_model=APIResponse)
def lifestyle_schedule_actions(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Compact I8 active actions for My Schedule (distinct from UserEvent)."""
    from backend.app.services.lifestyle.a3_schedule_i8_projection import (
        build_lifestyle_i8_schedule_projection,
    )

    return APIResponse(
        ok=True, data=build_lifestyle_i8_schedule_projection(db, auth_user.id)
    )


@router.get("/weekly-plan", response_model=APIResponse)
def lifestyle_weekly_plan(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Read-only 7-day I8 nutrition/exercise projection. No generation side effects."""
    from backend.app.services.lifestyle.a3_weekly_plan_projection import (
        build_lifestyle_weekly_plan_projection,
    )

    return APIResponse(
        ok=True, data=build_lifestyle_weekly_plan_projection(db, auth_user.id)
    )


class ActionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(..., description="done | skipped")
    reason: Optional[str] = Field(None, description="no_time|too_hard|not_feeling_well|dont_like|forgot|other")


@router.post("/actions/{action_id}/review", response_model=APIResponse)
def lifestyle_action_review(
    action_id: int,
    payload: ActionReviewRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """End-of-day/week review of one I8 plan action (owner only): done or skipped (+ bounded reason)."""
    from backend.app.services.i8.action_review import ActionReviewError, record_review

    try:
        data = record_review(
            db, actor_user_id=auth_user.id, action_id=action_id, outcome=payload.outcome, reason=payload.reason
        )
    except ActionReviewError as exc:
        status = 404 if exc.code == "ACTION_NOT_FOUND" else (403 if exc.code == "ACTION_OWNER_MISMATCH" else 422)
        raise HTTPException(status_code=status, detail=exc.code)
    return APIResponse(ok=True, data=data)


def _plan_domain(domain: str) -> str:
    if domain not in ("nutrition", "exercise"):
        raise HTTPException(status_code=422, detail="DOMAIN_INVALID")
    return domain


class PlanSettingsRequest(BaseModel):
    """Any subset of the reminder / weekly-review settings of one plan (ISO weekdays 1=Mon..7=Sun; lead = minutes before)."""

    model_config = ConfigDict(extra="forbid")
    days: Optional[List[int]] = None
    lead: Optional[int] = Field(None, description="null = reminders off; 0 | 15 | 30")
    review_weekday: Optional[int] = None
    review_time: Optional[str] = Field(None, min_length=5, max_length=5, description="HH:MM")


@router.get("/plan-settings", response_model=APIResponse)
def lifestyle_plan_settings(
    domain: str = Query("nutrition", description="nutrition|exercise"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from backend.app.services.i8.plan_settings import get_plan_settings

    return APIResponse(ok=True, data={"domain": _plan_domain(domain), "settings": get_plan_settings(db, auth_user.id, domain)})


@router.put("/plan-settings", response_model=APIResponse)
def lifestyle_plan_settings_save(
    payload: PlanSettingsRequest,
    domain: str = Query("nutrition", description="nutrition|exercise"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reminder days / lead and the weekly-review day of one plan (stored in I6, applied to the plan's items)."""
    from backend.app.services.i8.plan_settings import PlanSettingsError, save_plan_settings

    _plan_domain(domain)
    patch = payload.model_dump(exclude_unset=True)
    try:
        settings = save_plan_settings(db, auth_user.id, domain, patch)
    except PlanSettingsError as exc:
        raise HTTPException(status_code=422, detail=exc.code)
    except ConsentDenied:
        return APIResponse(ok=False, error=ErrorInfo(code="CONSENT_DENIED", message="Memory consent required."))
    except MemoryWriteError as exc:
        return APIResponse(ok=False, error=ErrorInfo(code="MEMORY_WRITE_ERROR", message=str(exc)))
    return APIResponse(ok=True, data={"domain": domain, "settings": settings})


class PlanBuildRequest(BaseModel):
    """The setup sheet: the same fields Sedi asks in chat. Everything is optional; the allergy answer is required for meals."""

    model_config = ConfigDict(extra="forbid")
    domain: str = "nutrition"
    goal: Optional[str] = Field(None, max_length=120)
    avoid: Optional[str] = Field(None, max_length=240, description="foods to avoid (free text)")
    allergies: Optional[str] = Field(None, max_length=240)
    no_allergies: Optional[bool] = None
    meal_times: Optional[Dict[str, str]] = Field(None, description="breakfast|lunch|dinner|snack -> HH:MM")
    exercise_time: Optional[str] = Field(None, min_length=5, max_length=5)
    settings: Optional[PlanSettingsRequest] = None
    mode: str = Field("simple", description="simple (one plan) | pro (nutrition + exercise from one set of answers)")
    exercise_days: Optional[List[int]] = Field(None, description="pro mode: the workout weekdays (ISO 1..7)")


class LifestyleReportRequest(BaseModel):
    """R-126 P2: one report - a free sentence («یک ساعت فوتبال») or a known activity + minutes, and/or the energy before / after (1-5)."""

    model_config = ConfigDict(extra="forbid")
    text: Optional[str] = Field(None, max_length=400)
    activity: Optional[str] = Field(None, max_length=32)
    minutes: Optional[int] = Field(None, ge=1, le=600)
    energy_before: Optional[int] = Field(None, ge=1, le=5)
    energy_after: Optional[int] = Field(None, ge=1, le=5)
    feedback: Optional[str] = Field(None, max_length=12, description="R-146: how the move felt - easy | ok | hard | unsuitable | pain")
    channel: str = Field("schedule", description="chat | notification | schedule (the Lifestyle page)")


@router.get("/today", response_model=APIResponse)
def lifestyle_today(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-126 P2: the ONE «امروز» read model (chat, the Lifestyle icon and notifications read the same): today's target, the week, the path stage,
    today's focus muscles and the coach line."""
    from backend.app.services.i8.today import today_state

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    return APIResponse(ok=True, data=today_state(db, auth_user.id, lang))


class EnergyProfileRequest(BaseModel):
    """R-133 P1: the user's own daily-energy choices. ``goal`` = lose | maintain | gain; ``pregnant`` = true | false | null (not answered).
    The eating-disorder signal is never set here (only Sedi's reading of the chat sets it)."""

    model_config = ConfigDict(extra="forbid")
    goal: Optional[str] = Field(None, max_length=16)
    pregnant: Optional[bool] = None
    day: Optional[str] = Field(None, max_length=8, description="sit | stand | hard - how the day mostly goes")
    burn_share: Optional[float] = Field(None, ge=0.2, le=0.6, description="R-133 P2a: the part of a reduction done by exercise (default 0.4)")


@router.get("/energy", response_model=APIResponse)
def lifestyle_energy(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-133 P1: the daily energy budget (range, goal, what the guard changed) + the user's stored choices (never the eating-disorder signal)."""
    from backend.app.services.i8 import energy_budget as eb
    from backend.app.services.i8.today import today_state

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    state = today_state(db, auth_user.id, lang)
    stored = eb.get_profile(db, auth_user.id)
    return APIResponse(ok=True, data={"energy": state.get("energy"), "line": state.get("energy_line"),
                                      "profile": {"goal": stored["goal"], "pregnant": stored["pregnant"], "day": stored["day"], "burn_share": stored["burn_share"]}})


@router.put("/energy", response_model=APIResponse)
def lifestyle_energy_save(
    payload: EnergyProfileRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-133 P1: save the goal / the pregnancy answer (consent-gated I6 fact), then return the new budget."""
    from backend.app.services.i8 import energy_budget as eb
    from backend.app.services.i8.today import today_state

    patch = {k: getattr(payload, k) for k in payload.model_fields_set if k in ("goal", "pregnant", "day", "burn_share")}
    try:
        stored = eb.save_profile(db, auth_user.id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:  # noqa: BLE001 - e.g. no consent to write
        raise HTTPException(status_code=409, detail="ENERGY_PROFILE_NOT_SAVED")
    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    state = today_state(db, auth_user.id, lang)
    return APIResponse(ok=True, data={"energy": state.get("energy"), "line": state.get("energy_line"),
                                      "profile": {"goal": stored["goal"], "pregnant": stored["pregnant"], "day": stored["day"], "burn_share": stored["burn_share"]}})


@router.get("/progress", response_model=APIResponse)
def lifestyle_progress(
    days: int = Query(30, ge=7, le=3660, description="7..3660 days; up to 92 = daily points, longer = weekly points"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-133 am.6: the charts of change and progress (activity energy, minutes, weight, energy level) read from the user's lifelong ledger."""
    from backend.app.services.i8.progress import series

    return APIResponse(ok=True, data=series(db, auth_user.id, days))


@router.get("/burn-options", response_model=APIResponse)
def lifestyle_burn_options(
    kcal: Optional[int] = Query(None, ge=20, le=1500, description="kcal to burn; omitted = what is left of today's burn target"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-133 P2a: REAL «how» options (activity + minutes) fitted to the user's weight, life stage and own activities. [] when no honest figure is possible."""
    from backend.app.services.i8 import body_model as bm
    from backend.app.services.i8 import burn_options as bo
    from backend.app.services.i8.today import today_state, _profile
    from datetime import date

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    state = today_state(db, auth_user.id, lang)
    energy = state.get("energy") or {}
    day = date.fromisoformat(state["day"]) if state.get("day") else date.today()
    prof = _profile(db, auth_user.id, day)
    target = kcal or ((state.get("account") or {}).get("burn") or {}).get("left_kcal")
    opts = [] if energy.get("state") == "withheld" else bo.options(prof.get("weight_kg"), target, prof.get("stage"), preferred=bo.preferred_activities(db, auth_user.id, day),
                                                                   scale=bo.feedback_scale(db, auth_user.id, day))
    return APIResponse(ok=True, data={"kcal": target, "options": [{"activity": o["activity"], "name": bm.name("activity", o["activity"], lang), "minutes": o["minutes"]} for o in opts],
                                      "line": bo.line(opts, target, lang) if energy.get("state") != "withheld" else ""})


_SLOT_SHARE = {"breakfast": 0.25, "lunch": 0.35, "dinner": 0.30, "snack": 0.12}  # share of the day's top intake one meal slot may fill (app chips)


@router.get("/eat-options", response_model=APIResponse)
def lifestyle_eat_options(
    kcal: Optional[int] = Query(None, ge=20, le=2500, description="kcal to eat; omitted = what is still open of today's intake range"),
    slot: Optional[str] = Query(None, max_length=12, description="breakfast | lunch | dinner | snack | drink (the app's time-of-day chips)"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-133 P2b: REAL foods + portions that fill the kcal (never an allergen the user named; the allergy answer comes first). ``needs_allergies`` = ask it in chat."""
    from datetime import date

    from backend.app.services.i8 import food_chat as fc
    from backend.app.services.i8 import food_energy as fe
    from backend.app.services.i8.today import today_state

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    state = today_state(db, auth_user.id, lang)
    energy = state.get("energy") or {}
    if energy.get("state") == "withheld":
        return APIResponse(ok=True, data={"kcal": None, "options": [], "needs_allergies": False, "withheld": True})
    known, allergens = fc._allergens(db, auth_user.id)
    if not known:
        return APIResponse(ok=True, data={"kcal": kcal, "options": [], "needs_allergies": True, "withheld": False})
    intake = (state.get("account") or {}).get("intake") or {}
    target = kcal or intake.get("left_to_low") or intake.get("left_to_high")
    if not kcal and slot in _SLOT_SHARE and target and energy.get("high"):
        # Codex P2 (PR 256): a time of the day asks for ITS share of the day, not for everything still open (breakfast must not try to fill 2200 kcal)
        target = min(int(target), int(round(_SLOT_SHARE[slot] * float(energy["high"]), -1)))
    day = date.fromisoformat(state["day"]) if state.get("day") else date.today()
    prefer = fc._eaten_foods(db, auth_user.id, day)
    if slot == "drink":  # R-133 am.9: drinks are their own chip
        opts = fe.drink_options(allergens=allergens, prefer=prefer, day_index=day.toordinal())
    else:
        opts = fe.options(target, allergens=allergens, prefer=prefer, goal=energy.get("goal_effective") or "maintain", slot=slot if slot in fe.SLOTS else None)
    return APIResponse(ok=True, data={"kcal": target, "needs_allergies": False, "withheld": False, "slot": slot,
                                      "options": [_food_row(o, lang) for o in opts],
                                      "line": fc._options_text(opts, lang) if opts else ""})


def _food_row(o: dict, lang: str) -> dict:
    """One food line for the app: key, name, portion, unit (key + word in the user's language) and approximate kcal."""
    from backend.app import sedi_copy
    from backend.app.services.i8 import food_energy as fe

    unit = fe.FOODS[o["food"]]["unit"]
    return {"food": o["food"], "name": fe.name(o["food"], lang), "qty": o.get("qty", 1.0), "unit": unit,
            "unit_label": sedi_copy.t(f"today.food.unit.{unit}", lang), "kcal": o.get("kcal") if o.get("kcal") is not None else fe.kcal_of(o["food"], o.get("qty", 1.0))}


@router.get("/meals", response_model=APIResponse)
def lifestyle_meals(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-133 am.10 (the app's «حساب امروز»): what the user reported eating TODAY (one row per meal, with its foods) + the foods they eat most (the «put your own food» chips).
    Read-only; never raises into the page (a failure is an empty list)."""
    from backend.app.services.i8 import food_chat as fc
    from backend.app.services.i8 import food_energy as fe
    from backend.app.services.i8 import today as td

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    meals, mine = [], []
    try:
        day = td._local_today(db, auth_user.id, None)
        for r in td._rows(db, auth_user.id, td.LEDGER_MEAL, day, day):
            items = [i for i in (r.get("items") or []) if i.get("food") in fe.FOODS]
            if items:
                meals.append({"slot": r.get("slot"), "kcal": int(r.get("kcal") or 0), "items": [_food_row({**i, "kcal": fe.kcal_of(i["food"], float(i.get("qty") or 1.0))}, lang) for i in items]})
        mine = [_food_row({"food": f, "qty": 1.0}, lang) for f in fc._eaten_foods(db, auth_user.id, day) if f in fe.FOODS]
    except Exception:  # noqa: BLE001
        pass
    return APIResponse(ok=True, data={"meals": meals, "eaten_kcal": sum(m["kcal"] for m in meals) or None, "my_foods": mine})


class MealReportRequest(BaseModel):
    """R-133 am.10: one meal the user adds in the app - a free sentence («املت و چای»), or foods chosen from the lists ({food, qty}), and an optional time of the day."""

    model_config = ConfigDict(extra="forbid")
    text: Optional[str] = Field(None, max_length=300)
    items: Optional[List[Dict[str, Any]]] = Field(None, max_length=12)
    slot: Optional[str] = Field(None, max_length=12)


@router.post("/meal", response_model=APIResponse)
def lifestyle_meal(
    payload: MealReportRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-133 am.10: record a meal into the one ledger (same owner as the chat), then return the updated «امروز».
    422 NOT_RECOGNISED when no known food was found (the app then sends the user to the chat, where Sedi asks the size); 409 WITHHELD when the energy account is withheld."""
    from backend.app.services.i8 import food_energy as fe
    from backend.app.services.i8 import today as td

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    state = td.today_state(db, auth_user.id, lang)
    if (state.get("energy") or {}).get("state") == "withheld":
        raise HTTPException(status_code=409, detail="WITHHELD")
    items = []
    for i in payload.items or []:
        try:
            food, qty = str(i.get("food")), float(1.0 if i.get("qty") is None else i.get("qty"))  # an explicit 0 stays 0 and is refused below (Codex P2, PR 256)
        except (TypeError, ValueError):
            continue
        if food in fe.FOODS and 0 < qty <= 20:
            items.append({"food": food, "qty": qty})
    if not items and payload.text:
        items = fe.find(payload.text)
    kcal = fe.energy(items) if items else 0
    slot = payload.slot if payload.slot in td.SLOTS else None
    if not items or kcal <= 0:
        raise HTTPException(status_code=422, detail="NOT_RECOGNISED")
    meal = td.log_meal(db, auth_user.id, items, kcal, slot=slot, channel="schedule")
    if meal is None:
        raise HTTPException(status_code=422, detail="NOT_RECOGNISED")
    return APIResponse(ok=True, data={"meal": meal, "today": td.today_state(db, auth_user.id, lang)})


@router.post("/report", response_model=APIResponse)
def lifestyle_report(
    payload: LifestyleReportRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-126 P2: record what the user did (report-first) into the one ledger, then return the updated «امروز»."""
    from backend.app.services.i8 import today as td

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    activity, minutes = payload.activity, payload.minutes
    if payload.text and not activity:
        parsed = td.parse_report(payload.text)
        if parsed:
            activity, minutes = parsed["activity"], minutes or parsed["minutes"]
    try:
        report = None
        if activity:
            report = td.log_activity(db, auth_user.id, activity, minutes, channel=payload.channel,
                                     energy_before=payload.energy_before, energy_after=payload.energy_after, feedback=payload.feedback)
        else:
            for moment, level in (("before", payload.energy_before), ("after", payload.energy_after)):
                if level is not None:
                    td.log_energy(db, auth_user.id, level, moment=moment, channel=payload.channel)
            if payload.energy_before is None and payload.energy_after is None:
                raise ValueError("NOTHING_TO_REPORT")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return APIResponse(ok=True, data={"report": report, "today": td.today_state(db, auth_user.id, lang)})


# ---- R-145..R-148: durable programmes (made by Sedi in conversation - there is NO create endpoint here) --------------------------------------------
class ProgrammeFeedbackRequest(BaseModel):
    """The user's feedback on a programme (or one of its items): easy | ok | hard | unsuitable | pain, optionally with a sentence."""

    model_config = ConfigDict(extra="forbid")
    rating: str = Field(..., max_length=12)
    text: Optional[str] = Field(None, max_length=300)
    item: Optional[str] = Field(None, max_length=16)
    channel: str = Field("schedule", description="chat | notification | schedule")


class ProgrammeDoneRequest(BaseModel):
    """«I did this item of the programme» - one tap; recorded in the same ledger as a free report, tagged with the programme."""

    model_config = ConfigDict(extra="forbid")
    item: str = Field(..., max_length=16)
    minutes: Optional[int] = Field(None, ge=1, le=600)
    energy_before: Optional[int] = Field(None, ge=1, le=5)
    energy_after: Optional[int] = Field(None, ge=1, le=5)
    feedback: Optional[str] = Field(None, max_length=12)
    channel: str = Field("schedule", description="chat | notification | schedule")


class ProgrammeSkipRequest(BaseModel):
    """«I did NOT do this item today» + the bounded reason (no_time | tired | pain | too_hard | other)."""

    model_config = ConfigDict(extra="forbid")
    item: str = Field(..., max_length=16)
    reason: str = Field(..., max_length=12)
    channel: str = Field("schedule", description="chat | notification | schedule")


class ProgrammeStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(..., max_length=12, description="active | paused | done | archived")


class ProgrammeRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., min_length=1, max_length=80, description="the new name of the programme")


def _programme_error(exc: Exception):
    """ProgrammeError -> 404 (unknown programme / item) or 422; consent / memory errors keep the APIResponse shape of the other lifestyle writes."""
    from backend.app.services.i8.programmes import ProgrammeError

    if isinstance(exc, ProgrammeError):
        raise HTTPException(status_code=404 if exc.code.endswith("_NOT_FOUND") else 422, detail=exc.code)
    if isinstance(exc, ConsentDenied):
        return APIResponse(ok=False, error=ErrorInfo(code="CONSENT_DENIED", message="Memory consent required."))
    if isinstance(exc, MemoryWriteError):
        return APIResponse(ok=False, error=ErrorInfo(code="MEMORY_WRITE_ERROR", message=str(exc)))
    raise exc


@router.get("/programmes", response_model=APIResponse)
def lifestyle_programmes(
    domain: Optional[str] = Query(None, description="nutrition | exercise; omitted = both"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-145 / R-147: every programme card Sedi prepared with the user - items with the session kcal, weekly / monthly progress percent, last feedback."""
    from backend.app.services.i8 import programmes as pg

    if domain is not None and domain not in pg.DOMAINS:
        raise HTTPException(status_code=422, detail="DOMAIN_INVALID")
    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    return APIResponse(ok=True, data={"programmes": pg.list_programmes(db, auth_user.id, domain, lang=lang)})


@router.get("/programmes/{programme_id}/progress", response_model=APIResponse)
def lifestyle_programme_progress(
    programme_id: str,
    days: int = Query(30, ge=7, le=3660),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-148: the chart OF THIS programme (done vs planned sessions, energy / minutes or intake, weekly + monthly percent, feedback counts)."""
    from backend.app.services.i8 import programmes as pg

    data = pg.progress(db, auth_user.id, programme_id, days)
    if data is None:
        raise HTTPException(status_code=404, detail="PROGRAMME_NOT_FOUND")
    return APIResponse(ok=True, data=data)


@router.post("/programmes/{programme_id}/feedback", response_model=APIResponse)
def lifestyle_programme_feedback(
    programme_id: str,
    payload: ProgrammeFeedbackRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-146 / R-147: the user's feedback on a programme card - kept on the card AND in the ledger Sedi reads in chat, notifications and the load of tomorrow's moves."""
    from backend.app.services.i8 import programmes as pg

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    try:
        result = pg.add_feedback(db, auth_user.id, programme_id, payload.rating, payload.text, item_key=payload.item, channel=payload.channel, lang=lang)
    except Exception as exc:  # noqa: BLE001 - mapped below
        return _programme_error(exc)
    return APIResponse(ok=True, data={"line": result["line"], "programme": pg.view(db, auth_user.id, result["programme"], lang=lang)})


@router.post("/programmes/{programme_id}/done", response_model=APIResponse)
def lifestyle_programme_done(
    programme_id: str,
    payload: ProgrammeDoneRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The user did one item of the programme: one ledger row (same owners as a free report), then the optional feedback."""
    from backend.app.services.i8 import programmes as pg

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    try:
        result = pg.record_done(db, auth_user.id, programme_id, payload.item, minutes=payload.minutes, energy_before=payload.energy_before,
                                energy_after=payload.energy_after, feedback=payload.feedback, channel=payload.channel)
    except Exception as exc:  # noqa: BLE001 - mapped below
        return _programme_error(exc)
    card = pg.find(db, auth_user.id, programme_id)
    return APIResponse(ok=True, data={"report": result.get("report"), "line": pg.feedback_line(payload.feedback, lang) if payload.feedback else "",
                                      "programme": pg.view(db, auth_user.id, card, lang=lang) if card else None})


@router.post("/programmes/{programme_id}/skip", response_model=APIResponse)
def lifestyle_programme_skip(
    programme_id: str,
    payload: ProgrammeSkipRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-159: «not done» with the reason - on the card, in the ledger, in I7; pain / too hard also adjust tomorrow's load."""
    from backend.app.services.i8 import programmes as pg

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    try:
        result = pg.record_skip(db, auth_user.id, programme_id, payload.item, payload.reason, channel=payload.channel, lang=lang)
    except Exception as exc:  # noqa: BLE001 - mapped below
        return _programme_error(exc)
    return APIResponse(ok=True, data={"line": result["line"], "programme": pg.view(db, auth_user.id, result["programme"], lang=lang)})


@router.get("/programmes/{programme_id}/nutrition", response_model=APIResponse)
def lifestyle_programme_nutrition(
    programme_id: str,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-160: the food suggestions that go with this exercise programme - a light bite BEFORE and a recovery bite AFTER the session."""
    from backend.app.services.i8 import programme_nutrition as pn
    from backend.app.services.i8 import programmes as pg

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    card = pg.find(db, auth_user.id, programme_id)
    if card is None:
        raise HTTPException(status_code=404, detail="PROGRAMME_NOT_FOUND")
    return APIResponse(ok=True, data=pn.pairing(db, auth_user.id, card, lang))


@router.patch("/programmes/{programme_id}", response_model=APIResponse)
def lifestyle_programme_status(
    programme_id: str,
    payload: ProgrammeStatusRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Pause / resume / finish / archive a programme (the user can always take it back - R-021)."""
    from backend.app.services.i8 import programmes as pg

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    try:
        card = pg.set_status(db, auth_user.id, programme_id, payload.status, lang=lang)
    except Exception as exc:  # noqa: BLE001 - mapped below
        return _programme_error(exc)
    return APIResponse(ok=True, data={"programme": pg.view(db, auth_user.id, card, lang=lang)})


@router.post("/programmes/{programme_id}/rename", response_model=APIResponse)
def lifestyle_programme_rename(
    programme_id: str,
    payload: ProgrammeRenameRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-168: rename a programme from its own card."""
    from backend.app.services.i8 import programmes as pg

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    try:
        card = pg.rename(db, auth_user.id, programme_id, payload.title, lang=lang)
    except Exception as exc:  # noqa: BLE001 - mapped below
        return _programme_error(exc)
    return APIResponse(ok=True, data={"programme": pg.view(db, auth_user.id, card, lang=lang)})


@router.delete("/programmes/{programme_id}", response_model=APIResponse)
def lifestyle_programme_delete(
    programme_id: str,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-168: delete a programme (soft - the history stays in memory and PATCH status=active brings it back)."""
    from backend.app.services.i8 import programmes as pg

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    try:
        pg.delete(db, auth_user.id, programme_id, lang=lang)
    except Exception as exc:  # noqa: BLE001 - mapped below
        return _programme_error(exc)
    return APIResponse(ok=True, data={"deleted": True, "id": programme_id})


@router.post("/plan/build", response_model=APIResponse)
def lifestyle_plan_build(
    payload: PlanBuildRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Build (or adjust) this week's plan right from the setup sheet, with the same composer chat uses."""
    from backend.app.services.i8.plan_builder import PlanBuildError, build_plan, build_pro
    from backend.app.services.i8.plan_settings import PlanSettingsError

    _plan_domain(payload.domain)
    if payload.mode not in ("simple", "pro"):
        raise HTTPException(status_code=422, detail="MODE_INVALID")
    # R-138: starting a nutrition/exercise programme is a counted task (refusal only when enforcement is ON).
    from backend.app.services.plans import entitlements as _plans

    _plan_kind = "nutrition_program" if payload.domain == "nutrition" else "exercise_program"
    _plans.require(db, auth_user.id, _plan_kind)
    setup = payload.model_dump(exclude_unset=True, exclude={"domain", "settings", "mode"})
    setup["settings"] = payload.settings.model_dump(exclude_unset=True) if payload.settings else {}
    try:
        language = getattr(auth_user, "preferred_language", None)
        data = (
            build_pro(db, auth_user.id, setup, language)
            if payload.mode == "pro"
            else build_plan(db, auth_user.id, payload.domain, setup, language)
        )
    except (PlanBuildError, PlanSettingsError) as exc:
        raise HTTPException(status_code=422, detail=exc.code)
    except ConsentDenied:
        return APIResponse(ok=False, error=ErrorInfo(code="CONSENT_DENIED", message="Memory consent required."))
    except MemoryWriteError as exc:
        return APIResponse(ok=False, error=ErrorInfo(code="MEMORY_WRITE_ERROR", message=str(exc)))
    _plans.record(db, auth_user.id, _plan_kind)  # R-138
    return APIResponse(ok=True, data=data)


@router.get("/weekly-report", response_model=APIResponse)
def lifestyle_weekly_report(
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """R-074 step 5b: the user's own week in one report (done / not done by domain + plan reviews), read-only."""
    from backend.app.services.i8.weekly_user_report import build_weekly_user_report

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    return APIResponse(ok=True, data=build_weekly_user_report(db, auth_user.id, language=lang))


@router.get("/weekly-review", response_model=APIResponse)
def lifestyle_weekly_review(
    domain: str = Query("nutrition", description="nutrition|exercise"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """How the current week went, from what the user marked (read-only)."""
    from backend.app.services.i8.weekly_review import build_weekly_review

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    return APIResponse(ok=True, data=build_weekly_review(db, auth_user.id, _plan_domain(domain), language=lang))


@router.get("/plan-progress", response_model=APIResponse)
def lifestyle_plan_progress(
    domain: str = Query("exercise", description="nutrition|exercise"),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The motivation panel: this week's sessions, the week strip, streak weeks, total and best, and Sedi's line (read-only)."""
    from backend.app.services.i8.plan_stats import build_progress

    lang = (getattr(auth_user, "preferred_language", None) or "fa")
    return APIResponse(ok=True, data=build_progress(db, auth_user.id, _plan_domain(domain), language=lang))


class ActionEditRequest(BaseModel):
    """The user's own correction of one plan item: any subset of time, title, note, duration (exercise)."""

    model_config = ConfigDict(extra="forbid")
    local_time: Optional[str] = Field(None, min_length=5, max_length=5, description="HH:MM, the user's local time")
    title: Optional[str] = Field(None, min_length=1, max_length=120)
    note: Optional[str] = Field(None, max_length=240)
    duration_minutes: Optional[int] = Field(None, ge=5, le=180)


class ActionReplaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(..., min_length=1, max_length=64, description="An item_id offered by /alternatives")


def _action_edit_http_error(exc) -> HTTPException:
    status = 404 if exc.code == "ACTION_NOT_FOUND" else (403 if exc.code == "ACTION_OWNER_MISMATCH" else 422)
    return HTTPException(status_code=status, detail=exc.code)


@router.patch("/actions/{action_id}", response_model=APIResponse)
def lifestyle_action_edit(
    action_id: int,
    payload: ActionEditRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The user corrects one plan item: time, title, note or duration (owner only, ACTIVE items only)."""
    from backend.app.services.i8.action_edit import ActionEditError, edit_action

    try:
        data = edit_action(
            db,
            actor_user_id=auth_user.id,
            action_id=action_id,
            local_time=payload.local_time,
            title=payload.title,
            note=payload.note,
            duration_minutes=payload.duration_minutes,
        )
    except ActionEditError as exc:
        raise _action_edit_http_error(exc)
    return APIResponse(ok=True, data=data)


@router.get("/actions/{action_id}/alternatives", response_model=APIResponse)
def lifestyle_action_alternatives(
    action_id: int,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Up to 3 other catalogue items that fit this item's slot and the user's allergies / dislikes / limits."""
    from backend.app.services.i8.action_edit import ActionEditError, list_alternatives

    try:
        items = list_alternatives(db, actor_user_id=auth_user.id, action_id=action_id)
    except ActionEditError as exc:
        raise _action_edit_http_error(exc)
    return APIResponse(ok=True, data={"alternatives": items})


@router.post("/actions/{action_id}/replace", response_model=APIResponse)
def lifestyle_action_replace(
    action_id: int,
    payload: ActionReplaceRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The user swaps this item for one of its alternatives (an item the rules would not have refused)."""
    from backend.app.services.i8.action_edit import ActionEditError, replace_action_item

    try:
        data = replace_action_item(db, actor_user_id=auth_user.id, action_id=action_id, item_id=payload.item_id)
    except ActionEditError as exc:
        raise _action_edit_http_error(exc)
    return APIResponse(ok=True, data=data)


@router.delete("/actions/{action_id}", response_model=APIResponse)
def lifestyle_action_remove(
    action_id: int,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The user takes one plan item out of this week (owner only, ACTIVE items only)."""
    from backend.app.services.i8.action_edit import ActionEditError, remove_action

    try:
        data = remove_action(db, actor_user_id=auth_user.id, action_id=action_id)
    except ActionEditError as exc:
        raise _action_edit_http_error(exc)
    return APIResponse(ok=True, data=data)


def _require_admin(request: Request) -> None:
    """Fail-closed admin guard: ADMIN_TOKEN must be set; X-Admin-Token must match."""
    expected = os.environ.get("ADMIN_TOKEN", "").strip()
    if not expected:
        raise HTTPException(status_code=403, detail="admin_disabled")
    header_token = (request.headers.get("X-Admin-Token") or "").strip()
    if header_token != expected:
        raise HTTPException(status_code=403, detail="forbidden")


# -------------------- Request/Response Models --------------------

class LifestyleEntry(BaseModel):
    """Single lifestyle fact entry"""
    domain: str = Field(..., description="Memory domain (e.g., 'lifestyle')")
    key: str = Field(..., description="Fact key (e.g., 'sleep_duration_hours')")
    value: Any = Field(..., description="Fact value (will be stored as JSON)")
    confidence: float = Field(default=0.7, ge=0.0, le=1.0, description="Confidence score")
    source: str = Field(default="manual", description="Source: 'chat' | 'device' | 'manual'")


class LifestyleUpdateRequest(BaseModel):
    """Request model for lifestyle update (authenticated user only; no user_id)."""

    model_config = ConfigDict(extra="forbid")

    entries: List[LifestyleEntry] = Field(..., description="List of lifestyle facts to update")
    health_subject_id: Optional[int] = Field(
        None,
        description="If set and not SELF, rejected — Lifestyle OTHER not supported without schema",
    )


def _reject_other_lifestyle_subject(db: Session, account_user_id: int, health_subject_id: Optional[int]) -> None:
    """SELF-only lifestyle: OTHER health_subject_id fail-closed (no SELF data under OTHER)."""
    if health_subject_id is None:
        return
    from backend.app.services.i9.health_subject_service import (
        HealthSubjectAccessDenied,
        require_account_subject_access,
        resolve_canonical_active_self_subject,
    )

    try:
        subject = require_account_subject_access(db, account_user_id, int(health_subject_id))
    except HealthSubjectAccessDenied as exc:
        raise HTTPException(status_code=403, detail="health_subject_id not authorized") from exc
    self_subject = resolve_canonical_active_self_subject(db, account_user_id)
    is_self = self_subject is not None and int(self_subject.id) == int(subject.id)
    if not is_self:
        raise HTTPException(
            status_code=409,
            detail={
                "ok": False,
                "error": {
                    "code": "LIFESTYLE_OTHER_UNSUPPORTED",
                    "message": "Lifestyle is available for SELF HealthSubject only",
                },
            },
        )


# -------------------- Endpoints --------------------

@router.post("/update", response_model=APIResponse)
def update_lifestyle(
    request: LifestyleUpdateRequest,
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Update lifestyle facts for the authenticated user.

    Upserts facts into UserMemoryFact (domain+key unique per user).
    Requires Bearer JWT. user_id is derived from the token only.
    """
    _reject_other_lifestyle_subject(db, auth_user.id, request.health_subject_id)
    user_id = auth_user.id
    updated_facts = []
    errors = []

    for entry in request.entries:
        try:
            fact = write_fact(
                db,
                user_id,
                entry.domain,
                entry.key,
                entry.value,
                source=entry.source,
                provenance_class="USER_STATED",
                commit=True,
            )
            updated_facts.append({
                "domain": fact.domain,
                "key": fact.key,
                "fact_id": fact.id,
            })
        except ConsentDenied:
            errors.append(f"Consent denied ({entry.domain}/{entry.key})")
        except MemoryWriteError as e:
            errors.append(f"Invalid entry ({entry.domain}/{entry.key}): {str(e)}")
        except Exception as e:
            errors.append(f"Error updating {entry.domain}/{entry.key}: {str(e)}")

    if errors:
        return APIResponse(
            ok=False,
            error=ErrorInfo(
                code="UPDATE_ERROR",
                message=f"Some entries failed: {', '.join(errors)}",
            ),
            data={"updated": updated_facts, "errors": errors},
        )

    return APIResponse(
        ok=True,
        data={
            "updated_count": len(updated_facts),
            "facts": updated_facts,
        },
    )


@router.get("/context", response_model=APIResponse)
def get_lifestyle_context(
    health_subject_id: Optional[int] = Query(default=None),
    auth_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get compact memory context for the authenticated user (SELF only if subject set)."""
    _reject_other_lifestyle_subject(db, auth_user.id, health_subject_id)
    context = build_memory_context(db, auth_user.id)
    return APIResponse(ok=True, data=context.to_dict())


# -------------------- GET /lifestyle/summary (Stage 17.1) --------------------
@router.get("/summary", response_model=APIResponse)
def get_lifestyle_summary(
    auth_user: models.User = Depends(get_current_user),
    lang: str = Query("en", description="Response language: en, fa, ar"),
    health_subject_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    """
    Get lifestyle summary for frontend display.
    Composes: What I know, Recent patterns, Next suggested check-in.
    Requires Bearer JWT. OTHER subject fail-closed.
    """
    _reject_other_lifestyle_subject(db, auth_user.id, health_subject_id)
    data = generate_summary(db, auth_user.id, language=lang)
    return APIResponse(ok=True, data=data)


# -------------------- Admin: GET /lifestyle/admin/candidates --------------------
@router.get("/admin/candidates", response_model=APIResponse)
def admin_list_candidates(
    request: Request,
    user_id: int = Query(..., description="User ID"),
    status: str = Query("pending", description="Filter by status: pending, accepted, rejected"),
    db: Session = Depends(get_db),
):
    """Admin: List fact candidates for a user. Requires configured ADMIN_TOKEN and matching X-Admin-Token."""
    _require_admin(request)
    rows = (
        db.query(models.UserFactCandidate)
        .filter(
            models.UserFactCandidate.user_id == user_id,
            models.UserFactCandidate.status == status,
        )
        .order_by(models.UserFactCandidate.created_at.desc())
        .limit(100)
        .all()
    )
    items = [
        {
            "id": r.id,
            "domain": r.domain,
            "key": r.key,
            "value_json": r.value_json,
            "confidence": r.confidence,
            "is_explicit": r.is_explicit,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return APIResponse(ok=True, data={"candidates": items, "count": len(items)})


# -------------------- Admin: POST /lifestyle/admin/candidates/{id}/decision --------------------
class CandidateDecisionRequest(BaseModel):
    status: str = Field(..., description="accepted or rejected")


@router.post("/admin/candidates/{candidate_id}/decision", response_model=APIResponse)
def admin_candidate_decision(
    request: Request,
    candidate_id: int,
    body: CandidateDecisionRequest,
    db: Session = Depends(get_db),
):
    """Admin: Accept or reject a fact candidate. Requires configured ADMIN_TOKEN and matching X-Admin-Token."""
    _require_admin(request)
    if body.status not in ("accepted", "rejected"):
        return APIResponse(ok=False, error=ErrorInfo(code="INVALID_STATUS", message="status must be accepted or rejected"))
    cand = db.query(models.UserFactCandidate).filter(models.UserFactCandidate.id == candidate_id).first()
    if not cand:
        return APIResponse(ok=False, error=ErrorInfo(code="NOT_FOUND", message="Candidate not found."))
    if body.status == "accepted":
        from backend.app.services.memory.memory_contract import MemoryContract

        valid, err = MemoryContract.validate_fact(cand.domain, cand.key)
        if not valid:
            return APIResponse(
                ok=False,
                error=ErrorInfo(code="INVALID_FACT", message=err or "Invalid fact"),
            )
        try:
            import json

            val = json.loads(cand.value_json)
            write_fact(
                db,
                cand.user_id,
                cand.domain,
                cand.key,
                val,
                source="chat",
                provenance_class="USER_CONFIRMED",
                commit=False,
            )
        except ConsentDenied:
            return APIResponse(
                ok=False,
                error=ErrorInfo(code="CONSENT_DENIED", message="Memory consent required."),
            )
        except MemoryWriteError as e:
            return APIResponse(
                ok=False,
                error=ErrorInfo(code="MEMORY_WRITE_ERROR", message=str(e)),
            )
        except Exception as e:
            return APIResponse(
                ok=False,
                error=ErrorInfo(code="WRITE_ERROR", message=str(e)),
            )
    cand.status = body.status
    db.add(cand)
    db.commit()
    return APIResponse(ok=True, data={"id": candidate_id, "status": body.status})


# -------------------- Admin: GET /lifestyle/admin/source_preview --------------------
@router.get("/admin/source_preview", response_model=APIResponse)
def admin_source_preview(
    request: Request,
    type: str = Query(..., description="Source type: daily_summary, user_fact, user_memory_fact, user_profile_knowledge, memory_turn, candidate_fact"),
    id: int = Query(..., description="Source record ID"),
    db: Session = Depends(get_db),
):
    """Admin: Safe preview of a source for debugging and RAG validation. Requires configured ADMIN_TOKEN and matching X-Admin-Token."""
    _require_admin(request)
    preview: Optional[Dict[str, Any]] = None
    if type == "daily_summary":
        row = db.query(models.DailyMemorySummary).filter(models.DailyMemorySummary.id == id).first()
        if row:
            s = (row.summary or "")[:200]
            preview = {"date": row.created_at.isoformat() if row.created_at else None, "snippet": s}
    elif type == "user_fact":
        row = db.query(models.UserFact).filter(models.UserFact.id == id).first()
        if row:
            preview = {"key": row.key, "value_json": row.value_json}
    elif type == "user_memory_fact":
        row = db.query(models.UserMemoryFact).filter(models.UserMemoryFact.id == id).first()
        if row:
            preview = {"domain": row.domain, "key": row.key, "value_json": row.value_json}
    elif type == "user_profile_knowledge":
        row = db.query(models.UserProfileKnowledge).filter(models.UserProfileKnowledge.id == id).first()
        if row:
            s = (row.baseline_summary or "")[:200]
            preview = {"snippet": s, "updated_at": row.updated_at.isoformat() if row.updated_at else None}
    elif type == "memory_turn":
        row = db.query(models.Memory).filter(models.Memory.id == id).first()
        if row:
            preview = {"created_at": row.created_at.isoformat() if row.created_at else None}
    elif type == "candidate_fact":
        row = db.query(models.UserFactCandidate).filter(models.UserFactCandidate.id == id).first()
        if row:
            preview = {"domain": row.domain, "key": row.key, "value_json": row.value_json}
    else:
        return APIResponse(ok=False, error=ErrorInfo(code="INVALID_TYPE", message=f"Unknown type: {type}"))
    if not preview:
        return APIResponse(ok=False, error=ErrorInfo(code="NOT_FOUND", message=f"Source not found: type={type}, id={id}"))
    return APIResponse(ok=True, data={"type": type, "id": id, "preview": preview})
