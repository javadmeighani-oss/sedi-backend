# app/core/scheduler.py
import os
import time
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.base import SchedulerAlreadyRunningError
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from fastapi import Depends
import pytz
import json

from backend.app.database import get_db
from backend.app.models import User, Notification, Device, UserMedication, Medication
from backend.app.services.notification_engine import DecisionEngine
from backend.app.core.conversation.memory import ConversationMemory
from backend.app.services.memory import MemoryRepository, build_memory_context

# -------------------------------
# Scheduling and Check Settings
# -------------------------------
CHECK_INTERVAL_HOURS = 2       # Health check interval (every 2 hours)
INACTIVE_HOURS = 4             # Canonical PRESENCE_REENGAGEMENT: idle >= 4h since last chat
REENGAGEMENT_COOLDOWN_HOURS = 6  # Min hours between PRESENCE/ENGAGEMENT siblings
REENGAGEMENT_MAX_PER_DAY = 2     # Max PRESENCE_REENGAGEMENT (+ sibling) per local day
MORNING_HOUR = 9               # V1 Daily Smart Touchpoint hour (user-local 09:00)
MORNING_CHECK_INTERVAL_MIN = 10  # Check for morning notifications every 10 minutes
INACTIVITY_CHECK_INTERVAL_MIN = 15  # Check for inactivity every 15 minutes
ENGAGEMENT_NUDGE_INACTIVE_HOURS = 3  # Legacy 3h nudge (retained; not scheduled in V1)
ENGAGEMENT_MAX_PER_DAY = int(os.getenv("ENGAGEMENT_MAX_PER_DAY", "3"))  # Legacy compat
ENGAGEMENT_MIN_HOURS = int(os.getenv("ENGAGEMENT_MIN_HOURS", "3"))  # Legacy compat
ENGAGEMENT_CHECK_INTERVAL_MIN = 10  # Legacy; job not registered in V1
DELIVERY_PENDING_INTERVAL_MIN = 5  # Run notification delivery outbox every 5 minutes
# Device disconnected: if last_seen_at older than threshold, create notification (dedupe: once per 6h per device)
DEVICE_DISCONNECTED_THRESHOLD_MIN = int(os.getenv("DEVICE_DISCONNECTED_THRESHOLD_MIN", "15"))
DEVICE_DISCONNECTED_CHECK_INTERVAL_MIN = 15  # Run check every 15 minutes
# Medication reminders: loop over UserMedication, create reminder (dedupe per med per 8h)
MEDICATION_REMINDER_CHECK_INTERVAL_MIN = 15  # Run every 15 minutes

# Gate 5-D: Raw signal processing (disabled by default via env flag)
_RAW_SIGNAL_PROCESSING_LOCK_KEY = 0x73656472  # 'sedr' in hex

scheduler = BackgroundScheduler(timezone=pytz.timezone("Asia/Tehran"))

# -------------------------------
# Function: Check inactive users (UPDATED - Phase 9.4)
# -------------------------------
def _recent_engagement_family_count(
    db: Session,
    *,
    user_id: int,
    since: datetime,
) -> int:
    """Count PRESENCE_REENGAGEMENT + ENGAGEMENT_NUDGE siblings after cutoff (exclusive)."""
    from sqlalchemy import and_, or_

    from backend.app.services.i10.policy_types import I10SemanticFamily

    family_filter = or_(
        Notification.semantic_family.in_(
            (
                I10SemanticFamily.PRESENCE_REENGAGEMENT.value,
                I10SemanticFamily.ENGAGEMENT_NUDGE.value,
            )
        ),
        Notification.type == "connection_ping",
        Notification.template_key.in_(("connection_ping", "engagement_nudge")),
    )
    return (
        db.query(Notification)
        .filter(
            Notification.user_id == user_id,
            family_filter,
            or_(
                and_(
                    Notification.scheduled_for.isnot(None),
                    Notification.scheduled_for > since,
                ),
                and_(
                    Notification.scheduled_for.is_(None),
                    Notification.created_at > since,
                ),
            ),
        )
        .count()
    )


def run_inactivity_notifications():
    """
    Canonical 4h PRESENCE_REENGAGEMENT (connection_ping).
    Runs every 15 minutes, but only creates notifications if:
    - User has real A3 chat activity baseline (Memory) and is idle 4+ hours
    - Not more than 2 reengagement siblings per calendar day
    - Not more than once per 6 hours across PRESENCE_REENGAGEMENT + ENGAGEMENT_NUDGE

    Capacity: same-tick keyset pages (no unbounded User.all()).
    """
    from backend.app.core.capacity_observability import track_span
    from backend.app.core.scheduler_user_batch import iter_users_bounded
    from backend.app.services.i10.interaction_recorder import get_last_chat_activity_at

    with track_span("scheduler_job", job_id="inactivity_notifications") as meta:
        scanned = 0
        with next(get_db()) as db:
            now = datetime.utcnow()
            decision_engine = DecisionEngine(db)

            for user in iter_users_bounded(db):
                scanned += 1
                try:
                    # Chat evidence only — not notification LIKE/DISLIKE presence
                    last_chat = get_last_chat_activity_at(db, user.id)

                    if last_chat is None:
                        # Fail-safe: no trustworthy chat baseline (do not invent)
                        continue

                    time_since = now - last_chat
                    if time_since < timedelta(hours=INACTIVE_HOURS):
                        continue

                    # Dedupe: max 2 presence/engagement siblings per USER-LOCAL day
                    from backend.app.services.i10.interaction_recorder import (
                        count_engagement_family_on_user_local_day,
                    )

                    if (
                        count_engagement_family_on_user_local_day(
                            db, user_id=user.id, when=now
                        )
                        >= REENGAGEMENT_MAX_PER_DAY
                    ):
                        continue

                    # Cooldown: >=6h between siblings (shared with legacy ENGAGEMENT_NUDGE)
                    cooldown_threshold = now - timedelta(hours=REENGAGEMENT_COOLDOWN_HOURS)
                    if _recent_engagement_family_count(db, user_id=user.id, since=cooldown_threshold) > 0:
                        continue

                    try:
                        memory_context = build_memory_context(db, user.id)
                    except Exception as e:
                        print(f"[Sedi Scheduler] Failed to build memory context for user {user.id}: {e}")
                        memory_context = None

                    notif = decision_engine.create_connection_ping(
                        user_id=user.id,
                        memory_context=memory_context,
                        scheduled_for=now
                    )

                    if notif:
                        hours_since = int(time_since.total_seconds() / 3600)
                        print(f"[Sedi Scheduler] Connection ping created for user {user.id} ({hours_since}h inactive)")
                    else:
                        print(f"[Sedi Scheduler] Connection ping skipped for user {user.id} (duplicate or error)")
                except Exception:
                    print(f"[Sedi Scheduler] inactivity isolated failure user_id={user.id}")
                    continue
        meta["batch_size"] = scanned


# -------------------------------
# Function: Check daily health status
# -------------------------------
def check_health_status():
    from backend.app.core.scheduler_user_batch import iter_users_bounded

    with next(get_db()) as db:
        for user in iter_users_bounded(db):
            # For simple testing, use a fixed health summary
            # Note: Health alerts should be created by health data evaluation, not scheduled checks
            # This function is kept for backward compatibility but does not create notifications
            # to avoid spam. Actual health alerts are created via DecisionEngine.create_health_alert()
            _ = user.id
            pass


# -------------------------------
# Function: Send morning greeting (UPDATED - Phase 9.4)
# -------------------------------
def run_morning_notifications():
    """
    V1 Daily Smart Touchpoint — single DAILY_WELLNESS_DIGEST per user-local day.

    Runs every 10 minutes; creates only when:
    - User-local time is within 09:00 ± 10 minutes (fixed; prefs not used for schedule)
    - No DAILY_WELLNESS_DIGEST already exists for that user-local calendar date

    Does NOT create morning_brief (legacy API retained elsewhere for compatibility).

    Capacity: same-tick keyset pages (no unbounded User.all()).
    """
    from backend.app.core.capacity_observability import track_span
    from backend.app.core.scheduler_user_batch import iter_users_bounded
    from backend.app.services.gate4.scheduler_timing import (
        should_run_daily_smart_touchpoint,
        user_local_calendar_date,
    )
    from backend.app.services.i10.policy_types import I10SemanticFamily

    with track_span("scheduler_job", job_id="morning_notifications") as meta:
        scanned = 0
        with next(get_db()) as db:
            now = datetime.utcnow()
            decision_engine = DecisionEngine(db)

            for user in iter_users_bounded(db):
                scanned += 1
                try:
                    now_utc = now.replace(tzinfo=pytz.UTC)
                    # R-023: a timing/frequency dislike moves the digest to another slot instead of stopping it.
                    from backend.app.services.i10.plan_progress import preferred_digest_local_time

                    if not should_run_daily_smart_touchpoint(
                        db,
                        user,
                        now_utc,
                        local_time=preferred_digest_local_time(db, user.id),
                    ):
                        continue

                    local_date = user_local_calendar_date(db, user, now_utc)
                    # Local-day dedupe for the single daily smart family
                    already = (
                        db.query(Notification.id)
                        .filter(
                            Notification.user_id == user.id,
                            Notification.semantic_family
                            == I10SemanticFamily.DAILY_WELLNESS_DIGEST.value,
                            Notification.template_key == "daily_wellness_digest",
                            Notification.source_id == local_date.isoformat(),
                        )
                        .first()
                    )
                    if already is not None:
                        continue

                    digest_notif = decision_engine.create_daily_wellness_digest(
                        user_id=user.id,
                        scheduled_for=now,
                    )
                    if digest_notif:
                        print(f"[Sedi Scheduler] Daily wellness digest created for user {user.id}")
                    else:
                        print(f"[Sedi Scheduler] Daily wellness digest skipped for user {user.id}")
                except Exception:
                    print(f"[Sedi Scheduler] morning isolated failure user_id={user.id}")
                    continue
        meta["batch_size"] = scanned
    
# -------------------------------
# Save notification to database
# -------------------------------
def save_notification(db: Session, user_id: int, message: str, notif_type: str):
    # Use DecisionEngine instead of direct Notification creation
    decision_engine = DecisionEngine(db)
    
    # Map scheduler notification types to DecisionEngine methods
    if notif_type == "morning_summary":
        notif = decision_engine.create_insight_notification(
            user_id=user_id,
            insight_text=message,
            priority="normal"
        )
    elif notif_type == "health_check":
        notif = decision_engine.create_insight_notification(
            user_id=user_id,
            insight_text=message,
            priority="normal"
        )
    elif notif_type == "inactive_ping":
        notif = decision_engine.create_insight_notification(
            user_id=user_id,
            insight_text=message,
            priority="low"
        )
    else:
        # Release B2.1: Use connection_ping type instead of legacy REMINDER
        from backend.app.services.notification_engine import DecisionEngine
        decision_engine = DecisionEngine(db)
        # Use create_insight_notification which maps to connection_ping
        notif = decision_engine.create_insight_notification(
            user_id=user_id,
            insight_text=message,
            priority="normal"
        )
    
    print(f"[Sedi Scheduler] Notification created for user {user_id} → {notif_type}")


# -------------------------------
# Stage 16.6: Engagement nudge (inactive 3h+, max 3/day, dedupe engagement:user_id:date:bucket)
# -------------------------------
def run_engagement_nudge():
    """
    Existing ENGAGEMENT_NUDGE@3h semantic (retained, not redesigned).

    Eligibility window is bounded to [3h, 4h) so it cannot double-send with the
    canonical 4h PRESENCE_REENGAGEMENT (connection_ping) path.

    Capacity: same-tick keyset pages (no unbounded User.all()).
    """
    from backend.app.core.capacity_observability import track_span
    from backend.app.core.scheduler_user_batch import iter_users_bounded
    from backend.app.services.i10.interaction_recorder import get_last_user_presence_at

    with track_span("scheduler_job", job_id="engagement_nudge") as meta:
        scanned = 0
        with next(get_db()) as db:
            now = datetime.utcnow()
            today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            decision_engine = DecisionEngine(db)
            for user in iter_users_bounded(db):
                scanned += 1
                try:
                    last_presence = get_last_user_presence_at(db, user.id)
                    if last_presence is None:
                        continue
                    time_since = now - last_presence
                    if time_since < timedelta(hours=ENGAGEMENT_NUDGE_INACTIVE_HOURS):
                        continue
                    # Dual-path lock: at >=4h the canonical PRESENCE_REENGAGEMENT owns the window
                    if time_since >= timedelta(hours=INACTIVE_HOURS):
                        continue
                    # Stage 16.6.2: Max engagement nudges per day (channel=engagement for indexed query)
                    today_engagement = (
                        db.query(Notification)
                        .filter(
                            Notification.user_id == user.id,
                            Notification.channel == "engagement",
                            Notification.created_at >= today_start,
                        )
                        .count()
                    )
                    if today_engagement >= ENGAGEMENT_MAX_PER_DAY:
                        continue
                    # Shared sibling cooldown with connection_ping / PRESENCE_REENGAGEMENT
                    min_hours_ago = now - timedelta(hours=ENGAGEMENT_MIN_HOURS)
                    if _recent_engagement_family_count(db, user_id=user.id, since=min_hours_ago) > 0:
                        continue
                    try:
                        memory_context = build_memory_context(db, user.id)
                    except Exception as e:
                        print(f"[Sedi Scheduler] Failed memory context user {user.id}: {e}")
                        memory_context = None
                    notif = decision_engine.create_engagement_nudge(
                        user_id=user.id,
                        memory_context=memory_context,
                        scheduled_for=now,
                    )
                    if notif:
                        print(f"[Sedi Scheduler] Engagement nudge created for user {user.id}")
                except Exception:
                    print(f"[Sedi Scheduler] engagement isolated failure user_id={user.id}")
                    continue
        meta["batch_size"] = scanned


# -------------------------------
# Device disconnected: last_seen_at older than threshold -> create notification (dedupe per device)
# -------------------------------
# Advisory lock key for device_disconnected (prevents concurrent job overlap)
_DEVICE_DISCONNECTED_LOCK_KEY = 0x73656469  # 'sedi' in hex


def run_device_disconnected_check():
    """
    For each active device: if now - last_seen_at > THRESHOLD (e.g. 15 min),
    create device_disconnected notification. Dedupe: once per device per 6h (handled in notification_engine).
    Uses pg_advisory_lock to prevent duplicate notifications from concurrent runs.
    """
    from sqlalchemy import text
    with next(get_db()) as db:
        # Advisory lock: skip if another instance is already running (prevents duplicates)
        r = db.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": _DEVICE_DISCONNECTED_LOCK_KEY})
        if not (r.scalar() if r else False):
            print("[Sedi Scheduler] device_disconnected skipped: lock held by another run")
            return
        try:
            now = datetime.utcnow()
            cutoff = now - timedelta(minutes=DEVICE_DISCONNECTED_THRESHOLD_MIN)
            decision_engine = DecisionEngine(db)
            # Active devices that have been seen before but not within threshold
            # Capacity: keyset pages (no unbounded Device.all()).
            batch = int(os.getenv("SCHEDULER_DEVICE_SCAN_BATCH_SIZE", "200"))
            batch = max(1, min(500, batch))
            max_per_tick = int(os.getenv("SCHEDULER_DEVICE_SCAN_MAX_PER_TICK", "1000"))
            max_per_tick = max(1, min(5000, max_per_tick))
            after_id = 0
            scanned = 0
            while scanned < max_per_tick:
                page_limit = min(batch, max_per_tick - scanned)
                devices = (
                    db.query(Device)
                    .filter(
                        Device.status == "active",
                        Device.last_seen_at.isnot(None),
                        Device.last_seen_at < cutoff,
                        Device.id > after_id,
                    )
                    .order_by(Device.id.asc())
                    .limit(page_limit)
                    .all()
                )
                if not devices:
                    break
                for dev in devices:
                    scanned += 1
                    try:
                        notif = decision_engine.create_device_disconnected(
                            user_id=dev.user_id,
                            device_id=dev.device_id,
                            scheduled_for=now,
                        )
                        if notif:
                            print(f"[Sedi Scheduler] device_disconnected created for user={dev.user_id} device_id={dev.device_id}")
                    except Exception as e:
                        print(f"[Sedi Scheduler] device_disconnected failed user={dev.user_id} device_id={dev.device_id}: {e}")
                after_id = devices[-1].id
                if len(devices) < page_limit:
                    break
        finally:
            try:
                db.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": _DEVICE_DISCONNECTED_LOCK_KEY})
            except Exception as unlock_err:
                print(f"[Sedi Scheduler] device_disconnected advisory unlock warning: {unlock_err}")


# -------------------------------
# Medication reminders: for each UserMedication create reminder (dedupe per med per 8h)
# -------------------------------
def run_medication_reminders():
    """Create medication reminders from saved schedules or legacy 8h fallback."""
    with next(get_db()) as db:
        from backend.app.services.medication_scheduler import process_medication_reminders

        decision_engine = DecisionEngine(db)
        created = process_medication_reminders(db, decision_engine)
        if created:
            print(f"[Sedi Scheduler] medication_reminders created count={created}")


# -------------------------------
# Gate 5-D: Raw signal batch feature extraction (optional, env-gated)
# -------------------------------
def run_raw_signal_processing():
    """
    Process pending raw signal batches up to env max limit.
    No notifications, DecisionEngine, or clinical side effects.
    """
    from sqlalchemy import text

    from backend.app.services.gate5.raw_signal_feature_extraction import (
        process_pending_raw_signal_batches,
    )
    from backend.app.services.gate5.raw_signal_processing_flags import (
        raw_signal_processing_max_limit,
    )

    with next(get_db()) as db:
        r = db.execute(
            text("SELECT pg_try_advisory_lock(:key)"),
            {"key": _RAW_SIGNAL_PROCESSING_LOCK_KEY},
        )
        if not (r.scalar() if r else False):
            print("[Sedi Scheduler] raw_signal_processing skipped: lock held by another run")
            return
        try:
            t0 = time.perf_counter()
            limit = raw_signal_processing_max_limit()
            summary = process_pending_raw_signal_batches(
                db,
                limit=limit,
                source="scheduler",
                dry_run=False,
            )
            duration_ms = int((time.perf_counter() - t0) * 1000)
            print(
                "[Sedi Scheduler] raw_signal_processing end "
                f"processed={summary.processed} completed={summary.completed} "
                f"failed={summary.failed} skipped={summary.skipped} "
                f"limit={limit} duration_ms={duration_ms}"
            )
        finally:
            try:
                db.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": _RAW_SIGNAL_PROCESSING_LOCK_KEY},
                )
            except Exception as unlock_err:
                print(
                    "[Sedi Scheduler] raw_signal_processing advisory unlock warning: "
                    f"{unlock_err}"
                )


# -------------------------------
# Run notification delivery outbox (mark is_sent)
# -------------------------------
def run_deliver_pending():
    """Query unsent notifications, send via adapter, mark is_sent=true. Idempotent."""
    from backend.app.core.capacity_observability import track_span

    with track_span("scheduler_job", job_id="deliver_pending") as meta:
        print("[Sedi Scheduler] deliver_pending job start")
        from backend.app.services.notifications.delivery_service import DeliveryService
        with next(get_db()) as db:
            service = DeliveryService(db=db)
            sent_count = service.deliver_pending(limit=100)
        meta["batch_size"] = sent_count
        print(f"[Sedi Scheduler] deliver_pending job end sent_count={sent_count}")


# -------------------------------
# Start Scheduler (UPDATED - Phase 9.4)
# -------------------------------
def start_scheduler():
    try:
        if getattr(scheduler, "running", False):
            return
        # Schedule morning notifications check every 10 minutes
        scheduler.add_job(
            run_morning_notifications,
            "interval",
            minutes=MORNING_CHECK_INTERVAL_MIN,
            id="morning_notifications",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )

        # Schedule inactivity notifications check every 15 minutes
        scheduler.add_job(
            run_inactivity_notifications,
            "interval",
            minutes=INACTIVITY_CHECK_INTERVAL_MIN,
            id="inactivity_notifications",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )

        # V1: parallel 3h engagement_nudge is NOT independently scheduled.
        # PRESENCE_REENGAGEMENT (4h chat-idle) is the sole canonical re-engagement path.
        # run_engagement_nudge / create_engagement_nudge retained for compatibility only.
        if scheduler.get_job("engagement_nudge") is not None:
            scheduler.remove_job("engagement_nudge")

        # Schedule health status check every 2 hours (keep existing)
        scheduler.add_job(
            check_health_status,
            "interval",
            hours=CHECK_INTERVAL_HOURS,
            id="health_check",
            replace_existing=True,
        )

        # Schedule notification delivery outbox every N minutes
        # V1: max_instances=1 + coalesce + misfire_grace_time prevent overlap warning
        scheduler.add_job(
            run_deliver_pending,
            "interval",
            minutes=DELIVERY_PENDING_INTERVAL_MIN,
            id="deliver_pending",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )

        # Schedule device disconnected check (last_seen_at > threshold -> notify, dedupe per device)
        scheduler.add_job(
            run_device_disconnected_check,
            "interval",
            minutes=DEVICE_DISCONNECTED_CHECK_INTERVAL_MIN,
            id="device_disconnected_check",
            replace_existing=True,
        )

        # Schedule medication reminder loop (UserMedication -> create_medication_reminder, dedupe 8h per med)
        scheduler.add_job(
            run_medication_reminders,
            "interval",
            minutes=MEDICATION_REMINDER_CHECK_INTERVAL_MIN,
            id="medication_reminders",
            replace_existing=True,
        )

        # Gate 3I-A: Optional KB scheduled fetch (disabled by default)
        # Runs only when SEDI_KB_SCHEDULED_FETCH_ENABLED=true. Never auto-publishes.
        try:
            from backend.app.services.gate3.kb_scheduler import scheduled_fetch_enabled, run_scheduled_kb_fetch

            if scheduled_fetch_enabled():
                kb_interval_min = int(os.getenv("SEDI_KB_SCHEDULED_FETCH_INTERVAL_MIN", "60"))
                kb_interval_min = max(5, min(24 * 60, kb_interval_min))

                def _kb_tick():
                    with next(get_db()) as db:
                        run_scheduled_kb_fetch(db)

                scheduler.add_job(
                    _kb_tick,
                    "interval",
                    minutes=kb_interval_min,
                    id="kb_scheduled_fetch",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=60,
                )
                print(f"[Sedi Scheduler] KB scheduled fetch job enabled interval_min={kb_interval_min}")
        except Exception as e:
            # Fail-safe: do not break existing notification scheduler if KB wiring fails.
            print(f"[Sedi Scheduler] KB scheduled fetch wiring failed: {e}")

        # I5-IMPL-W3-P02 / W6-P01: weekly international knowledge crawler.
        # Job is always registered; body no-ops unless both activation env flags
        # are true. Production ticks use the shared governed weekly callable
        # (DB session + governed source load + advisory lock + deterministic window).
        try:
            from backend.app.services.i5.governed_weekly_runtime import (
                next_weekly_calendar_fire,
                run_weekly_scheduled_job,
                weekly_calendar_trigger_kwargs,
            )
            from backend.app.services.i5.weekly_orchestrator import (
                WEEKLY_ORCHESTRATOR_JOB_ID,
                weekly_orchestrator_enabled,
            )

            def _weekly_orchestrator_tick():
                try:
                    outcome = run_weekly_scheduled_job(persist_ledger=True, acquire_lock=True)
                    print(
                        "[Sedi Scheduler] weekly_international_knowledge_crawler "
                        f"outcome={outcome.outcome} activation={weekly_orchestrator_enabled()} "
                        f"network={outcome.network_executed} detail={outcome.detail}",
                        flush=True,
                    )
                except Exception as exc:
                    print(
                        "[Sedi Scheduler] weekly_international_knowledge_crawler "
                        f"outcome=TICK_ERROR activation={weekly_orchestrator_enabled()} "
                        f"network=false detail={type(exc).__name__}",
                        flush=True,
                    )
                    raise

            cron_kwargs = weekly_calendar_trigger_kwargs()
            next_fire = next_weekly_calendar_fire()
            scheduler.add_job(
                _weekly_orchestrator_tick,
                id=WEEKLY_ORCHESTRATOR_JOB_ID,
                replace_existing=True,
                misfire_grace_time=3600,
                **cron_kwargs,
            )
            print(
                "[Sedi Scheduler] weekly_international_knowledge_crawler registered "
                f"trigger=cron day_of_week={cron_kwargs['day_of_week']} "
                f"hour={cron_kwargs['hour']} minute={cron_kwargs['minute']} "
                f"timezone={cron_kwargs['timezone']} "
                f"max_instances={cron_kwargs['max_instances']} "
                f"coalesce={cron_kwargs['coalesce']} "
                f"enabled={weekly_orchestrator_enabled()} "
                f"next_calendar_fire={next_fire.isoformat()} "
                f"first_run_delay_sec=ignored",
                flush=True,
            )
        except Exception as e:
            print(f"[Sedi Scheduler] weekly orchestrator dormant wiring failed: {e}")

        # Section43/48: I7 lifelong period-summary jobs (dormant unless flag on).
        try:
            from backend.app.database import get_db as _i7_get_db
            from backend.app.services.i7.jobs import (
                DAILY_JOB_ID,
                JOB_IDS,
                JOB_TIMEZONE,
                MONTHLY_JOB_ID,
                WEEKLY_JOB_ID,
                YEARLY_JOB_ID,
                format_i7_run_log,
                format_lifelong_run_log,
                next_cron_fire,
                period_summary_cron_kwargs,
                period_summary_jobs_enabled,
                run_lifelong_profile_sweep,
                run_period_summary_sweep,
            )

            def _i7_summary_tick(summary_type: str):
                job_id = JOB_IDS[summary_type]
                job = scheduler.get_job(job_id)
                next_run = next_cron_fire(summary_type)
                scheduled = ""
                if job is not None and getattr(job, "trigger", None) is not None:
                    scheduled = str(job.trigger)
                if not period_summary_jobs_enabled():
                    with next(_i7_get_db()) as db:
                        result = run_period_summary_sweep(
                            db,
                            summary_type,
                            persist=False,
                            job_id=job_id,
                            scheduled_time=scheduled,
                            next_run_time=next_run,
                        )
                    print(format_i7_run_log(result), flush=True)
                    print(
                        f"[Sedi Scheduler] {summary_type} period summary "
                        "outcome=DORMANT_FLAG_OFF",
                        flush=True,
                    )
                    return
                with next(_i7_get_db()) as db:
                    result = run_period_summary_sweep(
                        db,
                        summary_type,
                        job_id=job_id,
                        scheduled_time=scheduled,
                        next_run_time=next_run,
                    )
                    print(format_i7_run_log(result), flush=True)
                    print(
                        f"[Sedi Scheduler] i7_period_summary_{summary_type.lower()} "
                        f"enabled={result.enabled} users={result.users_seen} "
                        f"rebuilt={result.rebuilt} skipped={result.skipped} "
                        f"failed={result.failed} detail={result.detail}",
                        flush=True,
                    )
                    # CR-04E1: I7-owned lifelong refresh only on DAILY tick.
                    if summary_type == "DAILY":
                        life = run_lifelong_profile_sweep(db, persist=True)
                        print(format_lifelong_run_log(life), flush=True)
                        print(
                            "[Sedi Scheduler] i7_lifelong_profile_sweep "
                            f"enabled={life.enabled} created={life.profiles_created} "
                            f"rebuilt={life.profiles_rebuilt} "
                            f"skipped_active={life.profiles_skipped_active} "
                            f"failed={life.failures} detail={life.detail}",
                            flush=True,
                        )

            for _kind, _job_id in (
                ("DAILY", DAILY_JOB_ID),
                ("WEEKLY", WEEKLY_JOB_ID),
                ("MONTHLY", MONTHLY_JOB_ID),
                ("YEARLY", YEARLY_JOB_ID),
            ):
                job = scheduler.add_job(
                    _i7_summary_tick,
                    id=_job_id,
                    replace_existing=True,
                    misfire_grace_time=3600,
                    kwargs={"summary_type": _kind},
                    **period_summary_cron_kwargs(_kind),
                )
                nxt = next_cron_fire(_kind)
                print(
                    "I7_JOB_REGISTERED "
                    f"job_id={job.id} trigger=cron timezone={JOB_TIMEZONE} "
                    f"next_run_time={nxt} max_instances=1 coalesce=true "
                    f"misfire_grace_time=3600 period_type={_kind} "
                    f"enabled={period_summary_jobs_enabled()}",
                    flush=True,
                )
            print(
                "[Sedi Scheduler] i7 period summary jobs registered "
                f"enabled={period_summary_jobs_enabled()} "
                "daily=00:10 weekly=Mon 00:20 monthly=1st 00:30 "
                "yearly=Jan1 00:40 timezone=Asia/Tehran",
                flush=True,
            )
        except Exception as e:
            print(f"[Sedi Scheduler] i7 period summary job wiring failed: {e}")

        # Gate 5-D: Optional raw signal processing (disabled by default)
        try:
            from backend.app.services.gate5.raw_signal_processing_flags import (
                raw_signal_processing_enabled,
                raw_signal_processing_interval_minutes,
            )

            if raw_signal_processing_enabled():
                rs_interval_min = raw_signal_processing_interval_minutes()
                scheduler.add_job(
                    run_raw_signal_processing,
                    "interval",
                    minutes=rs_interval_min,
                    id="raw_signal_processing",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=60,
                )
                print(
                    "[Sedi Scheduler] Raw signal processing job enabled "
                    f"interval_min={rs_interval_min}"
                )
            else:
                print("[Sedi Scheduler] Raw signal processing job disabled (default)")
        except Exception as e:
            print(f"[Sedi Scheduler] Raw signal processing wiring failed: {e}")

        # Section 10: Event and lifestyle reminder schedulers (disabled by default)
        try:
            from backend.app.services.section10 import feature_flags as s10_flags
            from backend.app.services.section10.event_reminder_scheduler import process_event_reminders
            from backend.app.services.section10.lifestyle_reminder_scheduler import process_lifestyle_reminders

            if s10_flags.event_reminder_scheduler_enabled() or s10_flags.lifestyle_reminder_scheduler_enabled():

                def _section10_reminder_tick():
                    created = 0
                    with next(get_db()) as db:
                        if s10_flags.event_reminder_scheduler_enabled():
                            created += process_event_reminders(db) or 0
                        if s10_flags.lifestyle_reminder_scheduler_enabled():
                            created += process_lifestyle_reminders(db) or 0
                    if created:
                        # Javad 2026-10-28: a reminder promised for 20:52 arrived at 20:59 (5-min enqueue poll + 5-min
                        # outbox poll). Send what was just queued now instead of waiting for the next outbox run.
                        try:
                            run_deliver_pending()
                        except Exception as e:
                            print(f"[Sedi Scheduler] immediate reminder delivery failed (outbox will retry): {e}")

                scheduler.add_job(
                    _section10_reminder_tick,
                    "interval",
                    minutes=1,  # R-026: reminders must fire close to the time the user asked for (was 5, up to +10 with the outbox)
                    id="section10_reminder_schedulers",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=60,
                )
                print("[Sedi Scheduler] Section 10 reminder schedulers wired (flags control execution)")
        except Exception as e:
            print(f"[Sedi Scheduler] Section 10 reminder scheduler wiring failed: {e}")

        try:
            from backend.app.services.section10 import feature_flags as s10_flags
            from backend.app.services.i10.contextual_followup_worker import process_due_follow_up_tasks

            if s10_flags.contextual_followup_enabled():

                def _contextual_followup_tick():
                    with next(get_db()) as db:
                        count = process_due_follow_up_tasks(db)
                        if count:
                            print(f"[Sedi Scheduler] Contextual follow-ups processed: {count}")

                scheduler.add_job(
                    _contextual_followup_tick,
                    "interval",
                    minutes=10,
                    id="i10_contextual_followup_worker",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=60,
                )
                print("[Sedi Scheduler] I10 contextual follow-up worker wired (flag controls execution)")
        except Exception as e:
            print(f"[Sedi Scheduler] I10 contextual follow-up wiring failed: {e}")

        try:
            # R-021 / M5: daily initiative sweep (creates at most one CareFollowUpTask per user per day; the B12 worker
            # delivers it through the smart-notification send guard). Default OFF.
            from backend.app.services.section10 import feature_flags as s10_flags_m5

            if s10_flags_m5.daily_initiative_enabled():
                from backend.app.services.i10.daily_initiative import run_daily_initiative_sweep

                def _daily_initiative_tick():
                    with next(get_db()) as db:
                        count = run_daily_initiative_sweep(db)
                        if count:
                            print(f"[Sedi Scheduler] Daily initiatives created: {count}")

                scheduler.add_job(
                    _daily_initiative_tick,
                    "interval",
                    hours=3,
                    id="i10_daily_initiative_sweep",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=300,
                )
                print("[Sedi Scheduler] Daily initiative sweep wired (flag controls execution)")
        except Exception as e:
            print(f"[Sedi Scheduler] Daily initiative wiring failed: {e}")

        # PD-I8-04B: I8 proactive schedule scan (always registered; body no-ops unless flag ON).
        # Default OFF. Scheduler is trigger producer only — no I8 decision logic here.
        # Cadence is env-configurable (not a hard-coded product cadence).
        try:
            from backend.app.services.i8.feature_flags import (
                I8_PROACTIVE_SCHEDULE_TRIGGER_FLAG,
                i8_proactive_schedule_scan_interval_minutes,
                i8_proactive_schedule_trigger_enabled,
            )
            from backend.app.services.i8.schedule_scan import (
                I8_SCHEDULE_SCAN_JOB_ID,
                run_i8_proactive_schedule_scan_job_with_coaching,
            )

            i8_scan_interval_min = i8_proactive_schedule_scan_interval_minutes()
            scheduler.add_job(
                run_i8_proactive_schedule_scan_job_with_coaching,
                "interval",
                minutes=i8_scan_interval_min,
                id=I8_SCHEDULE_SCAN_JOB_ID,
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=60,
            )
            print(
                "[Sedi Scheduler] I8 proactive schedule scan job registered "
                f"id={I8_SCHEDULE_SCAN_JOB_ID} "
                f"interval_min={i8_scan_interval_min} "
                f"flag={I8_PROACTIVE_SCHEDULE_TRIGGER_FLAG} "
                f"enabled={i8_proactive_schedule_trigger_enabled()} "
                "(default OFF; producer-only; fair in-process cursor)"
            )
        except Exception as e:
            print(f"[Sedi Scheduler] I8 proactive schedule scan wiring failed: {e}")

        # I9: aggregation + personal baseline scheduled sweeps (always registered; dormant unless flag ON).
        try:
            from backend.app.database import get_db as _i9_get_db
            from backend.app.services.i9.jobs import (
                BUCKET_KINDS,
                I9_AGGREGATION_BASELINE_JOBS_FLAG,
                JOB_IDS,
                JOB_TIMEZONE,
                aggregation_baseline_cron_kwargs,
                format_i9_run_log,
                i9_aggregation_baseline_jobs_enabled,
                next_cron_fire,
                run_aggregation_baseline_sweep,
            )

            def _i9_agg_baseline_tick(bucket_kind: str):
                job_id = JOB_IDS[bucket_kind]
                job = scheduler.get_job(job_id)
                scheduled = ""
                if job is not None and getattr(job, "trigger", None) is not None:
                    scheduled = str(job.trigger)
                nxt = next_cron_fire(bucket_kind)
                persist = i9_aggregation_baseline_jobs_enabled()
                with next(_i9_get_db()) as db:
                    result = run_aggregation_baseline_sweep(
                        db,
                        bucket_kind,
                        persist=persist,
                        job_id=job_id,
                        scheduled_time=scheduled,
                        next_run_time=nxt,
                    )
                print(format_i9_run_log(result), flush=True)
                print(
                    f"[Sedi Scheduler] i9_aggregation_baseline_{bucket_kind} "
                    f"enabled={result.enabled} status={result.status} "
                    f"subjects={result.subjects_processed}/{result.subjects_eligible} "
                    f"lock_acquired={result.lock_acquired} detail={result.detail}",
                    flush=True,
                )

            for _kind in BUCKET_KINDS:
                job = scheduler.add_job(
                    _i9_agg_baseline_tick,
                    id=JOB_IDS[_kind],
                    replace_existing=True,
                    misfire_grace_time=3600,
                    kwargs={"bucket_kind": _kind},
                    **aggregation_baseline_cron_kwargs(_kind),
                )
                nxt = next_cron_fire(_kind)
                print(
                    "I9_JOB_REGISTERED "
                    f"job_id={job.id} trigger=cron timezone={JOB_TIMEZONE} "
                    f"next_run_time={nxt} max_instances=1 coalesce=true "
                    f"misfire_grace_time=3600 bucket_kind={_kind} "
                    f"flag={I9_AGGREGATION_BASELINE_JOBS_FLAG} "
                    f"enabled={i9_aggregation_baseline_jobs_enabled()}",
                    flush=True,
                )
            print(
                "[Sedi Scheduler] i9 aggregation/baseline jobs registered "
                f"enabled={i9_aggregation_baseline_jobs_enabled()} "
                "daily=01:10 weekly=Mon 01:20 calendar_month=1st 01:30 "
                "yearly=Jan1 01:40 timezone=Asia/Tehran",
                flush=True,
            )
        except Exception as e:
            print(f"[Sedi Scheduler] i9 aggregation/baseline job wiring failed: {e}")

        try:
            from backend.app.database import get_db as _i10_care_get_db
            from backend.app.services.i10.caregiver_delivery_worker import process_pending_caregiver_delivery_intents
            from backend.app.services.section10.feature_flags import i10_care_network_delivery_enabled

            def _i10_caregiver_delivery_tick():
                with next(_i10_care_get_db()) as db:
                    summary = process_pending_caregiver_delivery_intents(db, limit=50)
                print(f"[Sedi Scheduler] i10_caregiver_delivery summary={summary}", flush=True)

            i10_interval = int(os.getenv("SEDI_I10_CARE_NETWORK_DELIVERY_INTERVAL_MIN", "15"))
            scheduler.add_job(
                _i10_caregiver_delivery_tick,
                "interval",
                minutes=max(5, i10_interval),
                id="i10_caregiver_delivery_worker",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=300,
            )
            print(
                "[Sedi Scheduler] I10 caregiver delivery worker registered "
                f"enabled={i10_care_network_delivery_enabled()} "
                f"flag=SEDI_I10_CARE_NETWORK_DELIVERY_ENABLED "
                f"interval_min={max(5, i10_interval)}",
                flush=True,
            )
        except Exception as e:
            print(f"[Sedi Scheduler] I10 caregiver delivery worker wiring failed: {e}")

        try:
            from backend.app.database import get_db as _i10_digest_get_db
            from backend.app.services.i10.care_digest_producer_worker import run_care_digest_producer_scan
            from backend.app.services.section10.feature_flags import i10_care_digest_producer_enabled

            def _i10_care_digest_producer_tick():
                with next(_i10_digest_get_db()) as db:
                    summary = run_care_digest_producer_scan(db, deliver=False, limit=100)
                print(f"[Sedi Scheduler] i10_care_digest_producer summary={summary}", flush=True)

            digest_interval = int(os.getenv("SEDI_I10_CARE_DIGEST_PRODUCER_INTERVAL_MIN", "60"))
            scheduler.add_job(
                _i10_care_digest_producer_tick,
                "interval",
                minutes=max(15, digest_interval),
                id="i10_care_digest_producer",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=600,
            )
            print(
                "[Sedi Scheduler] I10 care digest producer registered "
                f"enabled={i10_care_digest_producer_enabled()} "
                f"flag=SEDI_I10_CARE_DIGEST_PRODUCER_ENABLED "
                f"interval_min={max(15, digest_interval)}",
                flush=True,
            )
        except Exception as e:
            print(f"[Sedi Scheduler] I10 care digest producer wiring failed: {e}")

        try:
            from backend.app.database import get_db as _i10_care_action_get_db
            from backend.app.services.i10.care_action_producer_worker import run_care_action_producer_scan
            from backend.app.services.section10.feature_flags import i10_care_action_producer_enabled

            def _i10_care_action_producer_tick():
                with next(_i10_care_action_get_db()) as db:
                    summary = run_care_action_producer_scan(db, deliver=False, limit=100)
                print(f"[Sedi Scheduler] i10_care_action_producer summary={summary}", flush=True)

            action_interval = int(os.getenv("SEDI_I10_CARE_ACTION_PRODUCER_INTERVAL_MIN", "60"))
            scheduler.add_job(
                _i10_care_action_producer_tick,
                "interval",
                minutes=max(15, action_interval),
                id="i10_care_action_producer",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=600,
            )
            print(
                "[Sedi Scheduler] I10 care action producer registered "
                f"enabled={i10_care_action_producer_enabled()} "
                f"flag=SEDI_I10_CARE_ACTION_PRODUCER_ENABLED "
                f"interval_min={max(15, action_interval)}",
                flush=True,
            )
        except Exception as e:
            print(f"[Sedi Scheduler] I10 care action producer wiring failed: {e}")

        try:
            # R-185 M1: voice BYTES older than the retention window (default 90 days) are deleted; the transcript stays in memory.
            from backend.app.database import get_db as _media_get_db
            from backend.app.services.i7.media_tier import audio_retention_days, purge_expired_audio

            def _media_audio_purge_tick():
                with next(_media_get_db()) as db:
                    summary = purge_expired_audio(db)
                print(f"[Sedi Scheduler] media_audio_purge summary={summary}", flush=True)

            scheduler.add_job(
                _media_audio_purge_tick,
                "interval",
                hours=6,
                id="media_audio_purge",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=1800,
            )
            print(f"[Sedi Scheduler] media audio purge registered retention_days={audio_retention_days()}", flush=True)
        except Exception as e:
            print(f"[Sedi Scheduler] media audio purge wiring failed: {e}")

        scheduler.start()
        print("[Sedi Scheduler] Background scheduler started successfully ✅")
    except SchedulerAlreadyRunningError:
        # Idempotent: already running (e.g. under pytest or double-import), skip
        return