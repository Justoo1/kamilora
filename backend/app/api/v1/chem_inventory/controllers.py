"""Chemical Inventory API endpoints.

ONE router, mounted at ``/api/v1/chem_inventory`` by ``core/module_loader.py``
purely by directory name.

Sections, in order: lookups (config), chemicals, bulk import, barcode labels,
reports.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Response, UploadFile
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession

from . import bulk_import
from . import labels as labels_service
from . import reports as reports_service
from . import services as chem_service
from .dependencies import (
    require_chem_configure,
    require_chem_create,
    require_chem_delete,
    require_chem_read,
    require_chem_update,
)
from .models import (
    ChemContainer,
    ChemFate,
    ChemReceiptCondition,
    ChemStorageCondition,
    ChemStorageOption,
)
from .schemas import (
    ChemicalBulkDelete,
    ChemicalBulkDeleteResponse,
    ChemicalCreate,
    ChemicalImportResult,
    ChemicalImportRow,
    ChemicalLabelsPdfRequest,
    ChemicalListItem,
    ChemicalResponse,
    ChemicalUpdate,
    ContainerCreate,
    ContainerResponse,
    ContainerUpdate,
    LookupBulkDelete,
    LookupBulkDeleteResponse,
    LookupCreate,
    LookupResponse,
    LookupUpdate,
)

router = APIRouter()


# ── Lookups (config) ─────────────────────────────────────────────────────────
#
# Five near-identical CRUD blocks over `services.list_lookup`/etc — reading
# is open to every role (the chemical form's own dropdowns need these),
# writing needs `configure`, matching Substance Tracker's and Study Radar's
# own pick-lists.


# Five explicit blocks rather than a parametrised route factory: FastAPI
# resolves each handler's annotations lazily against the module's own
# globals (this file uses `from __future__ import annotations`), so a
# factory's local `model`/`schema` closure variables are not valid type
# annotations — they are not names FastAPI's resolver can see. The business
# logic underneath stays generic (`services.list_lookup` etc.); only the
# routing is repeated.


@router.get(
    "/fates",
    response_model=list[LookupResponse],
    dependencies=[Depends(require_chem_read)],
)
def list_fates(db: DbSession, company_id: CurrentCompany):
    return chem_service.list_lookup(db, ChemFate, company_id=company_id)


@router.post(
    "/fates",
    response_model=LookupResponse,
    status_code=201,
    dependencies=[Depends(require_chem_configure)],
)
def create_fate(db: DbSession, company_id: CurrentCompany, data: LookupCreate):
    return chem_service.create_lookup(db, ChemFate, data, company_id=company_id)


@router.patch(
    "/fates/{record_id}",
    response_model=LookupResponse,
    dependencies=[Depends(require_chem_configure)],
)
def update_fate(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: LookupUpdate
):
    return chem_service.update_lookup(
        db, ChemFate, record_id, data, company_id=company_id
    )


@router.delete(
    "/fates/{record_id}",
    status_code=204,
    dependencies=[Depends(require_chem_configure)],
)
def delete_fate(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    chem_service.delete_lookup(db, ChemFate, record_id, company_id=company_id)


@router.post(
    "/fates/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_chem_configure)],
)
def bulk_delete_fates(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=chem_service.bulk_delete_lookup(
            db, ChemFate, data.ids, company_id=company_id
        )
    )


@router.get(
    "/storage-conditions",
    response_model=list[LookupResponse],
    dependencies=[Depends(require_chem_read)],
)
def list_storage_conditions(db: DbSession, company_id: CurrentCompany):
    return chem_service.list_lookup(db, ChemStorageCondition, company_id=company_id)


@router.post(
    "/storage-conditions",
    response_model=LookupResponse,
    status_code=201,
    dependencies=[Depends(require_chem_configure)],
)
def create_storage_condition(
    db: DbSession, company_id: CurrentCompany, data: LookupCreate
):
    return chem_service.create_lookup(
        db, ChemStorageCondition, data, company_id=company_id
    )


@router.patch(
    "/storage-conditions/{record_id}",
    response_model=LookupResponse,
    dependencies=[Depends(require_chem_configure)],
)
def update_storage_condition(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: LookupUpdate
):
    return chem_service.update_lookup(
        db, ChemStorageCondition, record_id, data, company_id=company_id
    )


@router.delete(
    "/storage-conditions/{record_id}",
    status_code=204,
    dependencies=[Depends(require_chem_configure)],
)
def delete_storage_condition(
    db: DbSession, company_id: CurrentCompany, record_id: UUID
):
    chem_service.delete_lookup(
        db, ChemStorageCondition, record_id, company_id=company_id
    )


@router.post(
    "/storage-conditions/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_chem_configure)],
)
def bulk_delete_storage_conditions(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=chem_service.bulk_delete_lookup(
            db, ChemStorageCondition, data.ids, company_id=company_id
        )
    )


@router.get(
    "/storage-options",
    response_model=list[LookupResponse],
    dependencies=[Depends(require_chem_read)],
)
def list_storage_options(db: DbSession, company_id: CurrentCompany):
    return chem_service.list_lookup(db, ChemStorageOption, company_id=company_id)


@router.post(
    "/storage-options",
    response_model=LookupResponse,
    status_code=201,
    dependencies=[Depends(require_chem_configure)],
)
def create_storage_option(
    db: DbSession, company_id: CurrentCompany, data: LookupCreate
):
    return chem_service.create_lookup(
        db, ChemStorageOption, data, company_id=company_id
    )


@router.patch(
    "/storage-options/{record_id}",
    response_model=LookupResponse,
    dependencies=[Depends(require_chem_configure)],
)
def update_storage_option(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: LookupUpdate
):
    return chem_service.update_lookup(
        db, ChemStorageOption, record_id, data, company_id=company_id
    )


@router.delete(
    "/storage-options/{record_id}",
    status_code=204,
    dependencies=[Depends(require_chem_configure)],
)
def delete_storage_option(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    chem_service.delete_lookup(db, ChemStorageOption, record_id, company_id=company_id)


@router.post(
    "/storage-options/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_chem_configure)],
)
def bulk_delete_storage_options(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=chem_service.bulk_delete_lookup(
            db, ChemStorageOption, data.ids, company_id=company_id
        )
    )


@router.get(
    "/receipt-conditions",
    response_model=list[LookupResponse],
    dependencies=[Depends(require_chem_read)],
)
def list_receipt_conditions(db: DbSession, company_id: CurrentCompany):
    return chem_service.list_lookup(db, ChemReceiptCondition, company_id=company_id)


@router.post(
    "/receipt-conditions",
    response_model=LookupResponse,
    status_code=201,
    dependencies=[Depends(require_chem_configure)],
)
def create_receipt_condition(
    db: DbSession, company_id: CurrentCompany, data: LookupCreate
):
    return chem_service.create_lookup(
        db, ChemReceiptCondition, data, company_id=company_id
    )


@router.patch(
    "/receipt-conditions/{record_id}",
    response_model=LookupResponse,
    dependencies=[Depends(require_chem_configure)],
)
def update_receipt_condition(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: LookupUpdate
):
    return chem_service.update_lookup(
        db, ChemReceiptCondition, record_id, data, company_id=company_id
    )


@router.delete(
    "/receipt-conditions/{record_id}",
    status_code=204,
    dependencies=[Depends(require_chem_configure)],
)
def delete_receipt_condition(
    db: DbSession, company_id: CurrentCompany, record_id: UUID
):
    chem_service.delete_lookup(
        db, ChemReceiptCondition, record_id, company_id=company_id
    )


@router.post(
    "/receipt-conditions/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_chem_configure)],
)
def bulk_delete_receipt_conditions(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=chem_service.bulk_delete_lookup(
            db, ChemReceiptCondition, data.ids, company_id=company_id
        )
    )


@router.get(
    "/containers",
    response_model=list[ContainerResponse],
    dependencies=[Depends(require_chem_read)],
)
def list_containers(db: DbSession, company_id: CurrentCompany):
    return chem_service.list_lookup(db, ChemContainer, company_id=company_id)


@router.post(
    "/containers",
    response_model=ContainerResponse,
    status_code=201,
    dependencies=[Depends(require_chem_configure)],
)
def create_container(db: DbSession, company_id: CurrentCompany, data: ContainerCreate):
    return chem_service.create_container(db, data, company_id=company_id)


@router.patch(
    "/containers/{record_id}",
    response_model=ContainerResponse,
    dependencies=[Depends(require_chem_configure)],
)
def update_container(
    db: DbSession, company_id: CurrentCompany, record_id: UUID, data: ContainerUpdate
):
    return chem_service.update_container(db, record_id, data, company_id=company_id)


@router.delete(
    "/containers/{record_id}",
    status_code=204,
    dependencies=[Depends(require_chem_configure)],
)
def delete_container(db: DbSession, company_id: CurrentCompany, record_id: UUID):
    chem_service.delete_lookup(db, ChemContainer, record_id, company_id=company_id)


@router.post(
    "/containers/bulk-delete",
    response_model=LookupBulkDeleteResponse,
    dependencies=[Depends(require_chem_configure)],
)
def bulk_delete_containers(
    db: DbSession, company_id: CurrentCompany, data: LookupBulkDelete
):
    return LookupBulkDeleteResponse(
        deleted=chem_service.bulk_delete_lookup(
            db, ChemContainer, data.ids, company_id=company_id
        )
    )


# ── Chemicals ────────────────────────────────────────────────────────────────


@router.get(
    "/chemicals",
    response_model=Page[ChemicalListItem],
    dependencies=[Depends(require_chem_read)],
)
def list_chemicals(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    active: bool | None = None,
    sort: str | None = None,
) -> Page[ChemicalListItem]:
    """The chemical register.

    ``active`` left out means no filter — both active and archived rows.
    ``true``/``false`` narrow to one or the other; the frontend's "Active
    only"/"Archived only" filters send those explicitly, and its default
    "All" view is what leaves this omitted.

    ``sort`` is a column key (see ``services.CHEMICAL_SORT_COLUMNS``),
    optionally prefixed with ``-`` for descending — the same convention
    ``products`` already uses.
    """
    return paginate(
        chem_service.list_chemicals(
            db, company_id=company_id, q=q, active=active, sort=sort
        )
    )


@router.get(
    "/chemicals/{chemical_id}",
    response_model=ChemicalResponse,
    dependencies=[Depends(require_chem_read)],
)
def get_chemical(db: DbSession, company_id: CurrentCompany, chemical_id: UUID):
    chemical = chem_service.get_chemical(db, chemical_id, company_id=company_id)
    return _chemical_response(chemical)


def _chemical_response(chemical) -> ChemicalResponse:
    payload = ChemicalResponse.model_validate(chemical)
    payload.storage_option_ids = [link.option_id for link in chemical.storage_options]
    return payload


@router.post(
    "/chemicals",
    response_model=ChemicalResponse,
    status_code=201,
    dependencies=[Depends(require_chem_create)],
)
def create_chemical(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ChemicalCreate,
):
    """Book a chemical into the register.

    The number and barcode are assigned here when not supplied: the number
    from a locked per-company, per-day counter, the barcode as a checked,
    unique value.
    """
    chemical = chem_service.create_chemical(
        db, data, company_id=company_id, actor_id=current_user.user_id
    )
    return _chemical_response(chemical)


@router.patch(
    "/chemicals/{chemical_id}",
    response_model=ChemicalResponse,
    dependencies=[Depends(require_chem_update)],
)
def update_chemical(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    chemical_id: UUID,
    data: ChemicalUpdate,
):
    chemical = chem_service.update_chemical(
        db, chemical_id, data, company_id=company_id, actor_id=current_user.user_id
    )
    return _chemical_response(chemical)


@router.delete(
    "/chemicals/{chemical_id}",
    status_code=204,
    dependencies=[Depends(require_chem_delete)],
)
def delete_chemical(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    chemical_id: UUID,
):
    chem_service.delete_chemical(
        db, chemical_id, company_id=company_id, actor_id=current_user.user_id
    )


@router.post(
    "/chemicals/bulk-delete",
    response_model=ChemicalBulkDeleteResponse,
    dependencies=[Depends(require_chem_delete)],
)
def bulk_delete_chemicals(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ChemicalBulkDelete,
):
    """All-or-nothing — a partial success would leave the caller guessing
    which half of their selection is actually gone."""
    deleted = chem_service.bulk_delete_chemicals(
        db, data.ids, company_id=company_id, actor_id=current_user.user_id
    )
    return ChemicalBulkDeleteResponse(deleted=deleted)


@router.post(
    "/chemicals/{chemical_id}/archive",
    response_model=ChemicalResponse,
    dependencies=[Depends(require_chem_update)],
)
def archive_chemical(db: DbSession, company_id: CurrentCompany, chemical_id: UUID):
    """Retire a chemical without being able to destroy it. Odoo gates this
    toggle to no group at all — any user who can open the record — so it
    shares `update` rather than getting its own verb."""
    chemical = chem_service.archive_chemical(db, chemical_id, company_id=company_id)
    return _chemical_response(chemical)


@router.post(
    "/chemicals/{chemical_id}/unarchive",
    response_model=ChemicalResponse,
    dependencies=[Depends(require_chem_update)],
)
def unarchive_chemical(db: DbSession, company_id: CurrentCompany, chemical_id: UUID):
    chemical = chem_service.unarchive_chemical(db, chemical_id, company_id=company_id)
    return _chemical_response(chemical)


# ── Bulk import ───────────────────────────────────────────────────────────────


def _import_result(outcome, *, imported: bool) -> ChemicalImportResult:
    return ChemicalImportResult(
        imported=imported,
        total_rows=len(outcome.rows),
        to_create=outcome.to_create,
        errors=outcome.errors,
        unknown_lookup_values=outcome.unknown_lookup_values,
        ignored_columns=outcome.ignored_columns,
        rows=[
            ChemicalImportRow(
                row=r.row,
                action=r.action,
                name=r.name,
                messages=r.messages,
                chemical_id=r.chemical_id,
            )
            for r in outcome.rows
        ],
    )


@router.get(
    "/chemicals/import/template",
    summary="The spreadsheet to fill in for a bulk chemical import",
    response_class=Response,
    dependencies=[Depends(require_chem_create)],
)
def chemical_import_template_endpoint(db: DbSession, company_id: CurrentCompany):
    return Response(
        content=bulk_import.template_workbook(db, company_id),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="chemical-import-template.xlsx"'
        },
    )


@router.post(
    "/chemicals/import/preview",
    response_model=ChemicalImportResult,
    summary="Check a chemical file and say what importing it would do",
    dependencies=[Depends(require_chem_create)],
)
async def chemical_import_preview_endpoint(
    db: DbSession, company_id: CurrentCompany, file: UploadFile = File(...)
):
    content = await file.read()
    outcome = bulk_import.check_file(db, company_id, content, file.filename or "")
    return _import_result(outcome, imported=False)


@router.post(
    "/chemicals/import/confirm",
    response_model=ChemicalImportResult,
    summary="Import chemicals from a file: the good rows, leaving the rest out",
    dependencies=[Depends(require_chem_create)],
)
async def chemical_import_confirm_endpoint(
    db: DbSession, company_id: CurrentCompany, file: UploadFile = File(...)
):
    content = await file.read()
    outcome = bulk_import.import_file(db, company_id, content, file.filename or "")
    return _import_result(outcome, imported=True)


# ── Barcode labels ───────────────────────────────────────────────────────────


@router.post(
    "/chemicals/barcode-labels",
    dependencies=[Depends(require_chem_read)],
)
def chemical_barcode_labels_endpoint(
    db: DbSession, company_id: CurrentCompany, data: ChemicalLabelsPdfRequest
):
    pdf = labels_service.render_chemical_labels_pdf(
        db, company_id, data.ids, fmt=data.fmt
    )
    return Response(content=pdf, media_type="application/pdf")


# ── Reports ───────────────────────────────────────────────────────────────────


@router.get(
    "/reports/chemical-list",
    dependencies=[Depends(require_chem_read)],
)
def chemical_list_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    active: bool | None = None,
    sort: str | None = None,
):
    """The chemical register, printed. Same ``q``/``active``/``sort`` filters
    as the list page itself (``GET /chemicals``), so "what you'd see on
    screen" and "what prints" always agree."""
    pdf = reports_service.render_chemical_list_pdf(
        db, company_id=company_id, q=q, active=active, sort=sort
    )
    return Response(content=pdf, media_type="application/pdf")
