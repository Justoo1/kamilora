"""Device health — the one place "is this logger monitoring its room?" is decided.

The dashboard used to answer this three different ways: the "Loggers offline"
tile counted silent loggers on the server, the "needing attention" list
recomputed staleness in the browser against the browser's clock, and the
"failing" count overlapped both — so one dead logger could be "offline" in one
tile, missing from the list, and "failing" in another (QA ENV-BUG-04/05).
Everything now calls :func:`device_health`, and its states are mutually
exclusive, so the counts add up.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .enums import FAILED_POLL_STATUSES, DeviceHealth, DeviceStatus


def device_health(device, now: datetime) -> DeviceHealth:
    """Classify one device. ``device`` is anything with the Device columns."""
    if device.status is not DeviceStatus.active:
        return DeviceHealth.not_monitored
    if device.watermark_at is None:
        return DeviceHealth.never_reported
    tolerance = timedelta(minutes=device.offline_after_minutes or 0)
    if now - device.watermark_at > tolerance:
        return DeviceHealth.offline
    if device.last_poll_status in FAILED_POLL_STATUSES:
        return DeviceHealth.failing
    return DeviceHealth.reporting
