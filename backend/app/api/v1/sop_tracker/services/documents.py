from datetime import UTC, date, datetime, tzinfo
from uuid import UUID

from dateutil.relativedelta import relativedelta
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.orm import Session, joinedload

from api.v1.sequences import services as sequences_services
from api.v1.users.models import User
from core.db import safe_commit
from core.search import ilike_any
from core.validators import company_zone

from ..filters import (
    CustomFilterCondition,
    CustomFilterField,
    CustomFilterOperator,
    CustomFilterPayload,
    DocumentFilter,
    DocumentSortField,
    ReviewStatus,
)
from ..models import (
    SOP_VERSION_STATE_LABELS,
    Document,
    DocumentArchiveAction,
    DocumentArchiveHistory,
    DocumentType,
    SopVersion,
    SopVersionState,
)
from ..schemas import DocumentCreate, DocumentUpdate
from .email import (
    send_document_archived_email,
    send_document_unarchive_approved_email,
    send_document_unarchive_rejected_email,
    send_document_unarchive_requested_email,
)
from .rights import caller_sop_rights, is_sop_administrator
from .sop_chatter import sop_record, user_display_name
from .title_case import title_case_for_company

_SORT_MAP = {
    DocumentSortField.name_asc: Document.name.asc(),
    DocumentSortField.name_desc: Document.name.desc(),
    DocumentSortField.created_at_asc: Document.created_at.asc(),
    DocumentSortField.created_at_desc: Document.created_at.desc(),
    DocumentSortField.code_asc: (
        DocumentType.code_prefix.asc(),
        Document.type_count.asc(),
    ),
}


def compute_document_code(
    document: Document, type_: DocumentType, latest_approved_rev: int = 0
) -> str:
    """Single source of truth for the document `code` string.

    Sprint 2 always passes latest_approved_rev=0. Sprint 3 will look up the latest
    approved SopVersion.rev_number and pass it here.
    """
    return f"{type_.code_prefix}:{document.type_count:03d}:{latest_approved_rev:02d}"


def _zero_pad(value, width: int):
    """SQL twin of ``f"{value:0{width}d}"`` — pads, never truncates (bare
    ``lpad`` cuts a longer value down to ``width``)."""
    text = cast(value, String)
    return func.lpad(text, func.greatest(func.length(text), width), "0")


def _document_code_sql():
    """SQL twin of ``compute_document_code`` for a query joined to
    DocumentType, so a search for "KG:041" or "KG:041:01" matches the code the
    user sees rather than only its prefix or number on their own."""
    latest_rev = (
        select(func.max(SopVersion.rev_number))
        .where(
            SopVersion.document_id == Document.id,
            SopVersion.state == SopVersionState.approved,
        )
        .correlate(Document)
        .scalar_subquery()
    )
    return (
        DocumentType.code_prefix
        + ":"
        + _zero_pad(Document.type_count, 3)
        + ":"
        + _zero_pad(func.coalesce(latest_rev, 0), 2)
    )


def recompute_all_codes(db: Session, *, company_id: UUID) -> dict:
    """Port of Odoo's reset_doc_code + reset_type_count.

    For every DocumentType in the tenant, walk its **active** documents in
    created_at ASC order, re-stamp type_count = 1..N, and set the type's
    last_type_count = N. Inactive documents keep their existing type_count
    (codes are permanently stamped, even on archived rows).

    Idempotent — running twice produces the same result.

    Returns a small audit dict: {"types_processed": int, "documents_renumbered": int}.
    """
    types_processed = 0
    docs_renumbered = 0

    types_ = db.query(DocumentType).filter(DocumentType.company_id == company_id).all()
    for type_row in types_:
        types_processed += 1
        docs = (
            db.query(Document)
            .filter(
                Document.type_id == type_row.id,
                Document.company_id == company_id,
                Document.active.is_(True),
            )
            .order_by(Document.created_at.asc())
            .all()
        )
        for seq, doc in enumerate(docs, start=1):
            if doc.type_count != seq:
                doc.type_count = seq
                docs_renumbered += 1
        sequences_services.set_number_next(db, type_row.sequence, len(docs) + 1)
        # Keep the legacy mirror in step with the Sequence. Numbering moved onto
        # the Sequence (migration 4c5d6e7f8a9b) but `last_type_count` is still
        # read — by the API response and by this function's own docstring — so
        # leaving it behind reported 0 no matter how many documents existed.
        type_row.last_type_count = len(docs)

    safe_commit(db)
    return {"types_processed": types_processed, "documents_renumbered": docs_renumbered}


def _validate_owner_in_tenant(db: Session, user_id: UUID, company_id: UUID) -> None:
    user = (
        db.query(User).filter(User.id == user_id, User.company_id == company_id).first()
    )
    if not user:
        raise HTTPException(
            status_code=422,
            detail="Owner user not found in this tenant",
        )


def _require_admin_for_sequence(db: Session, *, user_id: UUID) -> None:
    """Display order is the SOP administrator's call (the Document Admin tier,
    Odoo's SOP Administrator), not only a platform admin's — validation
    TS3-16 runs it as the SOP administrator."""
    if not is_sop_administrator(db, user_id):
        raise HTTPException(
            status_code=403,
            detail="Only SOP administrators can set a document's display order",
        )


def _require_admin_for_owner_change(db: Session, *, user_id: UUID) -> None:
    """Reassigning a document's owner is the SOP administrator's call (the
    Document Admin tier, or a platform admin). Every Document User may save a
    document, so without this any of them could take over somebody else's SOP
    (validation TS3-14)."""
    if not is_sop_administrator(db, user_id):
        raise HTTPException(
            status_code=403,
            detail="Only SOP administrators can change a document's owner",
        )


def create_document(
    db: Session,
    *,
    payload: DocumentCreate,
    current_user_id: UUID,
    company_id: UUID,
) -> Document:
    # SELECT ... FOR UPDATE serialises concurrent inserts against the same type.
    type_row = (
        db.query(DocumentType)
        .filter(
            DocumentType.id == payload.type_id,
            DocumentType.company_id == company_id,
        )
        .with_for_update()
        .one_or_none()
    )
    if not type_row:
        raise HTTPException(
            status_code=422,
            detail="Document type not found in this tenant",
        )

    owner_id = payload.owner_id or current_user_id
    if owner_id != current_user_id:
        _require_admin_for_owner_change(db, user_id=current_user_id)
    _validate_owner_in_tenant(db, owner_id, company_id)

    if payload.sequence is not None:
        _require_admin_for_sequence(db, user_id=current_user_id)

    draw = sequences_services.next_by_id(
        db, type_row.sequence_id, company_id=company_id
    )
    type_count_number = draw.number
    # Mirror the draw onto the type (see recompute_all_codes for why).
    type_row.last_type_count = type_count_number

    normalised_name = title_case_for_company(db, payload.name, company_id)

    doc = Document(
        company_id=company_id,
        name=normalised_name,
        type_id=type_row.id,
        owner_id=owner_id,
        type_count=type_count_number,
    )
    if payload.sequence is not None:
        doc.sequence = payload.sequence
    db.add(doc)
    safe_commit(db)
    db.refresh(doc)
    return doc


def _get_document_row(db: Session, *, document_id: UUID, company_id: UUID) -> Document:
    """Internal helper: fetch a Document by id+tenant or raise 404. Returns just the row."""
    doc = (
        db.query(Document)
        .options(joinedload(Document.type))  # eager-load via relationship — see step 3
        .filter(
            Document.id == document_id,
            Document.company_id == company_id,
        )
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc


def _latest_approved_subquery():
    """Return a correlated scalar-style helper.

    Use as: result.options(...) and then post-process. SQLAlchemy 2.x has
    multiple equivalent ways; the simplest is to fetch (document_id, id,
    rev_number) for the latest-approved-per-document in one query, then
    map by document_id in Python.
    """
    row_number = (
        func.row_number()
        .over(
            partition_by=SopVersion.document_id,
            order_by=SopVersion.rev_number.desc(),
        )
        .label("rn")
    )
    return (
        select(
            SopVersion.document_id.label("doc_id"),
            SopVersion.id.label("version_id"),
            SopVersion.rev_number.label("rev_number"),
            SopVersion.date_effective.label("date_effective"),
            row_number,
        ).where(SopVersion.state == SopVersionState.approved)
    ).subquery()


# SOP review cycle (Odoo parity): due 2 years after the effective date; the
# review window — and the "due soon" status — opens 3 months before that.
REVIEW_CYCLE_YEARS = 2
REVIEW_WINDOW_MONTHS = 3


def review_status_for(
    date_effective, today: date, tz: tzinfo | None = None
) -> tuple[date | None, int | None, ReviewStatus]:
    """Classify a latest-approved version's review timing from its effective
    date. Returns (review_due_date, days_until_due, status). With no effective
    date, returns (None, None, no_review_date).

    The review is due 2 years after the effective date (Odoo's
    `effective + relativedelta(years=2)`); it is overdue only once that date
    has passed. The review window opens 3 months before the due date, and
    from then on the document is "due soon". The 3 months is the early
    warning only — it is never subtracted from the due date itself.

    `tz` is the company's time zone: a timestamp's calendar day there is the
    effective date every screen prints, so the cycle counts from that day."""
    if date_effective is None:
        return None, None, ReviewStatus.no_review_date
    if isinstance(date_effective, datetime):
        if tz is not None and date_effective.tzinfo is not None:
            date_effective = date_effective.astimezone(tz)
        eff_date = date_effective.date()
    else:
        eff_date = date_effective
    due = eff_date + relativedelta(years=REVIEW_CYCLE_YEARS)
    days = (due - today).days
    if days < 0:
        status = ReviewStatus.overdue
    elif today >= due - relativedelta(months=REVIEW_WINDOW_MONTHS):
        status = ReviewStatus.due_soon
    else:
        status = ReviewStatus.current
    return due, days, status


def fetch_review_status_map(
    db: Session, *, document_ids: list[UUID], today: date | None = None
) -> dict[UUID, ReviewStatus]:
    """Return {document_id: ReviewStatus} for the given docs, derived from each
    document's latest approved version's effective date. Docs with no approved
    version (or no effective date) map to ReviewStatus.no_review_date."""
    if not document_ids:
        return {}
    company_id = (
        db.query(Document.company_id).filter(Document.id == document_ids[0]).scalar()
    )
    zone = company_zone(db, company_id) if company_id else UTC
    today = today or datetime.now(zone).date()
    sub = _latest_approved_subquery()
    rows = (
        db.query(sub.c.doc_id, sub.c.date_effective)
        .filter(sub.c.rn == 1, sub.c.doc_id.in_(document_ids))
        .all()
    )
    eff_by_doc = {row.doc_id: row.date_effective for row in rows}
    return {
        doc_id: review_status_for(eff_by_doc.get(doc_id), today, zone)[2]
        for doc_id in document_ids
    }


def fetch_effective_date_map(
    db: Session, *, document_ids: list[UUID]
) -> dict[UUID, date | None]:
    """Return {document_id: date_effective} from each document's latest
    approved version. Docs with no approved version (or no effective date)
    map to None. Used by the custom-filter builder's "Effective Date" field."""
    if not document_ids:
        return {}
    sub = _latest_approved_subquery()
    rows = (
        db.query(sub.c.doc_id, sub.c.date_effective)
        .filter(sub.c.rn == 1, sub.c.doc_id.in_(document_ids))
        .all()
    )
    eff_by_doc = {row.doc_id: row.date_effective for row in rows}
    return {doc_id: eff_by_doc.get(doc_id) for doc_id in document_ids}


def fetch_latest_approved_map(
    db: Session, *, document_ids: list[UUID]
) -> dict[UUID, tuple[UUID, int]]:
    """Return {document_id: (latest_approved_version_id, rev_number)} for the given doc ids.

    Returns an empty dict if no approved versions exist.
    """
    if not document_ids:
        return {}
    sub = _latest_approved_subquery()
    rows = (
        db.query(sub.c.doc_id, sub.c.version_id, sub.c.rev_number)
        .filter(sub.c.rn == 1, sub.c.doc_id.in_(document_ids))
        .all()
    )
    return {row.doc_id: (row.version_id, row.rev_number) for row in rows}


# Row-level document visibility.
#
# Driven by the caller's VERBS, not by their group names. It used to match on
# the exact group-name set (`groups == {"Document Reader External"}`), which
# broke the moment a scoped reader was also given an add-on group such as
# Reading Admin: the set matched no branch and they fell through to
# fail-closed, seeing nothing. Verbs union cleanly across groups, so add-ons
# compose without touching this rule.
#
# Fail-closed: a caller holding none of the three read verbs sees nothing.
#
# This is ROLE SCOPE and nothing else. A Reading used to grant its document here
# as a last resort, so an assignment could never be undischargeable — but that
# outlived the role it was made under: a reader moved from external to internal
# kept reading the external-facing documents they had been assigned, and the
# reverse. Access now follows the CURRENT role, and readings that fall out of
# scope are withdrawn instead (see services/reading_scope.py), so nothing
# unreadable is ever listed.
#
# It must stay free of any reading lookup, or the reconciliation goes circular:
# a reading would justify the visibility that justifies the reading.
def doc_in_role_scope(db: Session, *, doc: Document, user_id: UUID) -> bool:
    """Can this user see this document under their current role?

    Platform admins (is_admin=True) bypass all row rules. A document with no
    type is invisible to both scoped readers — neither `is_internal is True`
    nor `is_internal is False` holds for it — which is the pre-existing
    behaviour, kept deliberately.
    """
    current_user_id = user_id
    from api.v1.users.models import User

    user = db.query(User).filter(User.id == current_user_id).first()
    if user and user.is_admin:
        return True

    rights = caller_sop_rights(db, current_user_id)

    # Broad reader — the whole tenant corpus.
    if "read" in rights:
        return True

    is_internal = doc.type.is_internal if doc.type else None

    # Scoped: internal reader sees every internal-type doc.
    if "read_internal_only" in rights and is_internal is True:
        return True

    # Scoped: external reader sees external-type docs they were invited to.
    if "read_external" in rights and is_internal is False:
        from ..models import sop_document_external_users

        invited = (
            db.query(sop_document_external_users.c.user_id)
            .filter(
                sop_document_external_users.c.document_id == doc.id,
                sop_document_external_users.c.user_id == current_user_id,
            )
            .first()
            is not None
        )
        if invited:
            return True

    return False


def _doc_visible_to_caller(
    db: Session, *, doc: Document, current_user_id: UUID
) -> bool:
    """Kept as the name the read paths call. Visibility IS role scope now."""
    return doc_in_role_scope(db, doc=doc, user_id=current_user_id)


def assert_document_readable(
    db: Session,
    *,
    document_id: UUID,
    current_user_id: UUID,
    detail: str = "Document not found",
) -> None:
    """Raise 404 unless the caller may see this document.

    The entry point for scoping records that HANG OFF a document — versions,
    procedures, signatures. Those used to be tenant-scoped only, so any verb on
    the module read every version in the tenant; that is why the scoped readers
    could never be given version access and therefore could never open a PDF.

    404 rather than 403 on purpose, matching get_document: a document you may
    not see should not be distinguishable from one that does not exist.
    """
    doc = (
        db.query(Document)
        .options(joinedload(Document.type))
        .filter(Document.id == document_id)
        .first()
    )
    if doc is None or not _doc_visible_to_caller(
        db, doc=doc, current_user_id=current_user_id
    ):
        raise HTTPException(status_code=404, detail=detail)


def document_visible_to_user(db: Session, *, document_id: UUID, user_id: UUID) -> bool:
    """Non-raising twin of assert_document_readable.

    For callers that need a boolean rather than a 404 — chatter's per-record
    visibility hook, which has to answer "may this person see the thread on this
    record" without owning the HTTP response.
    """
    doc = (
        db.query(Document)
        .options(joinedload(Document.type))
        .filter(Document.id == document_id)
        .first()
    )
    if doc is None:
        return False
    return _doc_visible_to_caller(db, doc=doc, current_user_id=user_id)


def parse_custom_filter_payload(raw: str | None) -> CustomFilterPayload | None:
    """Parse the JSON-encoded `custom_filter` query param. Returns None for a
    blank/absent value; raises 422 for malformed JSON or an invalid shape."""
    if not raw:
        return None
    try:
        return CustomFilterPayload.model_validate_json(raw)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=422, detail=f"Invalid custom_filter: {exc}"
        ) from exc


def _custom_filter_field_value(
    doc: Document,
    field: CustomFilterField,
    review_map: dict[UUID, ReviewStatus],
    effective_date_map: dict[UUID, date | None],
):
    if field == CustomFilterField.name:
        return doc.name
    if field == CustomFilterField.type_id:
        return str(doc.type_id)
    if field == CustomFilterField.owner_id:
        return str(doc.owner_id)
    if field == CustomFilterField.review_status:
        status = review_map.get(doc.id)
        return status.value if status else None
    if field == CustomFilterField.active:
        return doc.active
    if field == CustomFilterField.created_at:
        return doc.created_at.date() if doc.created_at else None
    if field == CustomFilterField.effective_date:
        return effective_date_map.get(doc.id)
    return None


def _evaluate_custom_condition(
    doc: Document,
    condition: CustomFilterCondition,
    review_map: dict[UUID, ReviewStatus],
    effective_date_map: dict[UUID, date | None],
) -> bool:
    value = _custom_filter_field_value(
        doc, condition.field, review_map, effective_date_map
    )
    op = condition.operator

    if op == CustomFilterOperator.is_empty:
        return value is None or value == ""
    if op == CustomFilterOperator.is_not_empty:
        return value is not None and value != ""

    target = condition.value

    if op in (CustomFilterOperator.contains, CustomFilterOperator.not_contains):
        haystack = (value or "").lower() if isinstance(value, str) else ""
        needle = (target or "").lower()
        matched = needle in haystack
        return matched if op == CustomFilterOperator.contains else not matched

    if op in (CustomFilterOperator.before, CustomFilterOperator.after):
        if value is None or not target:
            return False
        try:
            target_date = date.fromisoformat(target)
        except ValueError:
            return False
        if op == CustomFilterOperator.before:
            return value < target_date
        return value > target_date

    if op in (CustomFilterOperator.equals, CustomFilterOperator.not_equals):
        # Normalise both sides to lowercase strings so bool/UUID/enum values
        # on the field side compare cleanly against the raw string a filter
        # UI would send (e.g. "true", a UUID string, a ReviewStatus value).
        if isinstance(value, bool):
            value_str: str | None = "true" if value else "false"
        else:
            value_str = str(value) if value is not None else None
        value_str = value_str.lower() if value_str is not None else None
        target_str = target.lower() if target is not None else None
        matched = value_str == target_str
        return matched if op == CustomFilterOperator.equals else not matched

    return False


def apply_custom_filter(
    docs: list[Document],
    *,
    review_map: dict[UUID, ReviewStatus],
    effective_date_map: dict[UUID, date | None],
    payload: CustomFilterPayload,
) -> list[Document]:
    if not payload.conditions:
        return docs
    combine = all if payload.combinator == "and" else any
    return [
        doc
        for doc in docs
        if combine(
            _evaluate_custom_condition(doc, c, review_map, effective_date_map)
            for c in payload.conditions
        )
    ]


def get_document(
    db: Session,
    *,
    document_id: UUID,
    company_id: UUID,
    current_user_id: UUID | None = None,
) -> tuple[Document, tuple[UUID, int] | None]:
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)

    if current_user_id is not None and not _doc_visible_to_caller(
        db, doc=doc, current_user_id=current_user_id
    ):
        raise HTTPException(status_code=404, detail="Document not found")

    latest = fetch_latest_approved_map(db, document_ids=[doc.id]).get(doc.id)
    return doc, latest


def list_documents(
    db: Session,
    *,
    company_id: UUID,
    filter: DocumentFilter | None = None,
    current_user_id: UUID | None = None,
) -> tuple[list[Document], dict[UUID, tuple[UUID, int]], dict[UUID, ReviewStatus]]:
    filter = filter or DocumentFilter()
    q = (
        db.query(Document)
        .join(DocumentType, Document.type_id == DocumentType.id)
        .join(User, Document.owner_id == User.id)
        .options(joinedload(Document.type))
        .filter(Document.company_id == company_id)
    )

    # Active default behaviour: no param → active-only; explicit False → inactive-only.
    if filter.active is None:
        q = q.filter(Document.active.is_(True))
    else:
        q = q.filter(Document.active.is_(filter.active))

    if filter.type_id is not None:
        q = q.filter(Document.type_id == filter.type_id)
    if filter.owner_id is not None:
        q = q.filter(Document.owner_id == filter.owner_id)
    if filter.is_internal is not None:
        q = q.filter(DocumentType.is_internal.is_(filter.is_internal))

    search = ilike_any(
        filter.q, Document.name, DocumentType.name, User.email, _document_code_sql()
    )
    if search is not None:
        q = q.filter(search)

    # Row-level scoping — the query-side twin of _doc_visible_to_caller, and it
    # has to stay in step with it. Verb-driven, fail-closed: a caller with none
    # of the three read verbs sees zero rows. The two scoped predicates are
    # OR-ed, so holding both reader groups yields the union rather than
    # matching neither. Platform admins (is_admin=True) bypass all row rules.
    if current_user_id is not None:
        from api.v1.users.models import User as _User

        _user = db.query(_User).filter(_User.id == current_user_id).first()
        if _user and _user.is_admin:
            pass  # platform admin — no narrowing
        else:
            rights = caller_sop_rights(db, current_user_id)
            if "read" in rights:
                pass  # broad reader — no narrowing
            else:
                from ..models import sop_document_external_users

                scopes = []
                if "read_internal_only" in rights:
                    scopes.append(DocumentType.is_internal.is_(True))
                if "read_external" in rights:
                    scopes.append(
                        and_(
                            DocumentType.is_internal.is_(False),
                            Document.id.in_(
                                db.query(
                                    sop_document_external_users.c.document_id
                                ).filter(
                                    sop_document_external_users.c.user_id
                                    == current_user_id
                                )
                            ),
                        )
                    )
                # No read verb at all → see nothing (fail-closed). The
                # assigned-readings clause that used to sit here came out with
                # the reading grant in doc_in_role_scope: the board and the
                # detail page have to answer the same question, and that
                # question is now "is this in your role's scope".
                q = q.filter(or_(*scopes)) if scopes else q.filter(False)

    sort_clause = _SORT_MAP[filter.sort]
    if isinstance(sort_clause, tuple):
        q = q.order_by(*sort_clause)
    else:
        q = q.order_by(sort_clause)

    docs = q.all()
    doc_ids = [d.id for d in docs]
    latest_map = fetch_latest_approved_map(db, document_ids=doc_ids)
    review_map = fetch_review_status_map(db, document_ids=doc_ids)

    # review_status is derived from the latest-approved effective date (not a
    # column), so filter in Python over the materialised page.
    if filter.review_status is not None:
        docs = [d for d in docs if review_map.get(d.id) == filter.review_status]

    custom_filter = parse_custom_filter_payload(filter.custom_filter)
    if custom_filter is not None and custom_filter.conditions:
        effective_date_map = fetch_effective_date_map(db, document_ids=doc_ids)
        docs = apply_custom_filter(
            docs,
            review_map=review_map,
            effective_date_map=effective_date_map,
            payload=custom_filter,
        )

    return docs, latest_map, review_map


def _assert_no_in_flight_versions(db: Session, doc: Document) -> None:
    """Refuse to archive a document with unfinished version work — that would
    orphan the workflow (draft / inqueue / rejected / edit all count)."""
    in_flight = (
        db.query(SopVersion)
        .filter(
            SopVersion.document_id == doc.id,
            SopVersion.state.in_(
                (
                    SopVersionState.draft,
                    SopVersionState.inqueue,
                    SopVersionState.rejected,
                    SopVersionState.edit,
                )
            ),
        )
        .count()
    )
    if in_flight > 0:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot deactivate document: {in_flight} version(s) are still "
                f"in flight (draft / inqueue / rejected / edit). Resolve them first."
            ),
        )


def _deciders_for(db: Session, *, doc: Document, company_id: UUID) -> list[UUID]:
    """Owner plus every holder of `approve`. Mirrors the guard below, so the
    people told about a decision are exactly the people who can make it."""
    from .rights import users_with_sop_right

    recipients: list[UUID] = []
    if doc.owner_id is not None:
        recipients.append(doc.owner_id)
    for user_id in users_with_sop_right(db, company_id=company_id, right="approve"):
        if user_id not in recipients:
            recipients.append(user_id)
    return recipients


def _require_doc_owner_or_admin(
    db: Session,
    *,
    doc: Document,
    current_user_id: UUID,
    action: str,
    allow_approvers: bool = True,
) -> None:
    """Owner-based governance guard, same rule as version approve/reject: the
    document owner (or a platform admin) may decide an unarchive request —
    unconditionally, even if the requester is also the owner.

    Holders of the ``approve`` verb (the SOP Approver add-on) may decide it too:
    an unarchive request is an approval, and both call sites here are approvals.
    """
    user = db.query(User).filter(User.id == current_user_id).first()
    if (user is not None and user.is_admin) or doc.owner_id == current_user_id:
        return
    if allow_approvers:
        from .rights import has_sop_right

        if has_sop_right(db, current_user_id, "approve"):
            return
    raise HTTPException(
        status_code=403,
        detail=f"Only the document owner or a SOP Approver may {action}"
        if allow_approvers
        else f"Only the document owner may {action}",
    )


def archive_document(
    db: Session,
    *,
    document_id: UUID,
    reason: str,
    current_user_id: UUID,
    company_id: UUID,
) -> Document:
    """Archive a document with a mandatory reason: 409s on in-flight versions,
    records the event in the archive history, notifies + emails the owner."""
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    _assert_no_in_flight_versions(db, doc)

    doc.active = False

    db.add(
        DocumentArchiveHistory(
            company_id=company_id,
            document_id=doc.id,
            action=DocumentArchiveAction.archived,
            reason=reason,
            actor_id=current_user_id,
        )
    )

    sop_record(
        db,
        res_model="sop_documents",
        res_id=doc.id,
        company_id=company_id,
        subject=f"Document archived: {doc.name}",
        body=reason,
        mention=[doc.owner_id],
        author_id=current_user_id,
    )
    send_document_archived_email(db, doc=doc, reason=reason, actor_id=current_user_id)

    safe_commit(db)
    db.refresh(doc)
    return doc


def request_unarchive_document(
    db: Session,
    *,
    document_id: UUID,
    reason: str,
    current_user_id: UUID,
    company_id: UUID,
) -> Document:
    """File a request to unarchive — does NOT activate the document. It sits
    as `pending_unarchive` until the owner (or an admin) approves or rejects
    it via approve_unarchive_document / reject_unarchive_document."""
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    if doc.active:
        raise HTTPException(status_code=409, detail="Document is already active")
    if doc.pending_unarchive:
        raise HTTPException(
            status_code=409,
            detail="An unarchive request is already pending approval for this document",
        )

    doc.pending_unarchive = True
    doc.pending_unarchive_reason = reason
    doc.pending_unarchive_requested_by_id = current_user_id
    doc.pending_unarchive_requested_at = datetime.now(UTC)
    # A fresh request supersedes any stale "your last request was rejected" banner.
    doc.last_unarchive_rejection_reason = None

    db.add(
        DocumentArchiveHistory(
            company_id=company_id,
            document_id=doc.id,
            action=DocumentArchiveAction.unarchive_requested,
            reason=reason,
            actor_id=current_user_id,
        )
    )

    sop_record(
        db,
        res_model="sop_documents",
        res_id=doc.id,
        company_id=company_id,
        subject=f"Unarchive requested: {doc.name}",
        body=reason,
        # Owner plus every approver — the same set _require_doc_owner_or_admin
        # lets decide it. Email still goes to the owner only.
        mention=_deciders_for(db, doc=doc, company_id=company_id),
        author_id=current_user_id,
    )
    send_document_unarchive_requested_email(
        db, doc=doc, reason=reason, actor_id=current_user_id
    )

    safe_commit(db)
    db.refresh(doc)
    return doc


def approve_unarchive_document(
    db: Session, *, document_id: UUID, current_user_id: UUID, company_id: UUID
) -> Document:
    """Owner (or admin) approves a pending unarchive request: activates the
    document and notifies + emails whoever originally requested it."""
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    if not doc.pending_unarchive:
        raise HTTPException(
            status_code=409, detail="No pending unarchive request for this document"
        )
    _require_doc_owner_or_admin(
        db,
        doc=doc,
        current_user_id=current_user_id,
        action="approve an unarchive request",
    )

    requester_id = doc.pending_unarchive_requested_by_id
    doc.active = True
    doc.pending_unarchive = False
    doc.pending_unarchive_reason = None
    doc.pending_unarchive_requested_by_id = None
    doc.pending_unarchive_requested_at = None
    doc.last_unarchive_rejection_reason = None

    db.add(
        DocumentArchiveHistory(
            company_id=company_id,
            document_id=doc.id,
            action=DocumentArchiveAction.unarchive_approved,
            reason=None,
            actor_id=current_user_id,
        )
    )

    if requester_id:
        sop_record(
            db,
            res_model="sop_documents",
            res_id=doc.id,
            company_id=company_id,
            subject=f"Unarchive approved: {doc.name}",
            mention=[requester_id],
            author_id=current_user_id,
        )
        send_document_unarchive_approved_email(
            db, doc=doc, requester_id=requester_id, actor_id=current_user_id
        )

    safe_commit(db)
    db.refresh(doc)
    return doc


def reject_unarchive_document(
    db: Session,
    *,
    document_id: UUID,
    reason: str,
    current_user_id: UUID,
    company_id: UUID,
) -> Document:
    """Owner (or admin) rejects a pending unarchive request: the document
    stays archived, and the requester is notified + emailed with the reason."""
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    if not doc.pending_unarchive:
        raise HTTPException(
            status_code=409, detail="No pending unarchive request for this document"
        )
    _require_doc_owner_or_admin(
        db,
        doc=doc,
        current_user_id=current_user_id,
        action="reject an unarchive request",
    )

    requester_id = doc.pending_unarchive_requested_by_id
    doc.pending_unarchive = False
    doc.pending_unarchive_reason = None
    doc.pending_unarchive_requested_by_id = None
    doc.pending_unarchive_requested_at = None
    doc.last_unarchive_rejection_reason = reason
    # doc.active stays False — rejecting keeps the document archived.

    db.add(
        DocumentArchiveHistory(
            company_id=company_id,
            document_id=doc.id,
            action=DocumentArchiveAction.unarchive_rejected,
            reason=reason,
            actor_id=current_user_id,
        )
    )

    if requester_id:
        sop_record(
            db,
            res_model="sop_documents",
            res_id=doc.id,
            company_id=company_id,
            subject=f"Unarchive request rejected: {doc.name}",
            body=reason,
            mention=[requester_id],
            author_id=current_user_id,
        )
        send_document_unarchive_rejected_email(
            db,
            doc=doc,
            requester_id=requester_id,
            reason=reason,
            actor_id=current_user_id,
        )

    safe_commit(db)
    db.refresh(doc)
    return doc


def list_document_archive_history(
    db: Session, *, document_id: UUID, company_id: UUID
) -> list[DocumentArchiveHistory]:
    _get_document_row(
        db, document_id=document_id, company_id=company_id
    )  # 404 / tenant guard
    return (
        db.query(DocumentArchiveHistory)
        .filter(
            DocumentArchiveHistory.document_id == document_id,
            DocumentArchiveHistory.company_id == company_id,
        )
        .order_by(DocumentArchiveHistory.created_at.desc())
        .all()
    )


def update_document(
    db: Session,
    *,
    document_id: UUID,
    payload: DocumentUpdate,
    company_id: UUID,
    current_user_id: UUID,
) -> Document:
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    data = payload.model_dump(exclude_unset=True)

    previous_owner_id = doc.owner_id
    owner_changed = "owner_id" in data and data["owner_id"] != doc.owner_id

    if owner_changed:
        _require_admin_for_owner_change(db, user_id=current_user_id)
        _validate_owner_in_tenant(db, data["owner_id"], company_id)

    if "sequence" in data:
        _require_admin_for_sequence(db, user_id=current_user_id)

    if "name" in data:
        data["name"] = title_case_for_company(db, data["name"], company_id)

    for field, value in data.items():
        setattr(doc, field, value)

    # Notify BEFORE the commit: post_message commits internally, so the owner
    # change and its notification persist atomically (the versions.py pattern).
    # Posting after our own safe_commit would leave a committed transfer whose
    # notification is lost if the post fails — and a retry would see
    # owner_changed=False and never re-send it.
    if owner_changed:
        previous_owner = db.query(User).filter(User.id == previous_owner_id).first()
        previous_name = user_display_name(previous_owner, fallback="the previous owner")
        new_owner = db.query(User).filter(User.id == doc.owner_id).first()
        new_name = user_display_name(new_owner, fallback="the new owner")
        sop_record(
            db,
            res_model="sop_documents",
            res_id=doc.id,
            company_id=company_id,
            subject=f"Document ownership transferred: {doc.name}",
            body=f"Document '{doc.name}' owner changed from {previous_name} to {new_name}.",
            mention=[doc.owner_id],
            # Authored by the transferring user; if they transfer the document
            # to themselves, chatter's author exclusion skips the (redundant)
            # self-notification.
            author_id=current_user_id,
        )

    safe_commit(db)
    db.refresh(doc)
    return doc


def deactivate_document(db: Session, *, document_id: UUID, company_id: UUID) -> None:
    """Soft-delete: set active=False. Idempotent (deactivating already-inactive is a no-op).

    Backs DELETE /documents/{id} only (the stronger `delete` permission) — the
    `archive` permission's endpoint uses archive_document() instead, which
    requires a reason and records it in the archive history.

    Sprint 5 will extend this to also deactivate associated reading rows once the
    Reading model exists.
    """
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    _assert_no_in_flight_versions(db, doc)
    doc.active = False
    safe_commit(db)


def reset_document_revision_count(
    db: Session, *, document_id: UUID, company_id: UUID, current_user_id: UUID
) -> Document:
    """Zero out revision_count/rev_number and clear reason_for_change on every
    version of this document (ported from the legacy Odoo `reset_revision`
    admin action). Irreversible — the caller confirms with the user first, and
    the document's Audit Trail records the numbers it replaced."""
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    versions = (
        db.query(SopVersion)
        .filter(SopVersion.document_id == doc.id, SopVersion.company_id == company_id)
        .order_by(SopVersion.rev_number, SopVersion.created_at)
        .all()
    )
    previous = ", ".join(
        f"Rev {v.rev_number} ({SOP_VERSION_STATE_LABELS[v.state]}, "
        f"revision count {v.revision_count})"
        for v in versions
    )
    for version in versions:
        version.revision_count = 0
        version.rev_number = 0
        version.reason_for_change = None
    sop_record(
        db,
        res_model="sop_documents",
        res_id=doc.id,
        company_id=company_id,
        subject=f"Revision count reset: {doc.name}",
        body=(
            f"Every version's revision number and count set to 0 and its reason "
            f"for change cleared. Before: {previous or 'no versions'}."
        ),
        author_id=current_user_id,
    )
    safe_commit(db)
    return doc


def _user_reaches_doc_via_reading_group(
    db: Session, *, user_id: UUID, document_id: UUID
) -> bool:
    """Is this user already assigned to read this document as an employee?

    Guards the removal path: someone can be both an invited external reviewer
    and a reading-group member, and withdrawing the invitation must not cancel
    the obligation they hold through the group.
    """
    from api.v1.hr.models import Employee

    from ..models import sop_reading_group_documents, sop_reading_group_employees

    return (
        db.query(sop_reading_group_employees.c.reading_group_id)
        .join(Employee, Employee.id == sop_reading_group_employees.c.employee_id)
        .filter(
            Employee.user_id == user_id,
            sop_reading_group_employees.c.reading_group_id.in_(
                db.query(sop_reading_group_documents.c.reading_group_id).filter(
                    sop_reading_group_documents.c.document_id == document_id
                )
            ),
        )
        .first()
        is not None
    )


def _sync_external_reader_readings(
    db: Session,
    *,
    doc: Document,
    added: set[UUID],
    removed: set[UUID],
    company_id: UUID,
) -> None:
    """Keep invited reviewers' Reading rows in step with the invitation list.

    An invitation is the only thing that puts an external reviewer in front of
    an SOP — they are Users, not Employees, so no reading group ever reaches
    them. Without this they could open the document and had nothing to
    acknowledge. Mirrors what reading-group membership changes do.

    Only on external-facing documents: the row rule hides internal-type docs
    from a Document Reader External, so a reading there would be one they could
    never open.
    """
    from ..models import Reading
    from .reading_groups import (
        _create_reading_if_absent,
        _latest_approved_version_for_doc,
    )

    if doc.type is None or doc.type.is_internal is not False:
        return
    if not added and not removed:
        return

    if added:
        latest = _latest_approved_version_for_doc(db, document_id=doc.id)
        if latest is not None:  # nothing approved yet — nothing to read
            for user_id in added:
                _create_reading_if_absent(
                    db,
                    user_id=user_id,
                    version=latest,
                    document=doc,
                    company_id=company_id,
                )

    for user_id in removed:
        if _user_reaches_doc_via_reading_group(db, user_id=user_id, document_id=doc.id):
            continue
        db.query(Reading).filter(
            Reading.user_id == user_id,
            Reading.document_id == doc.id,
            Reading.active.is_(True),
        ).update({Reading.active: False}, synchronize_session=False)

    safe_commit(db)


def set_document_external_users(
    db: Session,
    *,
    document_id: UUID,
    user_ids: list[UUID],
    company_id: UUID,
) -> Document:
    """Replace the set of external users on a document.

    422 if any user_id doesn't belong to the same tenant.
    """
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)

    new_ids = set(user_ids)
    if new_ids:
        users = (
            db.query(User)
            .filter(User.id.in_(new_ids), User.company_id == company_id)
            .all()
        )
        found = {u.id for u in users}
        missing = new_ids - found
        if missing:
            raise HTTPException(
                status_code=422,
                detail=(
                    "One or more users do not belong to this tenant: "
                    f"{sorted(str(m) for m in missing)}"
                ),
            )
    else:
        users = []

    previous_ids = {u.id for u in doc.external_users}
    doc.external_users = users
    safe_commit(db)
    db.refresh(doc)
    _sync_external_reader_readings(
        db,
        doc=doc,
        added=new_ids - previous_ids,
        removed=previous_ids - new_ids,
        company_id=company_id,
    )
    return doc


def remove_document_external_user(
    db: Session,
    *,
    document_id: UUID,
    user_id: UUID,
    company_id: UUID,
) -> Document:
    """Remove a single external user from a document's set.

    404 if the user is not currently linked.
    """
    doc = _get_document_row(db, document_id=document_id, company_id=company_id)
    current_ids = {u.id for u in doc.external_users}
    if user_id not in current_ids:
        raise HTTPException(
            status_code=404,
            detail="External user is not linked to this document",
        )
    doc.external_users = [u for u in doc.external_users if u.id != user_id]
    safe_commit(db)
    db.refresh(doc)
    _sync_external_reader_readings(
        db, doc=doc, added=set(), removed={user_id}, company_id=company_id
    )
    return doc
