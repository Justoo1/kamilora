"""Dashboard summary.

Every tile is a count the operator can act on. Deliberately no "total readings
ever" tile: it only ever goes up, so it tells nobody anything, and it is the
most expensive query on the largest table in the module.

Device counts come from ``domain.health.device_health`` — the same function the
device register and the "needing attention" list use — and its states are
mutually exclusive, so ``reporting + offline + never_reported + failing``
always equals ``devices_active`` (QA ENV-BUG-04/05: the tiles used to overlap
and contradict the list below them).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.enums import AlarmState, DeviceHealth, DeviceStatus
from ..domain.health import device_health
from ..models import AlarmEvent, Device, Reading


def summary(db: Session, *, company_id: UUID) -> dict:
    now = datetime.now(UTC)
    day_ago = now - timedelta(hours=24)

    devices = db.query(Device).filter(Device.company_id == company_id).all()

    active = [d for d in devices if d.status is DeviceStatus.active]
    health_counts = {state: 0 for state in DeviceHealth}
    for device in active:
        health_counts[device_health(device, now)] += 1

    readings_24h = db.execute(
        select(func.count())
        .select_from(Reading)
        .where(Reading.company_id == company_id, Reading.reading_at >= day_ago)
    ).scalar_one()

    open_alarms = db.execute(
        select(func.count())
        .select_from(AlarmEvent)
        .where(
            AlarmEvent.company_id == company_id,
            AlarmEvent.state != AlarmState.resolved,
        )
    ).scalar_one()

    unacknowledged = db.execute(
        select(func.count())
        .select_from(AlarmEvent)
        .where(
            AlarmEvent.company_id == company_id,
            AlarmEvent.state == AlarmState.open,
        )
    ).scalar_one()

    alarms_24h = db.execute(
        select(func.count())
        .select_from(AlarmEvent)
        .where(
            AlarmEvent.company_id == company_id,
            AlarmEvent.opened_at >= day_ago,
        )
    ).scalar_one()

    # The oldest watermark among active devices — i.e. "how far behind is the
    # worst-off logger". One number that answers "is monitoring healthy?",
    # which the legacy dashboard could not answer at all: a dead logger and a
    # stable room both drew a flat line.
    last_reading_at = max(
        (d.watermark_at for d in active if d.watermark_at is not None), default=None
    )
    oldest_watermark = min(
        (d.watermark_at for d in active if d.watermark_at is not None), default=None
    )

    return {
        "devices_total": len(devices),
        "devices_active": len(active),
        "devices_reporting": health_counts[DeviceHealth.reporting],
        "devices_offline": health_counts[DeviceHealth.offline],
        "devices_never_reported": health_counts[DeviceHealth.never_reported],
        "devices_failing": health_counts[DeviceHealth.failing],
        "readings_last_24h": readings_24h,
        "alarms_open": open_alarms,
        "alarms_unacknowledged": unacknowledged,
        "alarms_last_24h": alarms_24h,
        "last_reading_at": last_reading_at,
        "oldest_watermark_at": oldest_watermark,
    }
