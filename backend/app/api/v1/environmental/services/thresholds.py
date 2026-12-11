"""Threshold CRUD.

Guarded by its own ``manage_thresholds`` verb rather than folded into
``configure``, because the legacy Odoo ACL read::

    access_temp_range_user,...,base.group_user,1,1,1,1

— every internal user, full CRUD, on the table that holds the alarm limits.
Anyone with a login could silence environmental monitoring for the whole
facility, and nothing recorded that they had.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Query, Session

from api.v1.facility.models import Room
from core.db import safe_commit
from core.loggers import logger
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error, name_taken

from .. import tracking
from ..domain.enums import METRIC_LABELS, Metric, ThresholdScope
from ..models import AlarmEvent, Device, Threshold

#: Click-a-heading sort keys for the threshold list. Text case-insensitive;
#: enums by code (metric/scope codes read in label order); severity by its
#: declared order, info < warning < critical, which is the useful one.
THRESHOLD_SORT_COLUMNS = {
    "name": func.lower(Threshold.name),
    "metric": cast(Threshold.metric, String),
    "scope": cast(Threshold.scope, String),
    "band": Threshold.min_value,
    "min_value": Threshold.min_value,
    "max_value": Threshold.max_value,
    "min_duration_minutes": Threshold.min_duration_minutes,
    "hysteresis": Threshold.hysteresis,
    "renotify_after_minutes": Threshold.renotify_after_minutes,
    "severity": Threshold.severity,
    "is_active": Threshold.is_active,
    "updated_at": Threshold.updated_at,
}


def _validate_scope_target(
    db: Session,
    *,
    company_id: UUID,
    scope: ThresholdScope,
    room_id: UUID | None,
    device_id: UUID | None,
) -> None:
    """Scope and target must agree, and the target must be ours.

    The CheckConstraint catches the first half as a 409 with no explanation;
    saying which field is wrong is the difference between a fixable mistake and
    a confusing one.
    """
    if scope is ThresholdScope.device:
        if device_id is None:
            raise field_error(
                "device_id",
                "Logger is required when the threshold applies to one logger.",
            )
        if room_id is not None:
            raise field_error(
                "room_id", "A threshold for one logger can't also name a room."
            )
    elif scope is ThresholdScope.room:
        if room_id is None:
            raise field_error(
                "room_id", "Room is required when the threshold applies to one room."
            )
        if device_id is not None:
            raise field_error(
                "device_id", "A threshold for one room can't also name a logger."
            )
    else:
        if room_id is not None or device_id is not None:
            raise field_error(
                "scope", "A company-wide threshold can't name a room or a logger."
            )

    # Re-query every client-supplied FK by id AND company_id, so a wrong-tenant
    # id is indistinguishable from a nonexistent one.
    if device_id is not None:
        exists = (
            db.query(Device.id)
            .filter(Device.id == device_id, Device.company_id == company_id)
            .first()
        )
        if exists is None:
            raise field_error(
                "device_id", "The selected logger doesn't exist in this company."
            )
    if room_id is not None:
        exists = (
            db.query(Room.id)
            .filter(Room.id == room_id, Room.company_id == company_id)
            .first()
        )
        if exists is None:
            raise field_error(
                "room_id", "The selected room doesn't exist in this company."
            )


def _assert_no_duplicate(
    db: Session,
    *,
    company_id: UUID,
    metric: Metric,
    scope: ThresholdScope,
    room_id: UUID | None,
    device_id: UUID | None,
    exclude_id: UUID | None = None,
) -> None:
    """One active threshold per metric per scope target.

    The partial unique indexes enforce this; checking first turns a bare 409
    into a message naming the threshold already in the way.
    """
    query = db.query(Threshold).filter(
        Threshold.company_id == company_id,
        Threshold.metric == metric,
        Threshold.scope == scope,
        Threshold.is_active.is_(True),
    )
    if scope is ThresholdScope.device:
        query = query.filter(Threshold.device_id == device_id)
    elif scope is ThresholdScope.room:
        query = query.filter(Threshold.room_id == room_id)
    if exclude_id is not None:
        query = query.filter(Threshold.id != exclude_id)

    clash = query.first()
    if clash is not None:
        if scope is ThresholdScope.device:
            target = f"logger {tracking.device_name(db, device_id)}"
        elif scope is ThresholdScope.room:
            target = f"room {tracking.room_name(db, room_id)}"
        else:
            target = "the whole company"
        raise field_error(
            "metric",
            f"'{clash.name}' already sets an active {METRIC_LABELS[metric]} limit "
            f"for {target}. Deactivate it first, or edit it instead.",
            status_code=409,
        )


def _assert_name_free(
    db: Session, *, company_id: UUID, name: str, exclude_id: Any = None
) -> None:
    """Names that differ only by case or spacing are the same name (CB-13)."""
    if name_taken(
        db,
        Threshold.name,
        name,
        scope=(Threshold.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=Threshold.id,
    ):
        raise field_error(
            "name", f"A threshold named '{name}' already exists.", status_code=409
        )


def _require_a_bound(min_value, max_value) -> None:
    if min_value is None and max_value is None:
        raise field_error(
            "min_value",
            "Set a minimum, a maximum, or both — otherwise nothing is monitored.",
        )


def get_threshold(db: Session, threshold_id: UUID, *, company_id: UUID) -> Threshold:
    threshold = (
        db.query(Threshold)
        .filter(Threshold.id == threshold_id, Threshold.company_id == company_id)
        .first()
    )
    if threshold is None:
        raise HTTPException(status_code=404, detail="Threshold not found.")
    return threshold


def list_thresholds_query(
    db: Session,
    *,
    company_id: UUID,
    metric: Metric | None = None,
    scope: ThresholdScope | None = None,
    device_id: UUID | None = None,
    room_id: UUID | None = None,
    is_active: bool | None = None,
    search: str | None = None,
    sort: str | None = None,
) -> Query:
    query = db.query(Threshold).filter(Threshold.company_id == company_id)
    cond = ilike_any(search, Threshold.name)
    room_cond = ilike_any(search, Room.name)
    device_cond = ilike_any(search, Device.serial_number, Device.label)
    if cond is not None and room_cond is not None and device_cond is not None:
        # Also the logger or room the limit applies to — "what limits does
        # Room 105 have" is the question people come here with.
        rooms = select(Room.id).where(Room.company_id == company_id, room_cond)
        devices = select(Device.id).where(Device.company_id == company_id, device_cond)
        query = query.filter(
            or_(cond, Threshold.room_id.in_(rooms), Threshold.device_id.in_(devices))
        )
    if metric is not None:
        query = query.filter(Threshold.metric == metric)
    if scope is not None:
        query = query.filter(Threshold.scope == scope)
    if device_id is not None:
        query = query.filter(Threshold.device_id == device_id)
    if room_id is not None:
        query = query.filter(Threshold.room_id == room_id)
    if is_active is not None:
        query = query.filter(Threshold.is_active.is_(is_active))
    return apply_sort(
        query,
        sort,
        THRESHOLD_SORT_COLUMNS,
        default=[Threshold.metric, Threshold.scope, func.lower(Threshold.name)],
        tiebreak=Threshold.id,
    )


def create_threshold(
    db: Session, *, company_id: UUID, actor_id: UUID | None = None, **fields
) -> Threshold:
    scope = fields["scope"]
    metric = fields["metric"]
    room_id = fields.get("room_id")
    device_id = fields.get("device_id")

    _validate_scope_target(
        db, company_id=company_id, scope=scope, room_id=room_id, device_id=device_id
    )
    _require_a_bound(fields.get("min_value"), fields.get("max_value"))
    _assert_name_free(db, company_id=company_id, name=fields["name"])
    if fields.get("is_active", True):
        _assert_no_duplicate(
            db,
            company_id=company_id,
            metric=metric,
            scope=scope,
            room_id=room_id,
            device_id=device_id,
        )

    threshold = Threshold(company_id=company_id, **fields)
    db.add(threshold)
    db.flush()
    # A create is not a column change, so the tracker cannot see it — the gap
    # QA found as ENV-BUG-09. Posted in the same transaction as the insert.
    # The date is spelled out in the body itself — the message's own
    # timestamp is only ever shown relative ("3 days ago") in the UI, and a
    # printed or exported audit trail would otherwise lose it entirely.
    tracking.log_note(
        db,
        res_model=Threshold.__chatter_model__,
        res_id=threshold.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Threshold '{threshold.name}' created. "
            f"{tracking.describe_threshold(db, threshold)}."
            f"\nDate: {datetime.now(UTC).date().isoformat()}"
        ),
    )
    safe_commit(db)
    db.refresh(threshold)
    return threshold


def update_threshold(
    db: Session, threshold_id: UUID, *, company_id: UUID, **fields
) -> Threshold:
    threshold = get_threshold(db, threshold_id, company_id=company_id)

    # Validate against the MERGED row, not the patch: a PATCH that changes only
    # `scope` would otherwise sail past a check that reads `device_id` from the
    # payload and finds nothing there.
    merged = {
        "metric": fields.get("metric", threshold.metric),
        "scope": fields.get("scope", threshold.scope),
        "room_id": fields.get("room_id", threshold.room_id),
        "device_id": fields.get("device_id", threshold.device_id),
        "min_value": fields.get("min_value", threshold.min_value),
        "max_value": fields.get("max_value", threshold.max_value),
        "is_active": fields.get("is_active", threshold.is_active),
    }

    _validate_scope_target(
        db,
        company_id=company_id,
        scope=merged["scope"],
        room_id=merged["room_id"],
        device_id=merged["device_id"],
    )
    _require_a_bound(merged["min_value"], merged["max_value"])
    if (
        merged["min_value"] is not None
        and merged["max_value"] is not None
        and merged["max_value"] <= merged["min_value"]
    ):
        raise field_error("max_value", "Maximum must be greater than Minimum.")
    if "name" in fields:
        _assert_name_free(
            db, company_id=company_id, name=fields["name"], exclude_id=threshold.id
        )
    if merged["is_active"]:
        _assert_no_duplicate(
            db,
            company_id=company_id,
            metric=merged["metric"],
            scope=merged["scope"],
            room_id=merged["room_id"],
            device_id=merged["device_id"],
            exclude_id=threshold.id,
        )

    for key, value in fields.items():
        setattr(threshold, key, value)

    safe_commit(db)
    db.refresh(threshold)
    return threshold


def bulk_delete_thresholds(
    db: Session,
    *,
    company_id: UUID,
    threshold_ids: list[UUID],
    actor_id: UUID | None = None,
) -> int:
    """Delete thresholds that no alarm points at.

    An alarm keeps a snapshot of the limits it opened under, but it also links
    back to the threshold that raised it, and an *unresolved* alarm is still
    being evaluated against it. A threshold behind any alarm is refused with a
    409 naming it, and deactivating is offered instead (CB-28) — which keeps
    the limits on record and stops the alarming.
    """
    if not threshold_ids:
        return 0
    rows = (
        db.query(Threshold)
        .filter(Threshold.company_id == company_id, Threshold.id.in_(threshold_ids))
        .all()
    )
    if not rows:
        return 0
    ids = [t.id for t in rows]
    alarm_counts: dict[Any, int] = {
        row[0]: row[1]
        for row in db.query(AlarmEvent.threshold_id, func.count())
        .filter(AlarmEvent.company_id == company_id, AlarmEvent.threshold_id.in_(ids))
        .group_by(AlarmEvent.threshold_id)
    }
    in_use = [
        f"'{t.name}' ({alarm_counts[t.id]} alarm{'s' if alarm_counts[t.id] != 1 else ''})"
        for t in rows
        if alarm_counts.get(t.id)
    ]
    if in_use:
        listed = ", ".join(in_use[:5])
        more = f" and {len(in_use) - 5} more" if len(in_use) > 5 else ""
        raise HTTPException(
            status_code=409,
            detail=(
                f"Can't delete a threshold that has raised alarms: {listed}{more}. "
                "Clear Active on it instead — the limits stay on record and no "
                "new alarms are raised."
            ),
        )

    for threshold in rows:
        body = (
            f"Threshold '{threshold.name}' deleted. "
            f"It was: {tracking.describe_threshold(db, threshold)}."
        )
        # On the threshold's own History (kept, keyed by id) and — because a
        # deleted record's page is gone — on the logger it applied to, if any.
        tracking.log_note(
            db,
            res_model=Threshold.__chatter_model__,
            res_id=threshold.id,
            company_id=company_id,
            actor_id=actor_id,
            body=body,
        )
        if threshold.device_id is not None:
            tracking.log_note(
                db,
                res_model=Device.__chatter_model__,
                res_id=threshold.device_id,
                company_id=company_id,
                actor_id=actor_id,
                body=body,
            )
        logger.info(
            "Environmental threshold %r (%s) deleted by %s",
            threshold.name,
            threshold.id,
            actor_id,
        )
    deleted = (
        db.query(Threshold)
        .filter(Threshold.company_id == company_id, Threshold.id.in_(ids))
        .delete(synchronize_session=False)
    )
    safe_commit(db)
    return deleted
