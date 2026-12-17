"""Automatic field-change tracking — the keystone of Chatter.

When a tracked column on a Chatter-enabled record changes, this fires two
``Session`` listeners to auto-post a ``tracking`` message authored by the acting user:

1. ``before_flush`` — *read only.* For every dirty, Chatter-enabled instance, inspect
   each tracked column's attribute history and capture ``(field, old, new)``. The
   change-sets are stashed on ``session.info``; nothing is written here.
2. ``after_flush`` — *write.* For each stashed change-set, build the ``tracking``
   ``Message`` (+ its ``MessageTrackingValue`` rows) and fan out notifications to the
   record's followers. New objects added during ``after_flush`` are persisted by the
   commit's flush. They carry no ``__chatter_model__``, so they never re-trigger
   tracking — no recursion.

The acting user comes from ``current_actor_id`` (set by ``ActorContextMiddleware``);
``company_id`` is read straight off the record. The whole thing is best-effort: any
error is swallowed and logged so a tracking failure can never break the user's own
transaction.
"""

import enum
import functools
import uuid

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from core.context import current_actor_id
from core.loggers import logger

_PENDING_KEY = "chatter_pending_tracking"


#: Attributes tried, in order, to name a referenced row when its model is not
#: Chatter-registered (a registered model's own ``title_field`` wins).
_DISPLAY_ATTRS = (
    "name",
    "full_name",
    "display_name",
    "title",
    "label",
    "number",
    "code",
    "email",
)


def _fk_target(obj, field: str):
    """The mapped class a single-column FK attribute points at, or ``None``.

    ``obj`` may be an instance or the model class itself."""
    model = obj if isinstance(obj, type) else type(obj)
    try:
        column = inspect(model).columns[field]
    except Exception:
        return None
    fks = list(column.foreign_keys)
    if len(fks) != 1:
        return None
    table = fks[0].column.table
    for mapper in inspect(model).registry.mappers:
        if mapper.local_table is table:
            return mapper.class_
    return None


def _display_name(session: Session, target, value) -> str | None:
    """Name a referenced row so the timeline reads "Lead auditor: Jane Doe"
    rather than a UUID. Falls back to the raw id if the row is gone or has no
    usable label — the change is still recorded either way."""
    if value is None:
        return None
    with session.no_autoflush:
        row = session.get(target, value)
    if row is None:
        return str(value)
    return _row_label(target, row) or str(value)


def _row_label(target, row) -> str | None:
    """The human name of a referenced row, or ``None`` if it has none."""
    if target.__tablename__ == "users":
        profile = getattr(row, "profile", None)
        return (profile.full_name if profile else None) or row.email
    # People tables (employees) carry split name columns rather than one.
    first = getattr(row, "first_name", None)
    if first:
        given = getattr(row, "preferred_name", None) or first
        return " ".join(p for p in (given, getattr(row, "last_name", None)) if p)
    # Local import: registry has no deps, but keep tracking import-light.
    from .registry import CHATTER_MODELS

    attrs = [
        meta.title_field
        for meta in CHATTER_MODELS.values()
        if meta.model is target and meta.title_field != "id"
    ] + list(_DISPLAY_ATTRS)
    for attr in attrs:
        label = getattr(row, attr, None)
        if label:
            return str(label)
    return None


def resolve_legacy_fk_values(session: Session, model, tracking_values) -> dict:
    """Display names for tracking values stored as raw ids.

    Entries written before FK values were resolved at capture time hold the
    referenced row's UUID. They are not rewritten — the stored audit trail
    stays exactly as recorded — this only maps ``uuid string -> name`` for
    display, one batched query per referenced table. Ids whose row is gone
    are simply absent, so the caller shows the raw value."""
    wanted: dict[type, set[uuid.UUID]] = {}
    for tv in tracking_values:
        if tv.field_type == "many2one":
            continue
        target = _fk_target(model, tv.field_name)
        if target is None:
            continue
        for raw in (tv.old_value, tv.new_value):
            try:
                wanted.setdefault(target, set()).add(uuid.UUID(raw))
            except (TypeError, ValueError):
                continue
    labels: dict[str, str] = {}
    for target, ids in wanted.items():
        for row in session.query(target).filter(target.id.in_(ids)):
            label = _row_label(target, row)
            if label:
                labels[str(row.id)] = label
    return labels


def _format(value, labels: dict[str, str] | None = None) -> str | None:
    if value is None:
        return None
    if isinstance(value, enum.Enum):
        code = str(value.value)
        return (labels or {}).get(code, code)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value)
    return (labels or {}).get(text, text) if labels else text


def _humanize(code: str) -> str:
    """``on_leave`` → ``On leave``: the fallback for a code with no label."""
    return code.replace("_", " ").strip().capitalize() or code


@functools.cache
def value_labels(model, field: str) -> dict[str, str] | None:
    """Code → label for a tracked column that stores a code, or ``None``.

    A model names its labels in ``__chatter_labels__`` (field → {code: label},
    the words its screens show, CB-17). An enum column with no label for a
    code falls back to the code in words, so the history never shows
    ``in_progress``. Used when a change is recorded and again when an older
    entry, stored as the code, is shown."""
    custom = (getattr(model, "__chatter_labels__", None) or {}).get(field) or {}
    named = {
        str(k.value if isinstance(k, enum.Enum) else k): v for k, v in custom.items()
    }
    try:
        column_type = inspect(model).columns[field].type
    except Exception:
        return named or None
    enum_class = getattr(column_type, "enum_class", None)
    codes = (
        [str(m.value) for m in enum_class]
        if enum_class is not None
        else list(getattr(column_type, "enums", None) or [])
    )
    if not codes:
        return named or None
    return {code: named.get(code) or _humanize(code) for code in codes} | named


def _capture(obj, session: Session | None = None) -> dict | None:
    """Read attribute history for the object's tracked columns. Read-only."""
    track: dict = getattr(type(obj), "__chatter_track__", {}) or {}
    if not track:
        return None
    state = inspect(obj)
    changes: list[dict] = []
    for field, label in track.items():
        try:
            history = state.attrs[field].history
        except Exception:
            continue
        if not history.has_changes():
            continue
        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else None
        if old == new:
            continue
        ref = new if new is not None else old
        field_type = type(ref).__name__ if ref is not None else None
        labels = value_labels(type(obj), field)
        old_value, new_value = _format(old, labels), _format(new, labels)
        target = _fk_target(obj, field)
        if session is not None and target is not None:
            try:
                old_value = _display_name(session, target, old)
                new_value = _display_name(session, target, new)
                field_type = "many2one"
            except Exception:
                logger.warning("Chatter FK label lookup failed", exc_info=True)
        changes.append(
            {
                "field_name": field,
                "field_label": label,
                "old_value": old_value,
                "new_value": new_value,
                "field_type": field_type,
            }
        )
    if not changes:
        return None
    return {
        "res_model": obj.__chatter_model__,
        "res_id": obj.id,
        "company_id": getattr(obj, "company_id", None),
        "changes": changes,
    }


@event.listens_for(Session, "before_flush")
def _chatter_capture_changes(session: Session, flush_context, instances) -> None:
    pending = session.info.setdefault(_PENDING_KEY, [])
    for obj in session.dirty:
        try:
            if not getattr(type(obj), "__chatter_model__", None):
                continue
            if not session.is_modified(obj, include_collections=False):
                continue
            captured = _capture(obj, session)
            if captured:
                pending.append(captured)
        except Exception:
            logger.warning("Chatter change capture failed", exc_info=True)


@event.listens_for(Session, "after_flush")
def _chatter_post_tracking(session: Session, flush_context) -> None:
    pending = session.info.get(_PENDING_KEY)
    if not pending:
        return
    # Clear first so the objects we create below (flushed at commit) don't loop.
    session.info[_PENDING_KEY] = []
    actor_id = current_actor_id.get()
    # Local import avoids a circular import at module load (services imports models).
    from .services import record_field_tracking

    for change_set in pending:
        try:
            with session.no_autoflush:
                record_field_tracking(
                    session,
                    res_model=change_set["res_model"],
                    res_id=change_set["res_id"],
                    company_id=change_set["company_id"],
                    changes=change_set["changes"],
                    actor_id=actor_id,
                )
        except Exception:
            logger.warning(
                "Chatter tracking failed for %s/%s",
                change_set["res_model"],
                change_set["res_id"],
                exc_info=True,
            )
