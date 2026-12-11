"""Substance Tracker API endpoints.

ONE router, mounted at ``/api/v1/substance_tracker`` by
``core/module_loader.py`` purely by directory name.

One set of endpoints for all four registers, filtered by ``kind``. The legacy
system had four near-identical screens reachable only from a dashboard tile;
they differed in their title and nothing else.

Sections, in order:
    Reference data (config)
    Substance registers
    Chain of custody
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession

from . import bulk_import
from . import labels as labels_service
from .dependencies import (
    held_verbs,
    require_st_any,
    require_st_archive,
    require_st_create,
    require_st_delete,
    require_st_read,
    require_st_record_custody,
    require_st_update,
)
from .domain.custody import SubstanceKind
from .models import ReferenceDomain
from .schemas import (
    CustodyBalanceResponse,
    ReferenceValueCreate,
    ReferenceValueResponse,
    ReferenceValueUpdate,
    StudyLookupItem,
    SubstanceBulkDelete,
    SubstanceBulkDeleteResponse,
    SubstanceCreate,
    SubstanceImportResult,
    SubstanceImportRow,
    SubstanceLabel,
    SubstanceLabelsPdfRequest,
    SubstanceListItem,
    SubstanceResponse,
    SubstanceUpdate,
    SubstanceUsageCreate,
    SubstanceUsageResponse,
    SubstanceUsageUpdate,
)
from .services import lookups as lookups_service
from .services import reference_values as reference_service
from .services import substances as substances_service


def _reference_permission(domain: ReferenceDomain) -> str:
    """Controlled Substance Names is restricted further than the other five
    pick-lists: the legacy module gated it behind its own "Super User" group,
    not the ordinary configuration one."""
    return (
        "manage_controlled"
        if domain == ReferenceDomain.controlled_substance_name
        else "configure"
    )


def _require_reference_permission(
    db: DbSession, current_user: CurrentUser, domain: ReferenceDomain
) -> None:
    verb = _reference_permission(domain)
    if verb not in held_verbs(db, current_user.user_id):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "substance.reference_forbidden",
                "message": (
                    "Managing controlled substance names requires the "
                    "Controlled Substance Manager role."
                    if verb == "manage_controlled"
                    else "This pick-list requires the 'configure' permission."
                ),
            },
        )


router = APIRouter()


# ── Reference data (config) ───────────────────────────────────────────────────


@router.get(
    "/reference-values",
    response_model=list[ReferenceValueResponse],
    dependencies=[Depends(require_st_read)],
)
def list_reference_values(
    db: DbSession,
    company_id: CurrentCompany,
    domain: ReferenceDomain | None = Query(
        default=None, description="Restrict to one pick-list."
    ),
    include_inactive: bool = False,
    q: str | None = Query(default=None, description="Case-insensitive label search."),
):
    """List this module's pick lists.

    Reading them only needs ``read``: every substance form is a consumer of
    these, so gating them behind ``configure`` would make the app unusable for
    anyone who cannot administer it.
    """
    return reference_service.list_values(
        db,
        company_id=company_id,
        domain=domain,
        include_inactive=include_inactive,
        q=q,
    )


@router.post(
    "/reference-values",
    response_model=ReferenceValueResponse,
    status_code=201,
    dependencies=[Depends(require_st_any)],
)
def create_reference_value(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ReferenceValueCreate,
):
    _require_reference_permission(db, current_user, data.domain)
    return reference_service.create_value(db, data, company_id=company_id)


@router.patch(
    "/reference-values/{value_id}",
    response_model=ReferenceValueResponse,
    dependencies=[Depends(require_st_any)],
)
def update_reference_value(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    value_id: UUID,
    data: ReferenceValueUpdate,
):
    existing = reference_service.get_value(db, value_id, company_id=company_id)
    _require_reference_permission(db, current_user, ReferenceDomain(existing.domain))
    return reference_service.update_value(db, value_id, data, company_id=company_id)


@router.delete(
    "/reference-values/{value_id}",
    status_code=204,
    dependencies=[Depends(require_st_any)],
)
def delete_reference_value(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    value_id: UUID,
):
    """Delete a pick-list entry.

    Refuses (409) while a substance still uses it. Deactivating is the normal
    way to retire one with history behind it.
    """
    existing = reference_service.get_value(db, value_id, company_id=company_id)
    _require_reference_permission(db, current_user, ReferenceDomain(existing.domain))
    reference_service.delete_value(db, value_id, company_id=company_id)


# ── Substance registers ───────────────────────────────────────────────────────
#
# One set of endpoints for all four registers, filtered by `kind`. The legacy
# system had four near-identical screens reachable only from a dashboard tile;
# they differed in their title and nothing else.


def _substance_response(
    db: DbSession, substance, *, with_balance: bool = True
) -> SubstanceResponse:
    """Serialise a substance, reconciling its balance from the usage log.

    The balance is computed here rather than stored. That is the fix for the
    legacy field, which was stored AND depended on the study link, so usage
    recorded before a substance was attached to a study never reached it.
    """
    payload = SubstanceResponse.model_validate(substance)
    payload.storage_option_ids = [link.option_id for link in substance.storage_options]
    payload.study_ids = [link.study_id for link in substance.study_links]
    if with_balance:
        balance = substances_service.balance_for(db, substance)
        payload.balance = CustodyBalanceResponse(
            amount_received=balance.amount_received,
            total_removed=balance.total_removed,
            amount_remaining=balance.amount_remaining,
            open_checkouts=balance.open_checkouts,
            is_overdrawn=balance.is_overdrawn,
        )
    return payload


@router.get(
    "/lookups/studies",
    response_model=list[StudyLookupItem],
    dependencies=[Depends(require_st_read)],
)
def lookup_studies(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(
        default=None, max_length=100, description="Study number or title."
    ),
    ids: list[UUID] | None = Query(
        default=None, description="Name exactly these studies instead."
    ),
) -> list[dict]:
    """The studies a substance can be linked to, under this app's own ``read``:
    a Pharmacy user needs no Study Radar right to pick one."""
    return lookups_service.lookup_studies(db, company_id=company_id, q=q, ids=ids)


@router.get(
    "/substances",
    response_model=Page[SubstanceListItem],
    dependencies=[Depends(require_st_read)],
)
def list_substances(
    db: DbSession,
    company_id: CurrentCompany,
    kind: SubstanceKind | None = Query(
        default=None, description="Restrict to one register."
    ),
    q: str | None = Query(
        default=None, description="Search number, name, lot or barcode."
    ),
    study_id: UUID | None = None,
    storage_location_id: UUID | None = None,
    expiring_before: date | None = Query(
        default=None, description="Only substances expiring on or before this date."
    ),
    disposed: bool | None = Query(
        default=None,
        description="True for substances with a recorded fate, false for those without.",
    ),
    include_inactive: bool = False,
    sort: str | None = Query(
        default=None,
        description="Column key (see SUBSTANCE_SORT_COLUMNS), '-' prefix for descending.",
    ),
) -> Page[SubstanceListItem]:
    """The substance registers.

    Reading needs only ``read``: a technician has to be able to look up what is
    on the shelf before drawing from it.
    """
    return paginate(
        substances_service.list_substances(
            db,
            company_id=company_id,
            kind=kind,
            q=q,
            study_id=study_id,
            storage_location_id=storage_location_id,
            expiring_before=expiring_before,
            disposed=disposed,
            include_inactive=include_inactive,
            sort=sort,
        )
    )


@router.post(
    "/substances/bulk-delete",
    response_model=SubstanceBulkDeleteResponse,
    dependencies=[Depends(require_st_delete)],
)
def bulk_delete_substances_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: SubstanceBulkDelete,
):
    """Delete several records entered in error, all at once.

    All-or-nothing, matching the single-delete rule: a partial success would
    leave the caller guessing which half of their selection is actually gone
    from a regulated register.
    """
    deleted = substances_service.bulk_delete_substances(
        db,
        data.ids,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=data.reason,
        held_permissions=held_verbs(db, current_user.user_id),
    )
    return SubstanceBulkDeleteResponse(deleted=deleted)


@router.get(
    "/substances/scan",
    response_model=SubstanceResponse,
    dependencies=[Depends(require_st_read)],
)
def scan_substance(
    db: DbSession,
    company_id: CurrentCompany,
    barcode: str = Query(min_length=1, description="The scanned barcode."),
):
    """Resolve a scanned barcode to a substance.

    Declared before ``/substances/{substance_id}`` so the literal path wins the
    route match against the UUID parameter.
    """
    substance = substances_service.find_by_barcode(
        db, company_id=company_id, barcode=barcode
    )
    if substance is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "substance.unknown_barcode",
                "message": f"No substance carries the barcode {barcode!r}.",
            },
        )
    return _substance_response(db, substance)


@router.get(
    "/substances/{substance_id}",
    response_model=SubstanceResponse,
    dependencies=[Depends(require_st_read)],
)
def get_substance(db: DbSession, company_id: CurrentCompany, substance_id: UUID):
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    return _substance_response(db, substance)


@router.post(
    "/substances",
    response_model=SubstanceResponse,
    status_code=201,
    dependencies=[Depends(require_st_create)],
)
def create_substance(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: SubstanceCreate,
):
    """Book a substance into its register.

    The number and barcode are assigned here, not supplied: the number comes
    from a locked per-register sequence, and the barcode is a checked EAN-13
    that nothing else in the tenant carries.
    """
    substances_service.assert_may_handle(
        data.kind, held_verbs(db, current_user.user_id)
    )
    substance = substances_service.create_substance(
        db, data, company_id=company_id, actor_id=current_user.user_id
    )
    return _substance_response(db, substance)


@router.patch(
    "/substances/{substance_id}",
    response_model=SubstanceResponse,
    dependencies=[Depends(require_st_update)],
)
def update_substance(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    substance_id: UUID,
    data: SubstanceUpdate,
):
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    substances_service.assert_may_handle(
        substance.kind, held_verbs(db, current_user.user_id)
    )
    updated = substances_service.update_substance(
        db, substance_id, data, company_id=company_id, actor_id=current_user.user_id
    )
    return _substance_response(db, updated)


@router.delete(
    "/substances/{substance_id}",
    status_code=204,
    dependencies=[Depends(require_st_delete)],
)
def delete_substance(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    substance_id: UUID,
    reason: str = Query(min_length=1, description="Why this record is being deleted."),
):
    """Delete a record entered in error.

    Refused (409) once custody history exists. A real substance is retired by
    recording its fate and final disposition — a controlled substance that
    simply vanishes from the register is the one thing a DEA inspection will
    not accept.
    """
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    substances_service.assert_may_handle(
        substance.kind, held_verbs(db, current_user.user_id)
    )
    substances_service.delete_substance(
        db,
        substance_id,
        company_id=company_id,
        actor_id=current_user.user_id,
        reason=reason,
    )


@router.post(
    "/substances/{substance_id}/archive",
    response_model=SubstanceResponse,
    dependencies=[Depends(require_st_archive)],
)
def archive_substance_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    substance_id: UUID,
):
    """Retire a substance without being able to destroy it.

    Narrowed the same way every other action on the controlled register is:
    an Archivist alone cannot archive a controlled substance without also
    holding ``manage_controlled``.
    """
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    substances_service.assert_may_handle(
        substance.kind, held_verbs(db, current_user.user_id)
    )
    updated = substances_service.archive_substance(
        db, substance_id, company_id=company_id, actor_id=current_user.user_id
    )
    return _substance_response(db, updated)


@router.post(
    "/substances/{substance_id}/unarchive",
    response_model=SubstanceResponse,
    dependencies=[Depends(require_st_archive)],
)
def unarchive_substance_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    substance_id: UUID,
):
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    substances_service.assert_may_handle(
        substance.kind, held_verbs(db, current_user.user_id)
    )
    updated = substances_service.unarchive_substance(
        db, substance_id, company_id=company_id, actor_id=current_user.user_id
    )
    return _substance_response(db, updated)


@router.get(
    "/substances/{substance_id}/label",
    response_model=SubstanceLabel,
    dependencies=[Depends(require_st_read)],
)
def get_substance_label(db: DbSession, company_id: CurrentCompany, substance_id: UUID):
    """What goes on the printed label.

    ``barcode_is_valid`` matters for migrated records: the legacy generator
    emitted strings that were often not twelve digits, and a label that will
    not scan should be identifiable before it is stuck to a jar.
    """
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    name = substance.name
    if name is None and substance.name_ref_id is not None:
        value = reference_service.get_value(
            db, substance.name_ref_id, company_id=company_id
        )
        name = value.label
    return substances_service.label_for(substance, name)


@router.get(
    "/substances/{substance_id}/label/pdf",
    dependencies=[Depends(require_st_read)],
)
def get_substance_label_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    substance_id: UUID,
    fmt: str = Query("a4", pattern="^(a4|ql800)$"),
):
    """The printed label, as a PDF — one barcode, same data as ``/label``.

    A separate path rather than a ``format`` on the JSON endpoint: that one
    is read by the on-screen preview, this one by the print dialog, and nothing
    should have to guess which shape a given Accept header wants.
    """
    pdf = labels_service.render_substance_labels_pdf(
        db, company_id, [substance_id], fmt=fmt
    )
    return Response(content=pdf, media_type="application/pdf")


@router.post(
    "/substances/labels/pdf",
    dependencies=[Depends(require_st_read)],
)
def get_substance_labels_pdf_bulk(
    db: DbSession,
    company_id: CurrentCompany,
    data: SubstanceLabelsPdfRequest,
):
    """A label sheet for several selected substances at once.

    POST, not a query string of ids: a large selection would otherwise run
    into URL-length limits, the same reasoning behind bulk-delete taking a
    body.
    """
    pdf = labels_service.render_substance_labels_pdf(
        db, company_id, data.ids, fmt=data.fmt
    )
    return Response(content=pdf, media_type="application/pdf")


# ── Bulk import ───────────────────────────────────────────────────────────────


@router.get(
    "/substances/import/template",
    summary="The spreadsheet to fill in for a bulk substance import",
    response_class=Response,
    dependencies=[Depends(require_st_create)],
)
def substance_import_template_endpoint(db: DbSession, company_id: CurrentCompany):
    return Response(
        content=bulk_import.template_workbook(db, company_id),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="substance-import-template.xlsx"'
        },
    )


def _import_result(outcome, *, imported: bool) -> SubstanceImportResult:
    return SubstanceImportResult(
        imported=imported,
        total_rows=len(outcome.rows),
        to_create=outcome.to_create,
        to_skip=outcome.to_skip,
        errors=outcome.errors,
        unknown_reference_values=outcome.unknown_reference_values,
        ignored_columns=outcome.ignored_columns,
        rows=[
            SubstanceImportRow(
                row=r.row,
                action=r.action,
                kind=r.kind,
                name=r.name,
                batch_lot_number=r.batch_lot_number,
                messages=r.messages,
                substance_id=r.substance_id,
            )
            for r in outcome.rows
        ],
    )


@router.post(
    "/substances/import/preview",
    response_model=SubstanceImportResult,
    summary="Check a substance file and say what importing it would do",
    dependencies=[Depends(require_st_create)],
)
async def substance_import_preview_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
):
    """Row by row: create or error, with the reason. Writes nothing."""
    content = await file.read()
    outcome = bulk_import.check_file(
        db,
        company_id,
        content,
        file.filename or "",
        held_permissions=held_verbs(db, current_user.user_id),
    )
    return _import_result(outcome, imported=False)


@router.post(
    "/substances/import",
    response_model=SubstanceImportResult,
    summary="Import substances from a file: the good rows, leaving the rest out",
    dependencies=[Depends(require_st_create)],
)
async def substance_import_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
):
    """Checks the file again exactly as the preview did, then creates every row
    marked create."""
    content = await file.read()
    outcome = bulk_import.import_file(
        db,
        company_id,
        content,
        file.filename or "",
        actor_id=current_user.user_id,
        held_permissions=held_verbs(db, current_user.user_id),
    )
    return _import_result(outcome, imported=True)


# ── Chain of custody ──────────────────────────────────────────────────────────


@router.get(
    "/substances/{substance_id}/custody",
    response_model=list[SubstanceUsageResponse],
    dependencies=[Depends(require_st_read)],
)
def list_custody_records(
    db: DbSession,
    company_id: CurrentCompany,
    substance_id: UUID,
    open_only: bool = Query(
        default=False, description="Only containers currently out on the bench."
    ),
):
    """The custody log, newest first."""
    return substances_service.list_usages(
        db, substance_id, company_id=company_id, open_only=open_only
    )


@router.get(
    "/substances/{substance_id}/balance",
    response_model=CustodyBalanceResponse,
    dependencies=[Depends(require_st_read)],
)
def get_custody_balance(db: DbSession, company_id: CurrentCompany, substance_id: UUID):
    """Reconcile the substance from its usage log.

    Never reads a study, and is never cached — both of which the legacy version
    got wrong.
    """
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    balance = substances_service.balance_for(db, substance)
    return CustodyBalanceResponse(
        amount_received=balance.amount_received,
        total_removed=balance.total_removed,
        amount_remaining=balance.amount_remaining,
        open_checkouts=balance.open_checkouts,
        is_overdrawn=balance.is_overdrawn,
    )


@router.post(
    "/substances/{substance_id}/custody",
    response_model=SubstanceUsageResponse,
    status_code=201,
    dependencies=[Depends(require_st_record_custody)],
)
def record_custody(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    substance_id: UUID,
    data: SubstanceUsageCreate,
):
    """Take a container off the shelf, and optionally put it straight back.

    Leave ``ending_weight`` and ``datetime_in`` unset while it is still out —
    that is a distinct, reportable state, not the same as "used nothing".

    The withdrawal is refused if the container cannot cover it.
    """
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    substances_service.assert_may_handle(
        substance.kind, held_verbs(db, current_user.user_id)
    )
    return substances_service.record_usage(
        db, substance_id, data, company_id=company_id, actor_id=current_user.user_id
    )


@router.patch(
    "/substances/{substance_id}/custody/{usage_id}",
    response_model=SubstanceUsageResponse,
    dependencies=[Depends(require_st_record_custody)],
)
def update_custody_record(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    substance_id: UUID,
    usage_id: UUID,
    data: SubstanceUsageUpdate,
):
    """Close out a checkout, or correct one.

    There is no delete: a custody record is corrected, and the correction is
    what the audit trail shows. Both sides of every change are recorded.
    """
    substance = substances_service.get_substance(
        db, substance_id, company_id=company_id
    )
    substances_service.assert_may_handle(
        substance.kind, held_verbs(db, current_user.user_id)
    )
    return substances_service.update_usage(
        db,
        substance_id,
        usage_id,
        data,
        company_id=company_id,
        actor_id=current_user.user_id,
    )
