"""Celery tasks for environmental monitoring.

All of these run on the dedicated ``environmental`` queue (see
``task_routes`` in ``app/celery_app.py``), with their own worker container.
That isolation is the point: the default queue runs at ``--concurrency=2`` and
already carries ``calendar.fire_due_alarms`` and
``synapse.send_reply_reminders`` on the same ``*/5`` tick. A vendor outage
with exponential retries would occupy both slots for minutes at a time and
make calendar alarms run late — which is the Odoo single-worker failure mode
reproduced in Celery, and exactly what the original microservice split was
buying. A queue buys it for fifteen lines of config instead of a second
deployable in four regions.

The poll is bounded, which the legacy's never was: it asks for data since this
device's watermark (minus a deliberate overlap), not since a hardcoded date in
2022.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from celery import shared_task
from sqlalchemy.orm import Session

from core.config import config
from core.db import SessionLocal
from core.loggers import logger

from .domain.enums import (
    BackfillState,
    DeviceVendor,
    PollStatus,
    ReadingSource,
)
from .models import BackfillJob, Device, Reading
from .services import alarms as alarm_service
from .services import devices as device_service
from .services import hobolink, ingest, intemp
from .services.hobolink import VendorError
from .services.vendor_credentials import get_credentials

#: How far back before the watermark each poll re-reads.
#:
#: Loggers upload in bursts and a gateway can deliver a sample minutes after it
#: was taken, so a window that starts exactly at the watermark drops anything
#: that arrived late. Re-reading is free because the natural-key upsert makes
#: ingest idempotent — the two decisions only work together, and neither is
#: safe alone.
WATERMARK_OVERLAP = timedelta(minutes=15)

#: Window for a device that has never reported. Not "everything since 2022":
#: a first poll should be fast and obviously-correct, and history is what the
#: explicit backfill endpoint is for.
COLD_START_WINDOW = timedelta(hours=2)

#: Backfill chunk size. The vendor is happier with bounded ranges and a failure
#: then costs one day, not the whole job.
BACKFILL_CHUNK = timedelta(days=1)

_RETRY_BASE_SECONDS = 30


@shared_task(name="environmental.poll_all_devices")
def poll_all_devices() -> dict:
    """Fan out one ``poll_batch`` per (company, vendor, batch of serials).

    Does no HTTP itself. Batching is the single biggest saving over the Odoo
    original, which made one request *and one OAuth token mint* per logger per
    tick: ``loggers=`` takes a comma-separated list, so ~30 loggers cost 3
    requests rather than 30.
    """
    db: Session = SessionLocal()
    try:
        devices = device_service.pollable_devices(db)
        if not devices:
            return {"dispatched": 0}

        grouped: dict[tuple[UUID, DeviceVendor], list[str]] = {}
        for device in devices:
            grouped.setdefault((device.company_id, device.vendor), []).append(
                device.serial_number
            )

        batch_size = max(1, config.HOBOLINK_BATCH_SIZE)
        dispatched = 0
        for (company_id, vendor), serials in grouped.items():
            # InTemp is addressed per logger per configuration date; it has no
            # multi-logger call to batch into.
            step = batch_size if vendor is DeviceVendor.hobolink else 1
            for start in range(0, len(serials), step):
                poll_batch.delay(
                    str(company_id),
                    vendor.value,
                    serials[start : start + step],
                )
                dispatched += 1

        return {"dispatched": dispatched, "devices": len(devices)}
    finally:
        db.close()


@shared_task(name="environmental.poll_batch", bind=True, max_retries=5)
def poll_batch(self, company_id: str, vendor: str, serial_numbers: list[str]) -> dict:
    """Poll one batch of loggers and store what comes back."""
    db: Session = SessionLocal()
    try:
        company_uuid = UUID(company_id)
        vendor_enum = DeviceVendor(vendor)

        devices = (
            db.query(Device)
            .filter(
                Device.company_id == company_uuid,
                Device.serial_number.in_(serial_numbers),
            )
            .all()
        )
        if not devices:
            return {"skipped": "no matching devices"}

        creds = get_credentials(db, company_id=company_uuid, vendor=vendor_enum)
        if creds is None:
            # Permanent. Retrying a missing credential just delays the moment
            # somebody notices — the same reasoning the Slack integration uses.
            _mark_all(
                db,
                devices,
                PollStatus.not_configured,
                "No vendor credentials configured.",
            )
            db.commit()
            return {"status": PollStatus.not_configured.value}

        start = _window_start(devices)
        now = datetime.now(UTC)
        # What the parser refused. Rows dropped for an unmapped measurement type
        # or an unrecognised unit are the one failure mode that looks like
        # success: the poll returns ok, the chart draws, and one metric quietly
        # stops existing. They go onto the device below, where somebody reads
        # them, rather than only into a log nobody opens.
        dropped: set[str] = set()

        try:
            if vendor_enum is DeviceVendor.hobolink:
                readings = hobolink.fetch_readings(
                    creds,
                    serial_numbers=[d.serial_number for d in devices],
                    start=start,
                    end=now,
                    dropped=dropped,
                )
            else:
                readings = intemp.fetch_readings(
                    db, creds, devices=devices, start=start, end=now
                )
        except VendorError as exc:
            _mark_all(db, devices, exc.status, exc.message)
            db.commit()
            if exc.is_retryable:
                raise self.retry(
                    exc=exc,
                    countdown=_RETRY_BASE_SECONDS * 2**self.request.retries,
                ) from exc
            logger.error(
                "environmental: permanent poll failure for %s: %s",
                serial_numbers,
                exc.message,
            )
            return {"status": exc.status.value, "error": exc.message}

        result = _store(
            db,
            company_id=company_uuid,
            devices=devices,
            readings=readings,
            source=ReadingSource.live,
            now=now,
            dropped=dropped,
        )
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _window_start(devices: list[Device]) -> datetime:
    """Earliest point the batch needs, with the overlap applied.

    One window covers the whole batch because it is one request. Devices ahead
    of the oldest watermark simply re-read rows they already have, which the
    upsert discards for free.
    """
    now = datetime.now(UTC)
    watermarks = [d.watermark_at for d in devices if d.watermark_at is not None]
    if not watermarks:
        return now - COLD_START_WINDOW
    oldest = min(watermarks)
    # Cap how far back a long-silent device can drag the batch. A logger that
    # has been off for a month should be caught up by an explicit backfill, not
    # by a routine 5-minute poll quietly asking for a month of data — which is
    # precisely how the Odoo poller came to re-fetch three years every tick.
    floor = now - timedelta(days=2)
    return max(oldest - WATERMARK_OVERLAP, floor)


def _store(
    db: Session,
    *,
    company_id: UUID,
    devices: list[Device],
    readings: list,
    source: ReadingSource,
    now: datetime,
    dropped: set[str] | None = None,
) -> dict:
    """Upsert readings, advance watermarks, evaluate alarms. Caller commits."""
    by_serial = {d.serial_number: d.id for d in devices}
    deduped = ingest.dedupe_in_batch(readings)
    result = ingest.upsert_readings(
        db,
        company_id=company_id,
        device_ids_by_serial=by_serial,
        readings=deduped,
        source=source,
    )
    db.flush()

    alarm_totals = {"opened": 0, "resolved": 0, "renotified": 0}
    for device in devices:
        latest = result.latest_by_serial.get(device.serial_number)
        if latest is not None and (
            device.watermark_at is None or latest > device.watermark_at
        ):
            device.watermark_at = latest

        device.last_poll_at = now
        device.last_poll_status = PollStatus.ok if latest else PollStatus.no_data
        # The poll genuinely succeeded, so the status stays ok — but if the
        # vendor sent something this build cannot read, that belongs on the
        # record. The device page renders last_poll_error whatever the status
        # is, which is the point: "collecting, but not all of it" has to be
        # distinguishable from "collecting", and silence cannot be the way a
        # monitoring system reports a gap in its own monitoring.
        device.last_poll_error = (
            "Vendor sent data this build cannot read, and it was NOT stored: "
            + "; ".join(sorted(dropped))
            if dropped
            else None
        )
        device.consecutive_failures = 0

        # Evaluate only the rows this poll actually inserted. Re-evaluating the
        # overlap window would re-open an alarm that was just resolved.
        if result.inserted:
            fresh = _rows_for_device(
                db, company_id=company_id, device_id=device.id, since=latest
            )
            outcome = alarm_service.evaluate(db, device=device, readings=fresh, now=now)
            for key in alarm_totals:
                alarm_totals[key] += outcome[key]

    return {
        "devices": len(devices),
        **result.as_dict(),
        "alarms": alarm_totals,
        "dropped": sorted(dropped) if dropped else [],
    }


def _rows_for_device(
    db: Session, *, company_id: UUID, device_id: UUID, since: datetime | None
) -> list[Reading]:
    """The readings an alarm pass should look at for this device.

    Bounded by the overlap window rather than by "everything new": the alarm
    evaluator walks backwards itself to find a breach run's start, so it only
    needs the recent tail, and handing it an unbounded set would make a
    backfill re-alarm every historical excursion.
    """
    if since is None:
        return []
    window_start = since - WATERMARK_OVERLAP
    return (
        db.query(Reading)
        .filter(
            Reading.company_id == company_id,
            Reading.device_id == device_id,
            Reading.reading_at >= window_start,
        )
        .order_by(Reading.reading_at)
        .all()
    )


def _mark_all(
    db: Session, devices: list[Device], status: PollStatus, message: str | None
) -> None:
    now = datetime.now(UTC)
    for device in devices:
        device.last_poll_at = now
        device.last_poll_status = status
        device.last_poll_error = message
        device.consecutive_failures = (device.consecutive_failures or 0) + 1


@shared_task(name="environmental.backfill_device", bind=True, max_retries=3)
def backfill_device(self, job_id: str, chunk_index: int = 0) -> dict:
    """Fetch one chunk of a historical window, then queue the next.

    Chained rather than looped so one chunk's failure costs that chunk, and so
    a long backfill never holds a worker slot for hours. The legacy "backfill"
    was a hardcoded list of eleven 2022 month-pairs running inside the
    5-minute cron, which marked itself finished with a boolean and could never
    be resumed, inspected, or cancelled.
    """
    db: Session = SessionLocal()
    try:
        job = db.query(BackfillJob).filter(BackfillJob.id == UUID(job_id)).first()
        if job is None:
            return {"skipped": "job not found"}
        if job.state in (BackfillState.cancelled, BackfillState.succeeded):
            return {"skipped": job.state.value}

        device = db.query(Device).filter(Device.id == job.device_id).first()
        if device is None:
            job.state = BackfillState.failed
            job.error = "Device no longer exists."
            job.finished_at = datetime.now(UTC)
            db.commit()
            return {"status": "failed"}

        if chunk_index == 0:
            job.state = BackfillState.running
            job.started_at = datetime.now(UTC)
            total = (job.range_end - job.range_start) / BACKFILL_CHUNK
            job.chunks_total = max(1, int(total) + (1 if total % 1 else 0))
            db.commit()

        chunk_start = job.range_start + BACKFILL_CHUNK * chunk_index
        if chunk_start >= job.range_end:
            job.state = BackfillState.succeeded
            job.finished_at = datetime.now(UTC)
            db.commit()
            return {
                "status": "succeeded",
                "inserted": job.rows_inserted,
                "skipped": job.rows_skipped,
            }
        chunk_end = min(chunk_start + BACKFILL_CHUNK, job.range_end)

        creds = get_credentials(db, company_id=job.company_id, vendor=device.vendor)
        if creds is None:
            job.state = BackfillState.failed
            job.error = "No vendor credentials configured."
            job.finished_at = datetime.now(UTC)
            db.commit()
            return {"status": "failed"}

        try:
            if device.vendor is DeviceVendor.hobolink:
                readings = hobolink.fetch_readings(
                    creds,
                    serial_numbers=[device.serial_number],
                    start=chunk_start,
                    end=chunk_end,
                )
            else:
                readings = intemp.fetch_readings(
                    db, creds, devices=[device], start=chunk_start, end=chunk_end
                )
        except VendorError as exc:
            if exc.is_retryable and self.request.retries < self.max_retries:
                db.commit()
                raise self.retry(
                    exc=exc,
                    countdown=_RETRY_BASE_SECONDS * 2**self.request.retries,
                ) from exc
            job.state = BackfillState.failed
            job.error = exc.message
            job.finished_at = datetime.now(UTC)
            db.commit()
            return {"status": "failed", "error": exc.message}

        deduped = ingest.dedupe_in_batch(readings)
        result = ingest.upsert_readings(
            db,
            company_id=job.company_id,
            device_ids_by_serial={device.serial_number: device.id},
            readings=deduped,
            # Tagged `backfill`, not `live`, so a chart can tell "we went back
            # and got this" from "this arrived as it happened".
            source=ReadingSource.backfill,
        )
        job.rows_inserted += result.inserted
        job.rows_skipped += result.skipped
        job.chunks_done = chunk_index + 1
        db.commit()

        backfill_device.delay(job_id, chunk_index + 1)
        return {
            "status": "running",
            "chunk": chunk_index,
            **result.as_dict(),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@shared_task(name="environmental.alarm_sweep")
def alarm_sweep() -> dict:
    """Re-notify on open, unacknowledged alarms whose device has gone quiet.

    The poll handles this inline while readings keep arriving. This covers the
    case where they stop mid-excursion — the worst possible moment for an alarm
    to go silent.
    """
    db: Session = SessionLocal()
    try:
        result = alarm_service.sweep_renotifications(db)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@shared_task(name="environmental.device_offline_sweep")
def device_offline_sweep() -> dict:
    """Open/close ``device_offline`` alarms.

    Entirely new behaviour. The legacy had no staleness detection at all, so a
    logger unplugged for a week and a perfectly stable room looked identical:
    a flat line and no alarms.
    """
    db: Session = SessionLocal()
    try:
        now = datetime.now(UTC)
        opened = resolved = 0
        devices = device_service.pollable_devices(db)
        for device in devices:
            outcome = alarm_service.evaluate_offline(db, device=device, now=now)
            if outcome == "opened":
                opened += 1
            elif outcome == "resolved":
                resolved += 1
        db.commit()
        return {"checked": len(devices), "opened": opened, "resolved": resolved}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@shared_task(name="environmental.flush_digests")
def flush_digests() -> dict:
    """Send each company's pending digest as one email.

    The counterweight to the policy in ``domain/notification_policy.py``:
    everything routed to ``Channel.digest`` accumulates in Redis and leaves
    here as a single message per company per window, however many loggers it
    names. A fleet-wide outage therefore costs one email an hour instead of one
    email per logger per transition — which on 2026-10-09 was ~82 in a morning
    and exhausted the platform's entire Resend quota.

    Sweeps every company that has devices rather than every company on the
    platform: a tenant with no loggers can never have queued anything, and
    reading an empty Redis list for each of them is pure waste.
    """
    db: Session = SessionLocal()
    try:
        from .services import notify

        company_ids = [
            row[0] for row in db.query(Device.company_id).distinct().all() if row[0]
        ]
        sent = 0
        events = 0
        for company_id in company_ids:
            outcome = notify.flush_digest(db, company_id=company_id)
            events += outcome.get("events", 0)
            if outcome.get("sent"):
                sent += 1
        return {"companies": len(company_ids), "digests_sent": sent, "events": events}
    finally:
        db.close()
