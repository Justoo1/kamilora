"""Onset InTemp client.

Reconstructed from the commented-out helpers in
``hobolink_device_data/models/utils.py`` (``get_intemp_token``, ``recent_date``,
``get_temprature``, ``already_fetched``, ``reformat_date_str``) and the sample
payload pasted into ``models/event_data.py``. **Nothing in the live system
exercises this path**: the Odoo code was commented out, and the microservice
that replaced it polls every logger through HOBOlink regardless of the
``is_on_hobolink`` flag.

    ⚠ The request shapes below are faithful to the dead code, but no live
    InTemp response has been observed. Capture one before trusting this in
    production — and note that Onset migrated HOBOlink to LiCOR Cloud, so
    InTemp may well have moved too.

InTemp is addressed differently from HOBOlink and that is the whole reason it
needs its own module rather than a branch. There is no "everything since T"
call. You ask the logger for its current *configuration date* — the deployment
it is on — and then for that configuration's readings, in full. So the
watermark model does not transfer, and the cursor is
:class:`~api.v1.environmental.models.IntempConfiguration`: which (device,
configuration date) pairs we have already pulled.

The legacy tracked the same thing, but used it as a permanent "done" flag. That
meant a configuration still being written to was fetched once, early, and never
again — so every reading after the first pull was lost. Here the row records
*when* it was last fetched and is re-pulled while the configuration is current;
the natural-key upsert makes re-reading free.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session

from core.loggers import logger

from ..domain.enums import Metric, PollStatus
from ..models import Device, IntempConfiguration
from .hobolink import VendorError, VendorReading

TIMEOUT_SECONDS = 10.0

#: InTemp stamps both configuration dates and reading times like
#: "14-May-2023 07:53:18 UTC".
INTEMP_DATE_FORMAT = "%d-%b-%Y %H:%M:%S %Z"


def _token(creds) -> str:
    """OAuth client_credentials. InTemp has no static-token path."""
    try:
        resp = httpx.post(
            f"{creds.base_url}/ws/auth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": creds.client_id,
                "client_secret": creds.client_secret,
            },
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json;charset=utf-8",
            },
            timeout=TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        status = (
            PollStatus.auth_failed
            if exc.response.status_code in (401, 403)
            else PollStatus.vendor_error
        )
        raise VendorError(
            status, f"InTemp token request returned HTTP {exc.response.status_code}"
        ) from exc
    except httpx.HTTPError as exc:
        raise VendorError(
            PollStatus.transport_error, f"InTemp token request failed: {exc}"
        ) from exc

    token = resp.json().get("access_token")
    if not token:
        raise VendorError(
            PollStatus.auth_failed, "InTemp token response carried no access_token"
        )
    return token


def recent_configuration_date(creds, *, serial_number: str, token: str) -> date:
    """The logger's current deployment date.

    The legacy decided whether this call had succeeded by comparing the
    response body against three literal English sentences::

        date == "User is not authorized to view data for this logger"
        or date == "The client authentication was invalid"
        or date == "No logger config found for serial number and config date, ..."

    which means a reworded vendor message read as a valid date. Here the HTTP
    status decides, and a 200 that does not carry ``configurationDate`` is an
    error rather than a date-shaped string that fails later and further away.
    """
    try:
        resp = httpx.get(
            f"{creds.base_url}/ws/data/configurations/{serial_number}/recentDate",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json;charset=utf-8",
            },
            timeout=TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        status = (
            PollStatus.auth_failed if code in (401, 403) else PollStatus.vendor_error
        )
        raise VendorError(
            status, f"InTemp recentDate for {serial_number} returned HTTP {code}"
        ) from exc
    except httpx.HTTPError as exc:
        raise VendorError(
            PollStatus.transport_error, f"InTemp recentDate failed: {exc}"
        ) from exc

    body = resp.json()
    raw = body.get("configurationDate")
    if not raw:
        raise VendorError(
            PollStatus.vendor_error,
            f"InTemp returned no configurationDate for {serial_number}: "
            f"{body.get('error_description') or body}",
        )

    parsed = _parse_intemp_datetime(raw)
    if parsed is None:
        raise VendorError(
            PollStatus.vendor_error,
            f"InTemp configurationDate {raw!r} is not in the expected format",
        )
    return parsed.date()


def fetch_readings(
    db: Session,
    creds,
    *,
    devices: list[Device],
    start: datetime,
    end: datetime | None = None,
) -> list[VendorReading]:
    """Fetch InTemp readings for each device's current configuration.

    Signature matches ``hobolink.fetch_readings`` plus the session it needs for
    the configuration cursor, so ``poll_batch`` branches on vendor and nothing
    else. ``start``/``end`` filter the returned readings — InTemp hands back a
    whole configuration regardless, so narrowing happens here rather than in
    the request.
    """
    if not devices:
        return []

    token = _token(creds)
    collected: list[VendorReading] = []

    for device in devices:
        config_date = recent_configuration_date(
            creds, serial_number=device.serial_number, token=token
        )
        rows = _fetch_configuration(
            creds,
            serial_number=device.serial_number,
            config_date=config_date,
            token=token,
        )
        in_window = [
            r
            for r in rows
            if r.reading_at >= start and (end is None or r.reading_at <= end)
        ]
        collected.extend(in_window)
        _record_configuration(
            db,
            company_id=device.company_id,
            device_id=device.id,
            config_date=config_date,
            row_count=len(rows),
        )

    return collected


def _fetch_configuration(
    creds, *, serial_number: str, config_date: date, token: str
) -> list[VendorReading]:
    # The path carries the date in the vendor's own format, which is how the
    # legacy built it too.
    date_token = config_date.strftime("%d-%b-%Y")
    try:
        resp = httpx.get(
            f"{creds.base_url}/ws/data/temperature/{serial_number}/{date_token}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json;charset=utf-8",
            },
            timeout=TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        status = (
            PollStatus.auth_failed if code in (401, 403) else PollStatus.vendor_error
        )
        raise VendorError(
            status, f"InTemp temperature for {serial_number} returned HTTP {code}"
        ) from exc
    except httpx.HTTPError as exc:
        raise VendorError(
            PollStatus.transport_error, f"InTemp temperature request failed: {exc}"
        ) from exc

    body = resp.json()
    readings = body.get("temperatureReadings") or []
    if not isinstance(readings, list):
        raise VendorError(
            PollStatus.vendor_error,
            "InTemp temperatureReadings was not a list",
        )

    out: list[VendorReading] = []
    for row in readings:
        reading_at = _parse_intemp_datetime(row.get("time"))
        if reading_at is None:
            logger.warning(
                "environmental: unparseable InTemp time %r on %s, skipping",
                row.get("time"),
                serial_number,
            )
            continue
        # siValue is Celsius. The legacy stored it into si_value AND us_value,
        # labelling both '°C' — so the "US" column held Celsius under a
        # Fahrenheit-shaped name. There is one value here, in one unit.
        raw_value = row.get("siValue")
        if raw_value is None:
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue

        out.append(
            VendorReading(
                logger_sn=serial_number,
                sensor_sn="",
                metric=Metric.temperature,
                reading_at=reading_at,
                value=value,
            )
        )
    return out


def _record_configuration(
    db: Session,
    *,
    company_id,
    device_id,
    config_date: date,
    row_count: int,
) -> None:
    """Note that we have seen this (device, configuration date).

    Unlike the legacy's ``data_fetched`` boolean, this is a *last seen* record,
    not a permanent "done" flag. The old behaviour fetched a live configuration
    once and never again, so every reading taken after that first pull was lost
    — which is also why its device dashboards went flat and nobody could say
    when.
    """
    row = (
        db.query(IntempConfiguration)
        .filter(
            IntempConfiguration.company_id == company_id,
            IntempConfiguration.device_id == device_id,
            IntempConfiguration.config_date == config_date,
        )
        .first()
    )
    if row is None:
        row = IntempConfiguration(
            company_id=company_id,
            device_id=device_id,
            config_date=config_date,
        )
        db.add(row)
    row.fetched_at = datetime.now(UTC)
    row.row_count = row_count


def _parse_intemp_datetime(raw: Any) -> datetime | None:
    """Parse "14-May-2023 07:53:18 UTC".

    ``%Z`` only accepts a handful of names and never attaches a tzinfo, so the
    marker is stripped and UTC applied explicitly. The legacy's
    ``reformat_date_str`` localised to ``US/Arizona`` and then formatted the
    *un*-localised object — computing a conversion and discarding it, so every
    InTemp reading was stored seven hours off and labelled as though it were
    not.
    """
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    if not isinstance(raw, str):
        return None

    text = raw.strip()
    if not text:
        return None

    if text.upper().endswith(" UTC"):
        text = text[:-4].strip()
    for fmt in ("%d-%b-%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
