"""Redirects: old addresses that send visitors on to new ones.

The system adds one when a page, post or event that the public could
already reach changes address, so links other sites hold keep working.
People add their own on Website → Settings.
"""

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from ..models import WebRedirect
from ..schemas import BulkDeleteResult, RedirectIn, RedirectOut
from .common import many_text, not_found, site_note

REDIRECT_SORT_COLUMNS = {
    "from_path": func.lower(WebRedirect.from_path),
    "to_path": func.lower(WebRedirect.to_path),
    "is_automatic": WebRedirect.is_automatic,
    "created_at": WebRedirect.created_at,
}


def moved(db: Session, company_id: UUID, old_path: str, new_path: str) -> None:
    """Something public moved from ``old_path`` to ``new_path``. Not
    committed: the caller's save carries it."""
    if old_path == new_path:
        return
    rows = db.query(WebRedirect).filter(WebRedirect.company_id == company_id).all()
    for row in rows:
        # The new address is live again: a redirect away from it would hide it.
        if row.from_path == new_path:
            db.delete(row)
        # Whatever pointed at the old address now points at the new one, so
        # nobody is sent through two hops.
        elif row.to_path == old_path:
            row.to_path = new_path
    db.flush()
    existing = next((r for r in rows if r.from_path == old_path), None)
    if existing is not None and existing in db:
        existing.to_path = new_path
        existing.is_automatic = True
    else:
        db.add(
            WebRedirect(
                company_id=company_id,
                from_path=old_path,
                to_path=new_path,
                is_automatic=True,
            )
        )
    db.flush()


def taken_back(db: Session, company_id: UUID, path: str) -> None:
    """``path`` belongs to a live page again: drop any redirect away from it."""
    db.query(WebRedirect).filter(
        WebRedirect.company_id == company_id, WebRedirect.from_path == path
    ).delete(synchronize_session=False)


def find(db: Session, company_id: UUID, path: str) -> WebRedirect | None:
    return (
        db.query(WebRedirect)
        .filter(WebRedirect.company_id == company_id, WebRedirect.from_path == path)
        .first()
    )


def redirects_query(
    db: Session, *, company_id: UUID, q: str | None = None, sort: str | None = None
):
    query = db.query(WebRedirect).filter(WebRedirect.company_id == company_id)
    search = ilike_any(q, WebRedirect.from_path, WebRedirect.to_path)
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query,
        sort,
        REDIRECT_SORT_COLUMNS,
        default=WebRedirect.created_at.desc(),
        tiebreak=WebRedirect.id,
    )


def to_out(row: WebRedirect) -> RedirectOut:
    return RedirectOut(
        id=row.id,
        from_path=row.from_path,
        to_path=row.to_path,
        is_automatic=row.is_automatic,
        created_at=row.created_at,
    )


def _get(db: Session, redirect_id: UUID, company_id: UUID) -> WebRedirect:
    row = (
        db.query(WebRedirect)
        .filter(WebRedirect.id == redirect_id, WebRedirect.company_id == company_id)
        .first()
    )
    if row is None:
        raise not_found("Redirect")
    return row


def _check(
    db: Session, company_id: UUID, data: RedirectIn, exclude_id: UUID | None
) -> None:
    holder = find(db, company_id, data.from_path)
    if holder is not None and holder.id != exclude_id:
        raise field_error(
            "from_path",
            f"{data.from_path} already redirects to {holder.to_path}.",
        )
    # A → B while B → A would send a visitor round in circles.
    back = find(db, company_id, data.to_path)
    if back is not None and back.id != exclude_id and back.to_path == data.from_path:
        raise field_error(
            "to_path",
            f"{data.to_path} already redirects to {data.from_path}, so the two "
            "would send visitors round in a circle.",
        )
    # The same through any number of steps: follow the chain from the new
    # address and refuse if it comes back to where it started.
    seen = {data.from_path}
    step = back
    while step is not None and step.id != exclude_id:
        if step.to_path in seen:
            raise field_error(
                "to_path",
                f"{data.to_path} leads back to {data.from_path} through other "
                "redirects, which would send visitors round in a circle.",
            )
        seen.add(step.to_path)
        step = find(db, company_id, step.to_path)


def create_redirect(db: Session, data: RedirectIn, *, company_id: UUID) -> RedirectOut:
    _check(db, company_id, data, None)
    row = WebRedirect(
        company_id=company_id,
        from_path=data.from_path,
        to_path=data.to_path,
        is_automatic=False,
    )
    db.add(row)
    safe_flush(db)
    site_note(db, company_id, f"Redirect added: {row.from_path} → {row.to_path}.")
    db.refresh(row)
    return to_out(row)


def update_redirect(
    db: Session, redirect_id: UUID, data: RedirectIn, *, company_id: UUID
) -> RedirectOut:
    row = _get(db, redirect_id, company_id)
    _check(db, company_id, data, row.id)
    before = f"{row.from_path} → {row.to_path}"
    row.from_path = data.from_path
    row.to_path = data.to_path
    row.is_automatic = False
    after = f"{row.from_path} → {row.to_path}"
    if after != before:
        site_note(db, company_id, f"Redirect changed: {before} is now {after}.")
    else:
        safe_commit(db)
    db.refresh(row)
    return to_out(row)


def delete_redirect(db: Session, redirect_id: UUID, *, company_id: UUID) -> None:
    row = _get(db, redirect_id, company_id)
    body = f"Redirect deleted: {row.from_path} → {row.to_path}."
    db.delete(row)
    site_note(db, company_id, body)


def bulk_delete_redirects(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    rows = (
        db.query(WebRedirect)
        .filter(WebRedirect.company_id == company_id, WebRedirect.id.in_(ids))
        .all()
    )
    gone = [f"{row.from_path} → {row.to_path}" for row in rows]
    for row in rows:
        db.delete(row)
    if gone:
        site_note(db, company_id, many_text("Redirects deleted", gone))
    else:
        safe_commit(db)
    return BulkDeleteResult(deleted=len(rows))
