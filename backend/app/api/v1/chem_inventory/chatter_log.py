"""The notes `Chemical.__chatter_track__` (models.py) can't produce on its own.

That dict covers every plain column, so the platform's automatic field-change
listener (`api/v1/chatter/tracking.py`) already posts a tracking entry for any
field a PATCH changes, FK values resolved to the referenced row's name. What's
left, matching the gaps `chatter/README.md` documents for every module:

* **Storage options** -- a many-to-many collection (`Chemical.storage_options`),
  and the listener is explicitly blind to collections
  (`session.is_modified(obj, include_collections=False)`).
* **Creation** -- a brand-new row is never in `session.dirty`, so no flush-time
  diff exists for it (`services.py::create_chemical` already posts this one
  directly via `chatter.services.post_message`).
* **Deletion** -- removing a row is not a column change either, and unlike a
  study's child records (`study_radar/services/chatter_log.py`), a chemical has
  no parent thread to log to: the note goes to its own, about-to-vanish thread.
  It is not reachable from the chemical's own (now 404) detail page afterwards,
  but it still exists in `chatter_messages` for anyone who needs to account for
  a deleted record directly.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.chatter.models import Message, MessageType

RES_MODEL = "chem_chemical"


def log(
    db: Session,
    *,
    company_id: UUID,
    res_id: UUID,
    body: str,
    actor_id: UUID | None = None,
) -> Message:
    """Post one internal note. Flushes, never commits -- the caller owns the
    transaction, same as every other module's `chatter_log.log`."""
    message = Message(
        company_id=company_id,
        res_model=RES_MODEL,
        res_id=res_id,
        author_id=actor_id,
        message_type=MessageType.note,
        body=body,
        is_internal=True,
    )
    db.add(message)
    db.flush()
    return message


def log_storage_options_change(
    db: Session,
    *,
    company_id: UUID,
    res_id: UUID,
    actor_id: UUID | None,
    old_names: list[str],
    new_names: list[str],
) -> Message | None:
    """Record the one collection `__chatter_track__` can't see. Returns
    ``None`` (posts nothing) when the set didn't actually change."""
    if sorted(old_names) == sorted(new_names):
        return None
    return log(
        db,
        company_id=company_id,
        res_id=res_id,
        actor_id=actor_id,
        body=(
            "Storage Options updated.\n"
            f"Storage Options: {', '.join(old_names) or '—'} → "
            f"{', '.join(new_names) or '—'}"
        ),
    )


def log_deletion(
    db: Session,
    *,
    company_id: UUID,
    res_id: UUID,
    actor_id: UUID | None,
    what: str,
) -> Message:
    return log(
        db,
        company_id=company_id,
        res_id=res_id,
        actor_id=actor_id,
        body=f"{what} deleted.",
    )
