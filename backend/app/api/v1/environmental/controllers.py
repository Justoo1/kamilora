"""HTTP surface for environmental monitoring.

One rule runs through all of it: **no endpoint talks to the vendor.**
``poll-now`` and ``backfill`` enqueue and return 202. The legacy service broke
this — its ``GET /api/sensor-data`` called Onset inline whenever it found no
rows and wrote the result to the database, so a read request could hang on a
third party and mutate state as a side effect of being read.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from sqlalchemy.orm import Session

from api.v1.auth.dependencies import CurrentUser
from api.v1.facility.models import Room
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf
from core.validators import field_error

from . import report_contexts, tracking
from .dependencies import (
    require_env_alarm_acknowledge,
    require_env_configure,
    require_env_delete,
    require_env_export,
    require_env_manage_thresholds,
    require_env_read,
)
from .domain.enums import (
    CANONICAL_UNITS,
    DEFAULT_CHART_METRICS,
    AlarmSeverity,
    AlarmState,
    BackfillState,
    DeviceStatus,
    DeviceVendor,
    Metric,
    ThresholdScope,
)
from .domain.health import device_health
from .models import AlarmEvent, BackfillJob, Device, Reading, Threshold
from .schemas import (
    AlarmAcknowledgeRequest,
    AlarmListItem,
    AlarmResponse,
    AssignRoomRequest,
    BackfillJobResponse,
    BackfillRequest,
    BulkDeleteRequest,
    BulkDeleteResponse,
    DashboardResponse,
    DeviceAssignmentResponse,
    DeviceCreate,
    DeviceListItem,
    DeviceResponse,
    DeviceUpdate,
    LatestResponse,
    ReadingSeriesResponse,
    ReadingTableRow,
    TaskQueuedResponse,
    ThresholdCreate,
    ThresholdResponse,
    ThresholdUpdate,
)
from .services import alarms as alarm_service
from .services import dashboard as dashboard_service
from .services import devices as device_service
from .services import exports as export_service
from .services import readings as reading_service
from .services import thresholds as threshold_service

router = APIRouter()


# ── Helpers ───────────────────────────────────────────────────────────────


def _room_names(
    db: Session, *, company_id: UUID, room_ids: set[UUID]
) -> dict[UUID, str]:
    """Room id → name, in one query. Devices, alarms and thresholds all want
    this and a per-row lookup would be an N+1 on every list page."""
    clean = {r for r in room_ids if r is not None}
    if not clean:
        return {}
    rows = (
        db.query(Room.id, Room.name)
        .filter(Room.company_id == company_id, Room.id.in_(clean))
        .all()
    )
    return {row[0]: row[1] for row in rows}


def _decorate_devices(
    db: Session, *, company_id: UUID, devices: list[Device]
) -> list[dict]:
    """Attach current room and the derived display name."""
    assignments = device_service.current_assignments(
        db, company_id=company_id, device_ids=[d.id for d in devices]
    )
    names = _room_names(
        db,
        company_id=company_id,
        room_ids={a.room_id for a in assignments.values() if a.room_id},
    )

    now = datetime.now(UTC)
    out: list[dict] = []
    for device in devices:
        assignment = assignments.get(device.id)
        room_id = assignment.room_id if assignment else None
        room_name = names.get(room_id) if room_id else None
        payload = DeviceResponse.model_validate(device).model_dump()
        payload["room_id"] = room_id
        payload["room_name"] = room_name
        # Derived on read, never stored. The legacy computed this onto the
        # record and then wrote to it, which did nothing.
        payload["display_name"] = (
            f"{room_name} ({device.serial_number})"
            if room_name
            else device.serial_number
        )
        # The same derivation the dashboard counts with (ENV-BUG-04/05).
        payload["health"] = device_health(device, now)
        out.append(payload)
    return out


#: API field → the label its form shows, for messages that name the field.
_TIME_FIELD_LABELS = {
    "date_from": "Range start",
    "date_to": "Range end",
    "range_start": "From",
    "range_end": "To",
    "effective_at": "Effective from",
}


def _require_tz_aware(value: datetime, field: str) -> datetime:
    """Every timestamp crossing this boundary carries an offset.

    The legacy stored naive datetimes (``timestamp.replace('Z', '')``) and then
    compared timezone preference with ``tz is not 'UTC'`` — string *identity* —
    in four places, so whether a conversion happened at all depended on CPython
    string interning.
    """
    if value.tzinfo is None:
        label = _TIME_FIELD_LABELS.get(field, field)
        raise field_error(
            field,
            f"{label} must include a time zone offset, e.g. "
            f"2026-10-01T00:00:00Z or 2026-10-01T00:00:00-05:00.",
        )
    return value


# ── Dashboard ─────────────────────────────────────────────────────────────


@router.get(
    "/dashboard",
    response_model=DashboardResponse,
    dependencies=[Depends(require_env_read)],
)
def get_dashboard(db: DbSession, company_id: CurrentCompany):
    return dashboard_service.summary(db, company_id=company_id)


# ── Devices ───────────────────────────────────────────────────────────────


@router.get(
    "/devices",
    response_model=Page[DeviceListItem],
    dependencies=[Depends(require_env_read)],
)
def list_devices(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    search: str | None = Query(
        None, max_length=200, description="Deprecated alias of q."
    ),
    status: DeviceStatus | None = Query(None),
    vendor: DeviceVendor | None = Query(None),
    room_id: UUID | None = Query(None),
    poll_enabled: bool | None = Query(None),
    sort: str | None = Query(
        None, description="Column key, '-' prefix for descending, e.g. -last_reading"
    ),
):
    query = device_service.list_devices_query(
        db,
        company_id=company_id,
        search=q if q is not None else search,
        status=status,
        vendor=vendor,
        room_id=room_id,
        poll_enabled=poll_enabled,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: _decorate_devices(
            db, company_id=company_id, devices=rows
        ),
    )


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=201,
    dependencies=[Depends(require_env_configure)],
)
def create_device(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    data: DeviceCreate,
):
    payload = data.model_dump()
    room_id = payload.pop("room_id", None)
    device = device_service.create_device(
        db,
        company_id=company_id,
        actor_id=user.user_id,
        room_id=room_id,
        **payload,
    )
    return _decorate_devices(db, company_id=company_id, devices=[device])[0]


@router.post(
    "/devices/bulk-delete",
    response_model=BulkDeleteResponse,
    dependencies=[Depends(require_env_delete)],
)
def bulk_delete_devices(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    data: BulkDeleteRequest,
):
    deleted = device_service.bulk_delete_devices(
        db, company_id=company_id, device_ids=data.ids, actor_id=user.user_id
    )
    return {"deleted": deleted}


@router.get(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    dependencies=[Depends(require_env_read)],
)
def get_device(db: DbSession, company_id: CurrentCompany, device_id: UUID):
    device = device_service.get_device(db, device_id, company_id=company_id)
    return _decorate_devices(db, company_id=company_id, devices=[device])[0]


@router.patch(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    dependencies=[Depends(require_env_configure)],
)
def update_device(
    db: DbSession, company_id: CurrentCompany, device_id: UUID, data: DeviceUpdate
):
    device = device_service.update_device(
        db, device_id, company_id=company_id, **data.model_dump(exclude_unset=True)
    )
    return _decorate_devices(db, company_id=company_id, devices=[device])[0]


@router.get(
    "/devices/{device_id}/assignments",
    response_model=list[DeviceAssignmentResponse],
    dependencies=[Depends(require_env_read)],
)
def list_assignments(db: DbSession, company_id: CurrentCompany, device_id: UUID):
    assignments = device_service.list_assignments(db, device_id, company_id=company_id)
    names = _room_names(
        db,
        company_id=company_id,
        room_ids={a.room_id for a in assignments if a.room_id},
    )
    out = []
    for assignment in assignments:
        payload = DeviceAssignmentResponse.model_validate(assignment).model_dump()
        payload["room_name"] = names.get(assignment.room_id)
        payload["moved_by_name"] = tracking.user_name(db, assignment.moved_by_id)
        out.append(payload)
    return out


@router.post(
    "/devices/{device_id}/assign-room",
    response_model=DeviceAssignmentResponse,
    dependencies=[Depends(require_env_configure)],
)
def assign_room(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    device_id: UUID,
    data: AssignRoomRequest,
):
    if data.effective_at is not None:
        _require_tz_aware(data.effective_at, "effective_at")
    assignment = device_service.reassign_room(
        db,
        device_id,
        company_id=company_id,
        room_id=data.room_id,
        effective_at=data.effective_at,
        actor_id=user.user_id,
        note=data.note,
    )
    names = _room_names(
        db,
        company_id=company_id,
        room_ids={assignment.room_id} if assignment.room_id else set(),
    )
    payload = DeviceAssignmentResponse.model_validate(assignment).model_dump()
    payload["room_name"] = names.get(assignment.room_id)
    payload["moved_by_name"] = tracking.user_name(db, assignment.moved_by_id)
    return payload


@router.post(
    "/devices/{device_id}/poll-now",
    response_model=TaskQueuedResponse,
    status_code=202,
    dependencies=[Depends(require_env_configure)],
)
def poll_now(db: DbSession, company_id: CurrentCompany, device_id: UUID):
    """Queue an immediate poll. Returns 202; the vendor call happens on the
    worker, never here."""
    from .tasks import poll_batch

    device = device_service.get_device(db, device_id, company_id=company_id)
    poll_batch.delay(str(company_id), device.vendor.value, [device.serial_number])
    return {"queued": True, "detail": f"Poll queued for {device.serial_number}."}


@router.post(
    "/devices/{device_id}/backfill",
    response_model=BackfillJobResponse,
    status_code=202,
    dependencies=[Depends(require_env_configure)],
)
def start_backfill(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    device_id: UUID,
    data: BackfillRequest,
):
    from core.db import safe_commit

    from .tasks import backfill_device

    device = device_service.get_device(db, device_id, company_id=company_id)
    range_start = _require_tz_aware(data.range_start, "range_start")
    range_end = _require_tz_aware(data.range_end, "range_end")

    if range_end <= range_start:
        raise field_error("range_end", "To must be after From.")
    now = datetime.now(UTC)
    if range_end > now + timedelta(minutes=5):
        raise field_error("range_end", "To can't be in the future.")

    running = (
        db.query(BackfillJob)
        .filter(
            BackfillJob.company_id == company_id,
            BackfillJob.device_id == device.id,
            BackfillJob.state.in_([BackfillState.queued, BackfillState.running]),
        )
        .first()
    )
    if running is not None:
        raise HTTPException(
            status_code=409,
            detail="A backfill is already running for this device.",
        )

    job = BackfillJob(
        company_id=company_id,
        device_id=device.id,
        requested_by_id=user.user_id,
        range_start=range_start,
        range_end=range_end,
        state=BackfillState.queued,
    )
    db.add(job)
    safe_commit(db)
    db.refresh(job)

    backfill_device.delay(str(job.id), 0)
    return job


@router.get(
    "/devices/{device_id}/backfill-jobs",
    response_model=list[BackfillJobResponse],
    dependencies=[Depends(require_env_read)],
)
def list_backfill_jobs(db: DbSession, company_id: CurrentCompany, device_id: UUID):
    device_service.get_device(db, device_id, company_id=company_id)
    return (
        db.query(BackfillJob)
        .filter(
            BackfillJob.company_id == company_id, BackfillJob.device_id == device_id
        )
        .order_by(BackfillJob.created_at.desc())
        .limit(25)
        .all()
    )


# ── Readings ──────────────────────────────────────────────────────────────


@router.get(
    "/readings/series",
    response_model=ReadingSeriesResponse,
    dependencies=[Depends(require_env_read)],
)
def get_series(
    db: DbSession,
    company_id: CurrentCompany,
    device_id: UUID = Query(...),
    date_from: datetime = Query(...),
    date_to: datetime = Query(...),
    metric: list[Metric] | None = Query(None),
    max_points: int = Query(500, ge=1, le=2000),
):
    """Downsampled series for a chart.

    ``max_points`` is a ceiling, not a target: the server picks a round bucket
    (5m / 15m / 1h / 6h / 1d …) that keeps the window under it. A month of
    5-minute data comes back as ~500 points instead of 8,640, which is
    indistinguishable on an 1,100 px canvas and ~17x less JSON.
    """
    device = device_service.get_device(db, device_id, company_id=company_id)
    date_from = _require_tz_aware(date_from, "date_from")
    date_to = _require_tz_aware(date_to, "date_to")

    result = reading_service.series(
        db,
        company_id=company_id,
        device_id=device_id,
        date_from=date_from,
        date_to=date_to,
        metrics=metric,
        max_points=max_points,
    )

    # Room as of the window's start, not the device's room today — a chart of
    # last March must name the room the logger was in last March.
    room_id = device_service.room_at(
        db, company_id=company_id, device_id=device_id, moment=date_from
    )
    names = _room_names(
        db, company_id=company_id, room_ids={room_id} if room_id else set()
    )

    return {
        "device_id": device.id,
        "serial_number": device.serial_number,
        "room_name": names.get(room_id),
        **result,
    }


@router.get(
    "/readings/latest",
    response_model=list[LatestResponse],
    dependencies=[Depends(require_env_read)],
)
def get_latest(
    db: DbSession,
    company_id: CurrentCompany,
    device_id: UUID | None = Query(None),
    room_id: UUID | None = Query(None),
):
    """Most recent value per metric, for one device or every device in a room."""
    if device_id is not None:
        devices = [device_service.get_device(db, device_id, company_id=company_id)]
    else:
        query = device_service.list_devices_query(
            db, company_id=company_id, room_id=room_id, status=DeviceStatus.active
        )
        devices = query.all()

    if not devices:
        return []

    latest = reading_service.latest(
        db, company_id=company_id, device_ids=[d.id for d in devices]
    )
    assignments = device_service.current_assignments(
        db, company_id=company_id, device_ids=[d.id for d in devices]
    )
    names = _room_names(
        db,
        company_id=company_id,
        room_ids={a.room_id for a in assignments.values() if a.room_id},
    )

    out = []
    for device in devices:
        assignment = assignments.get(device.id)
        out.append(
            {
                "device_id": device.id,
                "serial_number": device.serial_number,
                "room_name": names.get(assignment.room_id) if assignment else None,
                "readings": latest.get(device.id, []),
            }
        )
    return out


@router.get(
    "/readings/table",
    response_model=Page[ReadingTableRow],
    dependencies=[Depends(require_env_read)],
)
def get_reading_table(
    db: DbSession,
    company_id: CurrentCompany,
    device_id: UUID = Query(...),
    date_from: datetime = Query(...),
    date_to: datetime = Query(...),
    metric: list[Metric] | None = Query(None),
    sort: str | None = Query(
        None, description="reading_at (oldest first) or -reading_at (default)"
    ),
):
    """Raw readings, pivoted one row per timestamp, paginated in Postgres.

    Paginated over **distinct timestamps**, not over readings. A displayed row
    is one instant carrying every metric, so the page's unit has to be the
    instant: LIMITing the readings instead both mis-counted the total and split
    a timestamp across the page boundary, rendering it twice with half its
    columns missing each time and nothing saying so. See
    ``readings.table_timestamps_query``.
    """
    device_service.get_device(db, device_id, company_id=company_id)
    date_from = _require_tz_aware(date_from, "date_from")
    date_to = _require_tz_aware(date_to, "date_to")

    ascending = (sort or "").strip() in ("reading_at", "+reading_at")
    query = reading_service.table_timestamps_query(
        db,
        company_id=company_id,
        device_id=device_id,
        date_from=date_from,
        date_to=date_to,
        metrics=metric,
        ascending=ascending,
    )

    def _pivot_page(rows) -> list[dict]:
        # fastapi-pagination hands back whatever the query selected — Row
        # objects for a single-column select — so unwrap before using them as
        # values. Tested on the datetime rather than on Row, because Row's
        # exact type varies across SQLAlchemy versions while the thing we need
        # out of it does not.
        timestamps = [row if isinstance(row, datetime) else row[0] for row in rows]
        readings = reading_service.rows_at_timestamps(
            db,
            company_id=company_id,
            device_id=device_id,
            timestamps=timestamps,
            metrics=metric,
        )
        pivoted = reading_service.pivot_rows(readings)
        return list(reversed(pivoted)) if ascending else pivoted

    return paginate_query(db, query, transformer=_pivot_page)


# ── Export ────────────────────────────────────────────────────────────────
#
# Both routes refuse an over-large range (422, with the real row count and a
# suggested narrower window) rather than truncating it. The legacy fetched
# `page=1&size=3000` and rendered whatever came back, so any range over about
# two days produced a document quietly missing its tail — and a reader cannot
# tell a truncated GLP record from a complete one.


@router.get("/readings/export", dependencies=[Depends(require_env_export)])
def export_readings(
    db: DbSession,
    company_id: CurrentCompany,
    device_id: UUID = Query(...),
    date_from: datetime = Query(...),
    date_to: datetime = Query(...),
    metric: list[Metric] | None = Query(None),
    tz: str = Query("UTC", description="IANA zone, e.g. America/Chicago"),
):
    """CSV of the numerical data."""
    device = device_service.get_device(db, device_id, company_id=company_id)
    date_from = _require_tz_aware(date_from, "date_from")
    date_to = _require_tz_aware(date_to, "date_to")
    metrics = metric or list(DEFAULT_CHART_METRICS)

    reading_service.assert_exportable(
        db,
        company_id=company_id,
        device_id=device_id,
        date_from=date_from,
        date_to=date_to,
        metrics=metrics,
    )

    rows = (
        reading_service.table_query(
            db,
            company_id=company_id,
            device_id=device_id,
            date_from=date_from,
            date_to=date_to,
            metrics=metrics,
        )
        .order_by(None)
        .order_by(Reading.reading_at.asc())
        .all()
    )

    # The room as of the window's start, not the logger's room today.
    room_id = device_service.room_at(
        db, company_id=company_id, device_id=device_id, moment=date_from
    )
    names = _room_names(
        db, company_id=company_id, room_ids={room_id} if room_id else set()
    )

    payload = export_service.export_readings_csv(
        rows,
        serial_number=device.serial_number,
        room_name=names.get(room_id),
        metrics=metrics,
        tz=tz,
    )
    stamp = date_from.strftime("%Y%m%d")
    filename = f"environmental-{device.serial_number}-{stamp}.csv"
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/readings/report", dependencies=[Depends(require_env_export)])
async def environmental_report(
    db: DbSession,
    company_id: CurrentCompany,
    device_id: UUID = Query(...),
    date_from: datetime = Query(...),
    date_to: datetime = Query(...),
    metric: list[Metric] | None = Query(None),
    tz: str = Query("UTC", description="IANA zone, e.g. America/Chicago"),
    view: str = Query(
        "table",
        pattern="^(table|charts)$",
        description="Which report: the numerical table, or the charts.",
    ),
    inline: bool = Query(True),
):
    """PDF of the readings — replaces the legacy QWeb report.

    ``view`` mirrors the tab the operator is looking at, so Print produces what
    is on screen rather than always the table.

    The two differ sharply in cost, and it is worth knowing which you asked
    for. The table renders every raw reading, so it is O(rows) — WeasyPrint's
    table layout dominates, at roughly 4ms a row. The charts render the same
    downsampled series the screen draws, capped at a few hundred points, so a
    year costs about the same as a day.

    The path carries no `.pdf` extension on purpose: download managers treat
    any URL ending in .pdf as a download, abort the page's fetch() and take it
    over, and the Print button then fails with no status. See
    `core/report_engine.pdf_response`.
    """
    date_from = _require_tz_aware(date_from, "date_from")
    date_to = _require_tz_aware(date_to, "date_to")
    metrics = metric or list(DEFAULT_CHART_METRICS)

    builder = (
        report_contexts.environmental_chart_pdf_ctx
        if view == "charts"
        else report_contexts.environmental_data_pdf_ctx
    )
    template = (
        "environmental/environmental_charts.html"
        if view == "charts"
        else "environmental/environmental_data.html"
    )

    # Both are CPU-bound and synchronous; off the event loop they go.
    ctx = await asyncio.to_thread(
        builder,
        db,
        company_id=company_id,
        device_id=device_id,
        date_from=date_from,
        date_to=date_to,
        metrics=metrics,
        tz=tz,
    )
    pdf = await asyncio.to_thread(render_pdf, template, ctx)
    stamp = date_from.strftime("%Y%m%d")
    serial = ctx["report"]["device"]["serial_number"]
    suffix = "charts" if view == "charts" else "data"
    return pdf_response(
        pdf, f"environmental-{serial}-{suffix}-{stamp}.pdf", inline=inline
    )


# ── Thresholds ────────────────────────────────────────────────────────────


def _decorate_thresholds(
    db: Session, *, company_id: UUID, rows: list[Threshold]
) -> list[dict]:
    names = _room_names(
        db, company_id=company_id, room_ids={t.room_id for t in rows if t.room_id}
    )
    serials = {}
    device_ids = {t.device_id for t in rows if t.device_id}
    if device_ids:
        serials = {
            row[0]: row[1]
            for row in db.query(Device.id, Device.serial_number)
            .filter(Device.company_id == company_id, Device.id.in_(device_ids))
            .all()
        }

    out = []
    for row in rows:
        payload = ThresholdResponse.model_validate(row).model_dump()
        payload["room_name"] = names.get(row.room_id)
        payload["device_serial"] = serials.get(row.device_id)
        out.append(payload)
    return out


@router.get(
    "/thresholds",
    response_model=Page[ThresholdResponse],
    dependencies=[Depends(require_env_read)],
)
def list_thresholds(
    db: DbSession,
    company_id: CurrentCompany,
    metric: Metric | None = Query(None),
    scope: ThresholdScope | None = Query(None),
    device_id: UUID | None = Query(None),
    room_id: UUID | None = Query(None),
    is_active: bool | None = Query(None),
    q: str | None = Query(None, max_length=200),
    sort: str | None = Query(
        None, description="Column key, '-' prefix for descending, e.g. -severity"
    ),
):
    query = threshold_service.list_thresholds_query(
        db,
        company_id=company_id,
        metric=metric,
        scope=scope,
        device_id=device_id,
        room_id=room_id,
        is_active=is_active,
        search=q,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: _decorate_thresholds(
            db, company_id=company_id, rows=rows
        ),
    )


@router.post(
    "/thresholds",
    response_model=ThresholdResponse,
    status_code=201,
    dependencies=[Depends(require_env_manage_thresholds)],
)
def create_threshold(
    db: DbSession, company_id: CurrentCompany, user: CurrentUser, data: ThresholdCreate
):
    threshold = threshold_service.create_threshold(
        db, company_id=company_id, actor_id=user.user_id, **data.model_dump()
    )
    return _decorate_thresholds(db, company_id=company_id, rows=[threshold])[0]


@router.post(
    "/thresholds/bulk-delete",
    response_model=BulkDeleteResponse,
    dependencies=[Depends(require_env_manage_thresholds)],
)
def bulk_delete_thresholds(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    data: BulkDeleteRequest,
):
    deleted = threshold_service.bulk_delete_thresholds(
        db, company_id=company_id, threshold_ids=data.ids, actor_id=user.user_id
    )
    return {"deleted": deleted}


@router.get(
    "/thresholds/{threshold_id}",
    response_model=ThresholdResponse,
    dependencies=[Depends(require_env_read)],
)
def get_threshold(db: DbSession, company_id: CurrentCompany, threshold_id: UUID):
    threshold = threshold_service.get_threshold(db, threshold_id, company_id=company_id)
    return _decorate_thresholds(db, company_id=company_id, rows=[threshold])[0]


@router.patch(
    "/thresholds/{threshold_id}",
    response_model=ThresholdResponse,
    dependencies=[Depends(require_env_manage_thresholds)],
)
def update_threshold(
    db: DbSession,
    company_id: CurrentCompany,
    threshold_id: UUID,
    data: ThresholdUpdate,
):
    threshold = threshold_service.update_threshold(
        db,
        threshold_id,
        company_id=company_id,
        **data.model_dump(exclude_unset=True),
    )
    return _decorate_thresholds(db, company_id=company_id, rows=[threshold])[0]


# ── Alarms ────────────────────────────────────────────────────────────────


def _decorate_alarms(
    db: Session, *, company_id: UUID, rows: list[AlarmEvent]
) -> list[dict]:
    names = _room_names(
        db, company_id=company_id, room_ids={a.room_id for a in rows if a.room_id}
    )
    device_ids = {a.device_id for a in rows}
    serials = (
        {
            row[0]: row[1]
            for row in db.query(Device.id, Device.serial_number)
            .filter(Device.company_id == company_id, Device.id.in_(device_ids))
            .all()
        }
        if device_ids
        else {}
    )

    out = []
    for row in rows:
        payload = AlarmResponse.model_validate(row).model_dump()
        payload["room_name"] = names.get(row.room_id)
        payload["device_serial"] = serials.get(row.device_id)
        payload["unit"] = CANONICAL_UNITS.get(row.metric)
        payload["acknowledged_by_name"] = tracking.user_name(db, row.acknowledged_by_id)
        out.append(payload)
    return out


@router.get(
    "/alarms",
    response_model=Page[AlarmListItem],
    dependencies=[Depends(require_env_read)],
)
def list_alarms(
    db: DbSession,
    company_id: CurrentCompany,
    state: AlarmState | None = Query(None),
    device_id: UUID | None = Query(None),
    metric: Metric | None = Query(None),
    severity: AlarmSeverity | None = Query(None),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    open_only: bool = Query(False),
    q: str | None = Query(None, max_length=200),
    sort: str | None = Query(
        None, description="Column key, '-' prefix for descending, e.g. -opened_at"
    ),
):
    if (
        date_from is not None
        and date_to is not None
        # A naive and an aware datetime can't be compared; Postgres reads both.
        and (date_from.tzinfo is None) == (date_to.tzinfo is None)
        and date_to < date_from
    ):
        raise field_error("date_to", "Range end must be on or after Range start.")
    query = alarm_service.list_alarms_query(
        db,
        company_id=company_id,
        state=state,
        device_id=device_id,
        metric=metric,
        severity=severity,
        date_from=date_from,
        date_to=date_to,
        open_only=open_only,
        search=q,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: _decorate_alarms(db, company_id=company_id, rows=rows),
    )


@router.get(
    "/alarms/{alarm_id}",
    response_model=AlarmResponse,
    dependencies=[Depends(require_env_read)],
)
def get_alarm(db: DbSession, company_id: CurrentCompany, alarm_id: UUID):
    alarm = alarm_service.get_alarm(db, alarm_id, company_id=company_id)
    return _decorate_alarms(db, company_id=company_id, rows=[alarm])[0]


@router.post(
    "/alarms/{alarm_id}/acknowledge",
    response_model=AlarmResponse,
    dependencies=[Depends(require_env_alarm_acknowledge)],
)
def acknowledge_alarm(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    alarm_id: UUID,
    data: AlarmAcknowledgeRequest,
):
    """Acknowledge an open alarm — stops the reminders, does not close it.

    Closing is a fact about the room, not something a person asserts: a
    threshold alarm resolves when the reading comes back inside its band.
    """
    alarm = alarm_service.acknowledge(
        db, alarm_id, company_id=company_id, actor_id=user.user_id, note=data.note
    )
    return _decorate_alarms(db, company_id=company_id, rows=[alarm])[0]


@router.post(
    "/alarms/{alarm_id}/resolve",
    response_model=AlarmResponse,
    dependencies=[Depends(require_env_alarm_acknowledge)],
)
def resolve_alarm(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    alarm_id: UUID,
    data: AlarmAcknowledgeRequest,
):
    """Close an offline alarm by hand.

    Only valid for ``device_offline``: a logger returned to the vendor will
    never report again and its alarm would otherwise stay open forever. A
    threshold alarm cannot be forced shut.
    """
    alarm = alarm_service.resolve_manually(
        db, alarm_id, company_id=company_id, actor_id=user.user_id, note=data.note
    )
    return _decorate_alarms(db, company_id=company_id, rows=[alarm])[0]
