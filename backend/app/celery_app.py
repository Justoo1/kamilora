import os

from celery import Celery
from celery.schedules import crontab

from core.config import config
from core.db import init_database
from core.observability import init_error_reporting

# Failed tasks go to GlitchTip (no-op without SENTRY_DSN). In the API process
# create_app() already started it as "backend", so this call does nothing there.
init_error_reporting("worker")

# Register all api/v1/**/models.py before task modules load, so string-based
# relationships like relationship("User") can resolve in the worker process.
init_database()

celery = Celery(
    "kamilora",
    broker=config.CELERY_BROKER_URL,
    backend=config.CELERY_RESULT_BACKEND,
    include=[
        "app.tasks.email",
        "app.tasks.cleanup",
        "app.tasks.exams",
        "app.tasks.fees",
        "app.tasks.online_payments",
        "app.tasks.payroll",
        "app.tasks.portal",
        "app.tasks.school",
        "app.tasks.tenants",
        "app.tasks.website",
        "api.v1.accounting.tasks",
        "api.v1.sop_tracker.tasks",
        "api.v1.calendar.tasks",
        "api.v1.chatter.tasks",
        "api.v1.synapse.tasks",
        "api.v1.support.tasks",
        "api.v1.facility.tasks",
        "api.v1.maintenance.tasks",
        "api.v1.veterinary.tasks",
        "api.v1.inventory.expiry",
        "api.v1.study_radar.tasks",
        "api.v1.test_management.tasks",
        "api.v1.deviation_tracker.tasks",
        "api.v1.environmental.tasks",
        "api.v1.ai_assistant.tasks",
    ],
)

celery.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_always_eager=os.getenv("CELERY_TASK_ALWAYS_EAGER", "false").lower() == "true",
)

# `Celery(..., set_as_current=True)` (the default) only pushes this app onto the
# *importing thread's* thread-local stack. The FastAPI process serves requests
# via a worker threadpool, so `@shared_task`-decorated functions called from a
# request handler resolve `current_app` on a *different* thread, which falls
# back to the process-wide `default_app` — and something (celery/kombu's own
# lazy bootstrap) may have already claimed that slot before this module ever
# runs. `set_default()` unconditionally claims it, so `.delay()` calls from any
# thread bind to this correctly-configured app, not an unconfigured bootstrap one.
celery.set_default()

# Environmental ingestion gets its own queue, consumed by its own worker
# container (`celery-worker-env`, see infra/docker-compose.*.yml).
#
# The default queue runs at --concurrency=2 and already carries
# calendar.fire_due_alarms and synapse.send_reply_reminders on the same */5
# tick. A vendor outage with exponential retries across ~30 loggers would
# occupy both slots for minutes at a time and make those run late — which is
# the Odoo single-worker failure mode reproduced in Celery, and precisely what
# the legacy microservice split was buying. A queue buys it for three lines
# instead of a second deployable in four regions.
#
# No task_queues is declared, so a worker started without -Q still consumes
# only `celery`. That means environmental tasks pile up VISIBLY in RabbitMQ
# until their worker is running, rather than being silently absorbed — a
# deliberate choice for a module whose entire history is unattended machinery
# failing quietly.
celery.conf.task_routes = {
    "environmental.*": {"queue": "environmental"},
    # AI Assistant turns get the same treatment for the same reason: an LLM
    # turn can legitimately run for minutes, and two of them on the default
    # queue would starve the */5 beat tasks exactly like a vendor outage
    # would. Consumed by `celery-worker-ai` (-Q ai); with no task_queues
    # declared, turns pile up VISIBLY in RabbitMQ until that worker runs.
    "ai_assistant.*": {"queue": "ai"},
    # Synapse AI catch-up is an LLM call too (ADR 0001 D12).
    "synapse.catchup": {"queue": "ai"},
    # School timetable generation: a CP-SAT solve of up to five minutes that
    # needs ~250 MB on top of the app. Consumed by `celery-worker-timetable`
    # (-Q timetable, concurrency 1); the default worker's 0.5 CPU and its
    # children's memory have no room for it.
    "school.generate_timetable": {"queue": "timetable"},
}

celery.conf.beat_schedule = {
    # The delta sheets on the WIP report only mean something if there is a prior
    # run to compare against; asking somebody to remember is how the comparison
    # ends up spanning three weeks. Filed as of *yesterday* -- see the task.
    "study-radar-nightly-wip-snapshot": {
        "task": "study_radar.nightly_wip_snapshot",
        "schedule": crontab(hour=2, minute=30),
    },
    # Runs after the snapshot above so both describe the same "yesterday".
    "study-radar-nightly-wip-posting": {
        "task": "study_radar.nightly_wip_posting",
        "schedule": crontab(hour=2, minute=40),
    },
    # Hourly, not every minute. The legacy cron ran 1440 times a day and
    # scanned every milestone in the database each time, to send notices whose
    # timing is measured in days.
    "study-radar-notification-sweep": {
        "task": "study_radar.sweep_notifications",
        "schedule": crontab(minute=5),
    },
    "cleanup-expired-tokens-daily": {
        "task": "app.tasks.cleanup_expired_tokens",
        "schedule": crontab(hour=2, minute=0),
    },
    # Reconciliation's own review list (spec 6.4) -- staggered off the 02:00
    # cluster above; never auto-corrects, only logs.
    "accounting-reconciliation-consistency-check": {
        "task": "accounting.reconciliation_consistency_check",
        "schedule": crontab(hour=2, minute=35),
    },
    "sop-daily-reconciliation": {
        "task": "sop_tracker.sop_daily_reconciliation",
        "schedule": crontab(hour=2, minute=0),  # daily at 02:00 UTC
    },
    "sop_reading_propagation": {
        "task": "sop_tracker.sop_reading_propagation",
        "schedule": crontab(minute="*/15"),
    },
    # A scheduled website post goes public within five minutes of its time.
    "website-publish-due-posts": {
        "task": "app.tasks.website.publish_due_posts",
        "schedule": crontab(minute="*/5"),
    },
    # Spam after 30 days, and messages past a site's own retention.
    "website-purge-old-submissions": {
        "task": "app.tasks.website.purge_old_submissions",
        "schedule": crontab(hour=3, minute=45),
    },
    "calendar-fire-due-alarms": {
        "task": "calendar.fire_due_alarms",
        "schedule": crontab(minute="*/5"),
    },
    # Activities due today or overdue: the service reminds each assignee once a
    # day at most (``reminded_on``), so the hour only sets how soon after
    # midnight UTC it lands.
    "chatter-send-activity-reminders": {
        "task": "chatter.send_activity_reminders",
        "schedule": crontab(minute=20),
    },
    "synapse-purge-expired-messages": {
        "task": "synapse.purge_expired_messages",
        "schedule": crontab(hour=3, minute=30),
    },
    "synapse-send-reply-reminders": {
        "task": "synapse.send_reply_reminders",
        "schedule": crontab(minute="*/5"),
    },
    # Files uploaded to a message that was never sent (ADR 0001 D2).
    "synapse-purge-staged-attachments": {
        "task": "synapse.purge_staged_attachments",
        "schedule": crontab(minute=45),
    },
    "inventory-expiry-digest": {
        # 07:00 rather than the 02:00 everything else uses: this one is read by
        # a person on a shift, and an email that lands overnight is under
        # yesterday's by the time anyone opens it. 07:00 on the region's clock:
        # the tick runs hourly and sends only when local time says 07 (see
        # expiry_digest_tick — a crontab hour here would be read in UTC).
        "task": "inventory.expiry_digest_tick",
        "schedule": crontab(minute=0),
    },
    "facility-send-reservation-reminders": {
        "task": "facility.send_reservation_reminders",
        "schedule": crontab(minute=0),  # hourly, on the hour
    },
    "facility-check-inactive-assignees": {
        "task": "facility.check_inactive_assignees",
        "schedule": crontab(hour=2, minute=45),  # daily at 02:45 UTC
    },
    "facility-refresh-room-statuses": {
        # Room.status tracks "full today" now that rooms are shared by
        # capacity; a booking ending or starting overnight changes it.
        "task": "facility.refresh_room_statuses",
        "schedule": crontab(hour=0, minute=5),  # daily at 00:05 UTC
    },
    "fees-daily-reminders": {
        # Overdue fee reminders to guardians, on each school's schedule (Fees
        # settings). Hourly: a school's go at 08:00 on its own clock
        # (run_daily_reminders), like the inventory expiry digest.
        "task": "app.tasks.fees.daily_reminders",
        "schedule": crontab(minute=10),
    },
    "tenants-lifecycle": {
        # Schools' trials, read-only and switched-off states (Phase 15).
        # Hourly: each school is judged by its own date (its time zone).
        "task": "app.tasks.tenants.lifecycle",
        "schedule": crontab(minute=25),
    },
    "online-payments-sweep": {
        # Payments left pending at the gateway, interrupted bookings and
        # pending refunds (online_payments/services/confirm.py::sweep).
        "task": "app.tasks.online_payments.sweep",
        "schedule": crontab(minute="*/10"),
    },
    "test-management-due-digest": {
        # 07:00 like the inventory expiry digest and for the same reason: it is
        # read by a person on a shift, and an email that lands overnight is
        # under yesterday's by the time anyone opens it.
        "task": "test_management.send_due_digest",
        "schedule": crontab(hour=7, minute=0),
    },
    "deviation-tracker-link-pending-studies": {
        # Deviations raised against a study not yet in Study Radar link to it
        # once it is; 02:50 UTC, before the escalation sweep.
        "task": "deviation_tracker.link_pending_studies",
        "schedule": crontab(hour=2, minute=50),
    },
    "deviation-tracker-escalation-sweep": {
        # 03:00 UTC: staggered off the 02:00/02:30/02:45 cluster above.
        "task": "deviation_tracker.escalation_sweep",
        "schedule": crontab(hour=3, minute=0),
    },
    # ── Environmental monitoring (own queue, own worker) ───────────────────
    "environmental-poll-all-devices": {
        # Matches the loggers' own 5-minute sampling interval. Each tick asks
        # only for data since each device's watermark, so a tick is ~3 requests
        # and a handful of rows — not the legacy's full re-fetch since 2022.
        "task": "environmental.poll_all_devices",
        "schedule": crontab(minute="*/5"),
    },
    "environmental-alarm-sweep": {
        # Safety net for the re-notify throttle. The poll does this inline
        # while readings arrive; this covers an excursion whose logger goes
        # silent mid-event, which is the worst moment for an alarm to go quiet.
        "task": "environmental.alarm_sweep",
        "schedule": crontab(minute="*/10"),
    },
    # ── AI Assistant (own queue, own worker) ────────────────────────────────
    "ai-assistant-expire-pending-actions": {
        # A pending approval card is only honest while the world it was
        # validated against still holds; 30-minute actions swept every 10.
        "task": "ai_assistant.expire_pending_actions",
        "schedule": crontab(minute="*/10"),
    },
    "ai-assistant-index-documents": {
        # Effective SOPs and Document Library files → search_documents'
        # passage index; a run re-reads only what changed.
        "task": "ai_assistant.index_documents",
        "schedule": crontab(minute="*/30"),
    },
    "ai-assistant-send-daily-digests": {
        # Hourly; each opted-in user gets one at 07:00 in their company's
        # time zone (``digest_last_sent_on`` keeps it to one a day).
        "task": "ai_assistant.send_daily_digests",
        "schedule": crontab(minute=5),
    },
    "environmental-flush-digests": {
        # Everything the notification policy routes to the digest leaves here
        # as ONE email per company per window. This is what turns a fleet-wide
        # outage from "one email per logger per transition" (~82 in a morning
        # on 2026-10-09, which burned the platform's whole Resend quota) into
        # one summary that is also a better diagnosis.
        "task": "environmental.flush_digests",
        "schedule": crontab(minute=f"*/{config.ENVIRONMENTAL_DIGEST_INTERVAL_MINUTES}")
        if config.ENVIRONMENTAL_DIGEST_INTERVAL_MINUTES < 60
        else crontab(minute=0),
    },
    "environmental-device-offline-sweep": {
        # The legacy had no staleness detection at all: a logger unplugged for
        # a week and a perfectly stable room drew the same flat line.
        "task": "environmental.device_offline_sweep",
        "schedule": crontab(minute="*/15"),
    },
    # ── Maintenance & Equipment Register ────────────────────────────────────
    "maintenance-generate-preventive-requests": {
        "task": "maintenance.generate_preventive_requests",
        "schedule": crontab(hour=2, minute=50),
    },
    "maintenance-send-due-date-notifications": {
        "task": "maintenance.send_due_date_notifications",
        "schedule": crontab(hour=3, minute=10),
    },
    # Weekly, not daily -- an equipment still overdue tomorrow does not need a
    # second notice tomorrow; it needs one that doesn't let a quarter pass
    # unnoticed, which Odoo's own cron never sent at all.
    "maintenance-send-overdue-reminders": {
        "task": "maintenance.send_overdue_reminders",
        "schedule": crontab(day_of_week=1, hour=3, minute=20),
    },
    # ── Veterinary Care ─────────────────────────────────────────────────────
    # Rounds are generated early (UTC) so they exist before any facility's
    # morning; the list endpoint also generates today's lazily.
    "veterinary-generate-health-rounds": {
        "task": "veterinary.generate_health_rounds",
        "schedule": crontab(hour=4, minute=0),
    },
    # Keeps a rolling 48 h of dose slots ahead of every active plan.
    "veterinary-generate-doses": {
        "task": "veterinary.generate_doses",
        "schedule": crontab(minute=5),
    },
    "veterinary-missed-dose-sweep": {
        "task": "veterinary.missed_dose_sweep",
        "schedule": crontab(minute=20),
    },
    "veterinary-overdue-case-sweep": {
        "task": "veterinary.overdue_case_sweep",
        "schedule": crontab(hour=13, minute=0),
    },
    "veterinary-missed-round-sweep": {
        "task": "veterinary.missed_round_sweep",
        "schedule": crontab(minute=35),
    },
}
