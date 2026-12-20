"""Onset HOBOlink (LiCOR Cloud) client.

Ported from ``hobolink_ms/utils.py::get_hobolink_data`` and ``main.py``, with
the vendor's current shape rather than the Odoo addon's. The two differ in
every respect that matters:

==================  ===========================  ==========================
                    Odoo addon (dead code)       live service / here
==================  ===========================  ==========================
host                webservice.hobolink.com      api.licor.cloud
path                /ws/data/file/json/user/9226 /v1/data
rows keyed under    ``observation_list``         ``data``
value / unit field  ``siValue`` / ``siUnit``     ``value`` / ``unit``
auth                OAuth, minted per device     long-lived bearer token
==================  ===========================  ==========================

Verified against a live response on 2026-10-08 (captured by
``scripts/capture_vendor_payload.py``, held by ``test_captured_payload.py``):
the envelope keys rows under ``data``; each row carries ``logger_sn``,
``sensor_sn``, ``timestamp`` (``"2026-10-08 15:15:00Z"``), ``data_type``,
``data_type_id``, ``value``, ``unit`` and ``sensor_measurement_type``; samples
arrive every 5 minutes, which is what the ``*/5`` poll is matched to. The
vendor rate-limits at 60 requests/minute.

Everything here is synchronous ``httpx`` and is only ever called from a Celery
task — the same rule the ``support`` module's Slack client follows. A request
handler must never block on a third party. (The legacy service broke this:
``GET /api/sensor-data`` called the vendor inline and wrote to the database
when it found no rows, so a read request could hang on Onset and mutate state.)
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from core.cache import get_redis
from core.loggers import logger

from ..domain.enums import (
    HOBOLINK_MEASUREMENT_MAP,
    UNIT_ALIASES,
    Metric,
    PollStatus,
)
from .vendor_credentials import VendorCredentials

#: Every vendor call gets an explicit timeout. The legacy had none, so a hung
#: Onset connection pinned a worker indefinitely.
TIMEOUT_SECONDS = 10.0

#: The vendor's wire format for timestamps, in both directions.
WIRE_FORMAT = "%Y-%m-%d %H:%M:%S"


class VendorError(Exception):
    """A vendor call failed. Carries the :class:`PollStatus` the caller should
    record, which also decides whether retrying is worth anything."""

    def __init__(self, status: PollStatus, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message

    @property
    def is_retryable(self) -> bool:
        return self.status in (PollStatus.transport_error, PollStatus.vendor_error)


@dataclass(frozen=True)
class VendorReading:
    """One parsed, unit-checked sample, ready to upsert."""

    logger_sn: str
    sensor_sn: str
    metric: Metric
    reading_at: datetime
    value: float


def _token(creds: VendorCredentials) -> str:
    """Bearer token for ``creds``, from Redis when we minted one.

    The static token path is the normal one and caches nothing. The OAuth
    fallback caches, because the legacy Odoo code minted a fresh token *per
    device per tick* against a vendor that issues ~6-minute tokens — 17,280
    token requests a day, each a serialised TLS handshake inside the cron's
    critical path.
    """
    if creds.static_token:
        return creds.static_token

    # Keyed by the client id, not the vendor alone: each company has its own
    # credentials, and two companies on one server must never share a token.
    client_key = hashlib.sha256((creds.client_id or "").encode()).hexdigest()[:16]
    cache_key = f"env:oauth:{creds.vendor.value}:{client_key}"
    try:
        cached = get_redis().get(cache_key)
        if cached:
            return cached
    except Exception:  # noqa: BLE001 — Redis is a cache, never a dependency
        logger.warning("environmental: token cache unavailable, minting fresh")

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
            status, f"token request returned HTTP {exc.response.status_code}"
        ) from exc
    except httpx.HTTPError as exc:
        raise VendorError(
            PollStatus.transport_error, f"token request failed: {exc}"
        ) from exc

    body = resp.json()
    token = body.get("access_token")
    if not token:
        # The legacy did `json.loads(resp.content)['access_token']` with no
        # status check, so a 401 body raised KeyError — which the caller caught
        # as `except ValueError: pass`. A rotated secret produced a module that
        # ran forever, wrote nothing, and logged nothing.
        raise VendorError(
            PollStatus.auth_failed, "token response carried no access_token"
        )

    try:
        # Expire a minute early so a token is never used inside its last minute.
        ttl = max(int(body.get("expires_in", 360)) - 60, 30)
        get_redis().setex(cache_key, ttl, token)
    except Exception:  # noqa: BLE001
        pass

    return token


def fetch_readings(
    creds: VendorCredentials,
    *,
    serial_numbers: list[str],
    start: datetime,
    end: datetime | None = None,
    dropped: set[str] | None = None,
) -> list[VendorReading]:
    """Fetch samples for up to a batch of loggers in one call.

    ``loggers=`` takes a comma-separated list — this is the single biggest
    saving over the Odoo original, which made one request (and one token mint)
    per logger per tick. ~30 loggers become 3 requests.

    Raises :class:`VendorError`; returns ``[]`` when the vendor has nothing,
    which is a success, not a failure.

    Pass ``dropped`` to learn what the parser refused. A collecting set rather
    than a changed return type: every caller already destructures a list, and
    only one of them (``poll_batch``) has anywhere to put the answer.
    """
    if not serial_numbers:
        return []

    params: dict[str, Any] = {
        "loggers": ",".join(serial_numbers),
        "start_date_time": start.astimezone(UTC).strftime(WIRE_FORMAT),
    }
    if end is not None:
        params["end_date_time"] = end.astimezone(UTC).strftime(WIRE_FORMAT)

    try:
        resp = httpx.get(
            f"{creds.base_url}/v1/data",
            params=params,
            headers={
                "Authorization": f"Bearer {_token(creds)}",
                "Accept": "application/json;charset=utf-8",
            },
            timeout=TIMEOUT_SECONDS,
        )
        # The legacy never called this, so an error body went straight into
        # json.loads and whatever it raised got printed and swallowed.
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in (401, 403):
            # Permanent on purpose: burning five retries on a rotated token
            # just delays the moment somebody notices.
            raise VendorError(
                PollStatus.auth_failed, f"vendor returned HTTP {code}"
            ) from exc
        raise VendorError(
            PollStatus.vendor_error, f"vendor returned HTTP {code}"
        ) from exc
    except httpx.HTTPError as exc:
        raise VendorError(PollStatus.transport_error, f"request failed: {exc}") from exc

    try:
        payload = resp.json()
    except ValueError as exc:
        raise VendorError(
            PollStatus.vendor_error, "vendor response was not JSON"
        ) from exc

    rows = payload.get("data") or []
    if not isinstance(rows, list):
        raise VendorError(
            PollStatus.vendor_error,
            f"expected a list under 'data', got {type(rows).__name__}",
        )

    return parse_rows(rows, dropped=dropped)


def parse_rows(
    rows: list[dict], *, dropped: set[str] | None = None
) -> list[VendorReading]:
    """Map raw vendor rows onto :class:`VendorReading`.

    Split out from the HTTP call so the mapping is testable against a captured
    payload without a network stub, and so the backfill and the one-time
    legacy-database import share exactly one definition of "what the vendor
    means".

    A row is skipped — loudly — rather than guessed at when its measurement
    type is unknown or its unit is not one we recognise for that metric. A
    Fahrenheit reading stored as Celsius is worse than a missing reading,
    because nothing downstream can tell.

    "Loudly" has to mean more than a log line. A vendor that renames
    ``Air Velocity`` does not break anything: the poll still succeeds, the
    chart still draws, and one metric quietly stops existing. So the two
    *vocabulary* skips — an unmapped measurement type, an unrecognised unit —
    are ERROR rather than WARNING, and are reported through ``dropped`` to the
    caller, which puts them on the device where somebody reads them.
    """
    parsed: list[VendorReading] = []
    unknown_types: set[str] = set()
    unknown_units: set[str] = set()

    for row in rows:
        raw_type = (row.get("sensor_measurement_type") or "").strip()
        metric = HOBOLINK_MEASUREMENT_MAP.get(raw_type)
        if metric is None:
            unknown_types.add(raw_type or "<empty>")
            continue

        reading_at = _parse_timestamp(row.get("timestamp"))
        if reading_at is None:
            logger.warning(
                "environmental: unparseable timestamp %r on %s, skipping",
                row.get("timestamp"),
                row.get("logger_sn"),
            )
            continue

        # The wire field is `value`; the legacy stored it in a column named
        # `si_value`, which is why the Odoo-era code reads as if the API still
        # returned `siValue`. It does not.
        raw_value = row.get("value")
        if raw_value is None:
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            logger.warning(
                "environmental: non-numeric value %r on %s/%s, skipping",
                raw_value,
                row.get("logger_sn"),
                raw_type,
            )
            continue

        unit = (row.get("unit") or "").strip()
        if unit and unit not in UNIT_ALIASES.get(metric, frozenset()):
            unknown_units.add(f"{metric.value}:{unit}")
            logger.error(
                "environmental: unexpected unit %r for %s on %s — skipping rather "
                "than storing a value in the wrong scale",
                unit,
                metric.value,
                row.get("logger_sn"),
            )
            continue

        logger_sn = str(row.get("logger_sn") or "").strip()
        if not logger_sn:
            continue

        parsed.append(
            VendorReading(
                logger_sn=logger_sn,
                # Empty string, not NULL — it is part of the natural key, and a
                # nullable column in a unique index does not dedup.
                sensor_sn=str(row.get("sensor_sn") or "").strip(),
                metric=metric,
                reading_at=reading_at,
                value=value,
            )
        )

    if unknown_types:
        # The legacy branched on three types and discarded the rest without a
        # word, so Air Velocity was collected and thrown away on every request.
        logger.error(
            "environmental: unmapped sensor_measurement_type(s) %s — add them to "
            "HOBOLINK_MEASUREMENT_MAP, or this metric is being discarded on "
            "every poll",
            sorted(unknown_types),
        )
    if dropped is not None:
        for raw_type in unknown_types:
            dropped.add(f"unmapped sensor type {raw_type!r}")
        for pair in unknown_units:
            metric_name, _, unit_name = pair.partition(":")
            dropped.add(f"unexpected {metric_name} unit {unit_name!r}")

    return parsed


def _parse_timestamp(raw: Any) -> datetime | None:
    """Vendor timestamps are UTC; attach that explicitly.

    The legacy did ``val['timestamp'].replace('Z', '')`` and stored the result
    in a naive column — discarding the one marker that said what the instant
    meant — then elsewhere localised a datetime to US/Arizona and formatted the
    *un*-localised object, computing a conversion and throwing it away.
    """
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    if not isinstance(raw, str):
        return None

    text = raw.strip()
    if not text:
        return None
    try:
        # Handles both "2026-10-01T00:05:00Z" and "2026-10-01 00:05:00".
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(text, WIRE_FORMAT)
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
