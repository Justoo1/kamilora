"""Sequence API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from api.v1.auth.dependencies import require_admin, require_permission
from core.db import safe_commit
from core.dependencies import CurrentCompany, DbSession

from . import services
from .models import Sequence
from .schemas import (
    SequenceCreate,
    SequenceDrawResponse,
    SequenceResponse,
    SequenceUpdate,
)

router = APIRouter()

require_seq_read = require_permission("sequences", ["read"])
require_seq_create = require_permission("sequences", ["create"])
require_seq_update = require_permission("sequences", ["update"])
require_seq_delete = require_permission("sequences", ["delete"])


@router.post(
    "/",
    response_model=SequenceResponse,
    status_code=201,
    dependencies=[Depends(require_admin)],
)
def create_sequence(
    db: DbSession, company_id: CurrentCompany, data: SequenceCreate
) -> SequenceResponse:
    """Create a new sequence, scoped to the caller's own company.

    `data.company_id` is ignored in favour of the authenticated caller's own
    company — same reasoning as `list_sequences`: a client-supplied
    `company_id` would let this admin-only endpoint plant a sequence in
    another tenant. (Startup seeding builds `Sequence` rows directly via the
    ORM, not through this endpoint, so nothing else relies on choosing it.)
    """
    data.company_id = company_id
    seq = services.create_sequence(db, data)
    safe_commit(db)
    return services.get_sequence_with_preview(db, seq.id, company_id=company_id)


@router.get(
    "/", response_model=list[SequenceResponse], dependencies=[Depends(require_seq_read)]
)
def list_sequences(
    db: DbSession,
    company_id: CurrentCompany,
    code: str | None = None,
) -> list[SequenceResponse]:
    """List this tenant's sequences, optionally narrowed by code.

    Always scoped to the caller's own company — a cross-tenant `company_id`
    query param would let one tenant's admin screen read another's sequence
    counters, the same mistake `CurrentCompany` exists everywhere else in
    this app to prevent.
    """
    query = db.query(Sequence).filter(Sequence.company_id == company_id)
    if code:
        query = query.filter(Sequence.code == code)
    sequences = query.all()
    return [
        services.get_sequence_with_preview(db, s.id, company_id=company_id)
        for s in sequences
    ]


@router.get(
    "/next",
    response_model=SequenceDrawResponse,
    dependencies=[Depends(require_seq_read)],
)
def draw_next_by_code(
    db: DbSession,
    company_id: CurrentCompany,
    code: str,
    prefix: str | None = None,
) -> SequenceDrawResponse:
    """Draw the next number for a sequence by code, scoped to the current company (mutates).

    ``prefix``, if given, replaces the sequence's own stored prefix for this
    one draw only -- the row's own prefix column, suffix, padding and
    counter are untouched. Useful for a caller that composes its own
    per-call prefix (e.g. per-study or per-site) rather than keeping one
    fixed prefix per code. Returns 404 if no sequence is configured for
    this code.

    Registered here, before `/{sequence_id}`, on purpose: Starlette matches
    routes in registration order, not by specificity, so a literal path
    registered after a parameterized one is unreachable -- any GET to
    `/next` would otherwise be swallowed by `/{sequence_id}` first, with
    "next" failing UUID validation as the id.
    """
    try:
        result = services.next_by_code(db, company_id, code, prefix=prefix)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(
            status_code=404, detail="No sequence configured for this code."
        )
    safe_commit(db)
    return result


@router.get(
    "/{sequence_id}",
    response_model=SequenceResponse,
    dependencies=[Depends(require_seq_read)],
)
def get_sequence(
    db: DbSession, company_id: CurrentCompany, sequence_id: UUID
) -> SequenceResponse:
    """Get a sequence by ID, with non-mutating preview."""
    return services.get_sequence_with_preview(db, sequence_id, company_id=company_id)


@router.patch(
    "/{sequence_id}",
    response_model=SequenceResponse,
    dependencies=[Depends(require_admin)],
)
def update_sequence(
    db: DbSession, company_id: CurrentCompany, sequence_id: UUID, data: SequenceUpdate
) -> SequenceResponse:
    """Update a sequence."""
    services.update_sequence(db, sequence_id, data, company_id=company_id)
    safe_commit(db)
    return services.get_sequence_with_preview(db, sequence_id, company_id=company_id)


@router.delete("/{sequence_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_sequence(
    db: DbSession, company_id: CurrentCompany, sequence_id: UUID
) -> None:
    """Delete a sequence and its backing DB sequences."""
    services.delete_sequence(db, sequence_id, company_id=company_id)
    safe_commit(db)


@router.get(
    "/{sequence_id}/next",
    response_model=SequenceDrawResponse,
    dependencies=[Depends(require_seq_read)],
)
def draw_next_by_id(
    db: DbSession,
    company_id: CurrentCompany,
    sequence_id: UUID,
    prefix: str | None = None,
) -> SequenceDrawResponse:
    """Draw the next number for a sequence by its ID (mutates).

    ``prefix``, if given, replaces the sequence's own stored prefix for this
    one draw only -- see ``services.next_by_code``'s docstring.
    """
    try:
        result = services.next_by_id(
            db, sequence_id, company_id=company_id, prefix=prefix
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    safe_commit(db)
    return result
