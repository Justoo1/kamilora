"""The study history, written to Chatter.

This replaces the module's own ``sr_audit_event`` table. Chatter is the
platform's record-history infrastructure -- described in
``api/v1/chatter/README.md`` -- and every other module already uses it, so a
study's history now reads the same way an employee's or an invoice's does, in
the same widget, with followers and notifications included for free.

**What Chatter does on its own.** Two ``Session`` listeners watch every flush;
when a column named in a model's ``__chatter_track__`` changes, a ``tracking``
message is posted automatically, authored by the acting user. Ordinary field
edits therefore need no code here at all -- the dict on the model *is* the
configuration. ``Study``, ``StudyMilestone``, ``StudyChangeOrder``,
``CustomerAdvance`` and ``PpsLine`` each declare one.

**What it cannot see, and this module supplies.** The README names the gaps:
the listener reads ``session.dirty``, so a *create* is invisible; a bulk
``query(...).update({...})`` bypasses the unit of work entirely; and anything
not named in ``__chatter_track__`` is ignored. Those are exactly the moments a
study's history would otherwise go quiet, so the services post an explicit note
instead -- a creation, a deletion, a batch, a transition, a signature, and the
changes to a study's 1:1 satellite rows.

**Where the notes go.** A study's satellites and children write to the *study's*
thread (``res_model="sr_study"``, ``res_id=<study id>``) rather than to threads
of their own. Chatter's link is polymorphic with no foreign key, which makes
that legal, and it is what keeps "what happened to this study" a single list
somebody can read top to bottom instead of a hunt through a dozen sub-records.

Notes are internal (``is_internal=True``): they are operational history, not
correspondence, and they should never be mistaken for something written to the
client.
"""

from __future__ import annotations

import enum
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from api.v1.chatter.models import Message, MessageType

STUDY = "sr_study"

#: Fields whose change requires a recorded reason (spec 9.1).
#:
#: Keyed by entity type so "status" on a study is regulated while a status
#: record's own name is not. A field absent here is still recorded in the
#: thread -- it just does not block the write for want of a justification.
#:
#: The study's own editable fields are deliberately absent. Study operations
#: asked for the prompt on ``study_director_id`` and ``is_glp`` to be dropped:
#: it fired on ordinary corrections during set-up, and a justification demanded
#: on every edit is answered with "update" rather than a sentence worth reading.
#: ``StudyMilestone.date_actual_start``/``date_actual_completion`` were
#: dropped for the same reason: recording when work started or finished is the
#: ordinary case, not the exception, and a reason demanded on every one of
#: those got the same "update"-shaped answers. Reopening a completed
#: milestone (``MilestoneReopen.reason``) keeps its own, separate hard
#: requirement -- a completion date that appears and then disappears is not
#: the ordinary case.
#: The fields left here are the lifecycle ones, which are not reachable through
#: a field PATCH -- they move through ``/state`` and ``/generate-number``, each
#: of which collects its reason as part of the action rather than as an
#: interruption.
REGULATED_FIELDS: dict[str, frozenset[str]] = {
    "sr_study": frozenset({"study_number", "state", "status_id"}),
}


def is_regulated(entity_type: str, field_name: str) -> bool:
    return field_name in REGULATED_FIELDS.get(entity_type, frozenset())


def assert_reason_for(
    entity_type: str, changed_fields: Iterable[str], reason: str | None
) -> None:
    """Refuse a write that touches a regulated field without a reason.

    Raised as 422 rather than 403: the caller is permitted to make the change,
    they have simply not said why yet, and the UI's job is to prompt.
    """
    regulated = sorted(f for f in changed_fields if is_regulated(entity_type, f))
    if regulated and not (reason or "").strip():
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "audit.reason_required",
                "message": (
                    "A reason for change is required when editing: "
                    + ", ".join(regulated)
                ),
                "fields": regulated,
            },
        )


def render(value: Any) -> str:
    """Render a value for a note.

    Enums by their stable value, never their label, so a renamed display string
    does not make historic entries unreadable (spec 9.5). The Enum check comes
    first because several enums here subclass ``str``: testing for ``str`` first
    would send ``StudyState.new`` through ``str()`` and write the Python repr,
    "StudyState.new", rather than "new".

    Knows nothing about foreign keys — a UUID value prints as a UUID. Use
    ``resolve()`` instead wherever the value might be a reference to another
    row (a ``*_id`` field); this stays the plain fallback for everything else.
    """
    if value is None or value == "":
        return "—"
    if isinstance(value, enum.Enum):
        return str(value.value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


def _reference_label(db: Session, obj: Any, field: str, value: Any) -> str | None:
    """A referenced row's name ("Jane Doe", "FDA", "Dog") rather than its id.

    Reuses Chatter's own FK resolver (``api.v1.chatter.tracking``, the same
    code the automatic ``__chatter_track__`` listener runs) so an explicit
    note names a user or reference row exactly the way the listener's own
    entries do — one resolver, not a second one reinvented here.
    """
    from api.v1.chatter.tracking import _display_name, _fk_target

    target = _fk_target(obj, field)
    if target is None:
        return None
    return _display_name(db, target, value)


def resolve(db: Session, obj: Any, field: str, value: Any) -> str:
    """Render one field's value for a note, naming the row it references
    instead of printing a UUID when ``field`` is a foreign key on ``obj``'s
    model (e.g. ``status_id`` on a ``Study``). Falls back to ``render`` for
    every other kind of value, and when ``field`` turns out not to be a FK."""
    if isinstance(value, UUID):
        label = _reference_label(db, obj, field, value)
        if label is not None:
            return label
    return render(value)


def log(
    db: Session,
    *,
    company_id: UUID,
    res_id: UUID,
    body: str,
    actor_id: UUID | None = None,
    res_model: str = STUDY,
) -> Message:
    """Post one internal note. Flushes, never commits.

    The caller owns the transaction on purpose, as it did when this wrote audit
    rows: the note and the change it describes belong to the same unit of work.

    Unlike ``chatter.services.post_message`` this does not re-read the record to
    check it exists, and does not auto-follow the author. The caller is holding
    the record already, and being credited with a change is not a reason to
    start receiving mail about everything that happens to it afterwards.
    """
    message = Message(
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        author_id=actor_id,
        message_type=MessageType.note,
        body=body,
        is_internal=True,
    )
    db.add(message)
    db.flush()
    return message


def log_creation(
    db: Session,
    *,
    company_id: UUID,
    res_id: UUID,
    actor_id: UUID | None,
    what: str,
    res_model: str = STUDY,
) -> Message:
    """Record that something came into existence.

    Chatter's listener cannot: it reads ``session.dirty``, which a pending
    insert is not in. "When was this created, and by whom" is the first question
    of any walkthrough, so the services say so explicitly — the date is spelled
    out in the body itself rather than left to the message's own timestamp,
    which the UI only ever shows relative ("3 days ago") and which a printed
    or exported audit trail would otherwise lose entirely.
    """
    return log(
        db,
        company_id=company_id,
        res_id=res_id,
        actor_id=actor_id,
        res_model=res_model,
        body=f"{what} created.\nDate: {datetime.now().date().isoformat()}",
    )


def log_deletion(
    db: Session,
    *,
    company_id: UUID,
    res_id: UUID,
    actor_id: UUID | None,
    what: str,
    reason: str | None = None,
    res_model: str = STUDY,
) -> Message:
    """Record that something was removed.

    Posted to the parent's thread rather than the deleted record's own, which is
    the only way it stays readable: a thread keyed to a record nobody can open
    any more is evidence nobody will find.
    """
    body = f"{what} deleted."
    if reason:
        body += f"\nReason: {reason}"
    return log(
        db,
        company_id=company_id,
        res_id=res_id,
        actor_id=actor_id,
        res_model=res_model,
        body=body,
    )


def log_changes(
    db: Session,
    *,
    company_id: UUID,
    res_id: UUID,
    changes: dict[str, tuple[Any, Any]],
    actor_id: UUID | None,
    what: str,
    reason: str | None = None,
    res_model: str = STUDY,
    obj: Any | None = None,
) -> Message | None:
    """Record field changes the tracking listener cannot see.

    For the 1:1 satellites (design, schedule, financials) and for child rows
    edited through the study, whose own tables carry no ``__chatter_track__``.
    A model that has one needs none of this -- the listener has already posted.

    ``changes`` maps field name to ``(old, new)``. Pairs that did not actually
    change are skipped: a PATCH that resends an unchanged field should not
    manufacture history, or the thread becomes noise to filter rather than a
    record to read. Returns ``None`` when nothing moved.

    Pass ``obj`` -- the row ``changes``' field names belong to -- when any of
    them might be a foreign key (a ``*_id`` field): values then go through
    ``resolve()`` instead of the plain ``render()``, so the note names the
    referenced row rather than printing its UUID.
    """

    def _r(field: str, value: Any) -> str:
        return resolve(db, obj, field, value) if obj is not None else render(value)

    lines = [
        f"{field}: {_r(field, old)} → {_r(field, new)}"
        for field, (old, new) in changes.items()
        if _r(field, old) != _r(field, new)
    ]
    if not lines:
        return None

    body = f"{what} updated.\n" + "\n".join(lines)
    if reason:
        body += f"\nReason: {reason}"
    return log(
        db,
        company_id=company_id,
        res_id=res_id,
        actor_id=actor_id,
        res_model=res_model,
        body=body,
    )
