"""Document Management HTTP surface — thin. Each route resolves its inputs,
calls one service or context function and returns.

Downloads carry a Content-Disposition with the document's own name (study
number + kind), which Odoo's routes left off so every file arrived as
`download`. They are fetched with a Bearer token and saved as a blob by the
frontend, the same way the Deviation Tracker's PDF is.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser
from core.dependencies import CurrentCompany, DbSession

from . import pdf, samples, services
from .contexts import deviation as deviation_ctx
from .contexts import study as study_ctx
from .dependencies import (
    require_dm_configure,
    require_dm_delete,
    require_dm_export_change_order,
    require_dm_export_deviation,
    require_dm_export_formulation,
    require_dm_read,
)
from .domain import contract
from .engine import DOCX_MIME
from .lookups import lookup_deviations, lookup_studies
from .models import TemplateEntity
from .schemas import (
    BulkActionResponse,
    BulkIdsRequest,
    ContractResponse,
    DeviationExportSummary,
    DeviationOption,
    SampleValuesResponse,
    StudyExportSummary,
    StudyOption,
    TagCheckResponse,
    TemplateResponse,
)

router = APIRouter()


def _docx(data: bytes, filename: str) -> Response:
    return Response(
        content=data,
        media_type=DOCX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(data)),
        },
    )


#: The two formats every export offers: the Word file as Odoo made it, or
#: that same file as a PDF (SPEC q3).
ExportFormat = Literal["docx", "pdf"]


def _document(data: bytes, filename: str, fmt: ExportFormat) -> Response:
    """The rendered Word file, or the same file converted to PDF."""
    if fmt == "docx":
        return _docx(data, filename)
    try:
        pdf_bytes = pdf.docx_to_pdf(data)
    except pdf.PdfUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "document.pdf_unavailable", "message": str(exc)},
        ) from exc
    except pdf.PdfConversionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "document.pdf_failed", "message": str(exc)},
        ) from exc
    pdf_name = filename.rsplit(".", 1)[0] + ".pdf"
    return Response(
        content=pdf_bytes,
        media_type=pdf.PDF_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{pdf_name}"',
            "Content-Length": str(len(pdf_bytes)),
        },
    )


# ── The contract ──────────────────────────────────────────────────────────


@router.get(
    "/templates/contract",
    response_model=ContractResponse,
    dependencies=[Depends(require_dm_read)],
)
def get_contract():
    """Every document kind and the keys its export provides, for the
    Templates page and for whoever is writing a template in Word."""
    return {
        "discriminators": [
            {
                "entity": TemplateEntity(spec.entity),
                "code": spec.code,
                "label": spec.label,
                "keys": sorted(spec.keys),
                "patterns": list(spec.patterns),
                "html_keys": sorted(spec.html_keys),
                "image_keys": sorted(spec.image_keys),
                "list_keys": sorted(spec.list_keys),
                "note": spec.note,
                "fields": [
                    {"key": key, "label": label, "kind": kind}
                    for key, label, kind in contract.mappable_fields(spec)
                ],
            }
            for spec in contract.DISCRIMINATORS.values()
        ]
    }


# ── Templates ─────────────────────────────────────────────────────────────


def _bad_form(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={"code": code, "message": message},
    )


def _parse_map(raw: str | None) -> dict | None:
    """The form's `tag_map`: a JSON object of {tag: key or ""}."""
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        value = None
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and (v is None or isinstance(v, str))
        for k, v in value.items()
    ):
        raise _bad_form(
            "template.bad_mapping", "tag_map must be a JSON object of tag: field."
        )
    return value


def _parse_record(raw: str | None):
    """The form's `sample_record_id`: not sent, "" to clear, or an id."""
    if raw is None:
        return services.UNCHANGED
    if raw == "":
        return None
    try:
        return UUID(raw)
    except ValueError:
        raise _bad_form(
            "template.record_unknown", "sample_record_id is not a record id."
        ) from None


def _one(db, company_id: UUID, template) -> dict:
    out = services.to_response_dict(template)
    out["known_fields"] = services.stored_known_fields(template)
    out["sample_record"] = samples.record_option(
        db,
        company_id=company_id,
        entity=template.entity.value,
        record_id=template.sample_record_id,
    )
    return out


@router.get(
    "/templates",
    response_model=Page[TemplateResponse],
    dependencies=[Depends(require_dm_read)],
)
def list_templates(
    db: DbSession,
    company_id: CurrentCompany,
    entity: TemplateEntity | None = Query(default=None),
):
    rows = services.list_templates(db, company_id=company_id, entity=entity)
    records = samples.record_options_for(db, company_id=company_id, templates=rows)
    return paginate(
        [
            {**services.to_response_dict(t), "sample_record": records.get(t.id)}
            for t in rows
        ]
    )


@router.post(
    "/templates/check",
    response_model=TagCheckResponse,
    dependencies=[Depends(require_dm_configure)],
)
def check_template(
    entity: str = Form(...),
    discriminator: str = Form(...),
    file: UploadFile = File(...),
):
    """Read a file's tags against the contract without saving it."""
    return services.check_only(entity, discriminator, file)


@router.get(
    "/templates/sample",
    response_model=SampleValuesResponse,
    dependencies=[Depends(require_dm_configure)],
)
def sample_values(
    db: DbSession,
    company_id: CurrentCompany,
    discriminator: str = Query(...),
    record_id: UUID = Query(...),
):
    """What each field of a document prints for one record: the Variables
    panel's values. Under `configure`, as the form it serves: a Change
    Order's figures are not shown to a group that cannot export one."""
    spec = contract.get_discriminator(discriminator)
    if spec is None:
        raise _bad_form(
            "template.discriminator_unknown",
            f"'{discriminator}' is not a document kind.",
        )
    return samples.sample_values(
        db, company_id=company_id, spec=spec, record_id=record_id
    )


@router.post(
    "/templates",
    response_model=TemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_template(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    entity: str = Form(...),
    discriminator: str = Form(...),
    name: str | None = Form(default=None),
    file: UploadFile = File(...),
    tag_map: str | None = Form(default=None),
    sample_record_id: str | None = Form(default=None),
    _=Depends(require_dm_configure),
):
    """Create a template (Odoo's Create on "Upload Word Template"). A kind
    that already has one is refused with 409; edit that one instead. Every
    variable the export cannot fill as written must be mapped in `tag_map`."""
    record = _parse_record(sample_record_id)
    template = services.create_template(
        db,
        company_id=company_id,
        entity=entity,
        discriminator=discriminator,
        file=file,
        name=name,
        uploaded_by_id=user.user_id,
        tag_map=_parse_map(tag_map),
        sample_record_id=None if record is services.UNCHANGED else record,
    )
    return _one(db, company_id, template)


@router.patch("/templates/{template_id}", response_model=TemplateResponse)
def update_template(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    template_id: UUID,
    name: str | None = Form(default=None),
    entity: str | None = Form(default=None),
    discriminator: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    tag_map: str | None = Form(default=None),
    sample_record_id: str | None = Form(default=None),
    _=Depends(require_dm_configure),
):
    """Edit a template from its form; only the parts sent change."""
    template = services.update_template(
        db,
        template_id,
        company_id=company_id,
        name=name,
        entity=entity,
        discriminator=discriminator,
        file=file,
        uploaded_by_id=user.user_id,
        tag_map=_parse_map(tag_map),
        sample_record_id=_parse_record(sample_record_id),
    )
    return _one(db, company_id, template)


@router.post(
    "/templates/bulk/delete",
    response_model=BulkActionResponse,
    dependencies=[Depends(require_dm_delete)],
)
def bulk_delete_templates(
    db: DbSession, company_id: CurrentCompany, payload: BulkIdsRequest
):
    return services.bulk_delete(db, payload.ids, company_id=company_id)


@router.get(
    "/templates/{template_id}",
    response_model=TemplateResponse,
    dependencies=[Depends(require_dm_read)],
)
def get_template(db: DbSession, company_id: CurrentCompany, template_id: UUID):
    return _one(
        db, company_id, services.get_template(db, template_id, company_id=company_id)
    )


@router.get(
    "/templates/{template_id}/download",
    dependencies=[Depends(require_dm_read)],
)
def download_template(db: DbSession, company_id: CurrentCompany, template_id: UUID):
    template = services.get_template(db, template_id, company_id=company_id)
    return _docx(
        services.template_bytes(template),
        services.safe_download_name(template.file_name.rsplit(".", 1)[0]),
    )


@router.delete(
    "/templates/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_dm_delete)],
)
def delete_template(db: DbSession, company_id: CurrentCompany, template_id: UUID):
    services.delete_template(db, template_id, company_id=company_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Lookups ───────────────────────────────────────────────────────────────


@router.get(
    "/lookups/studies",
    response_model=list[StudyOption],
    dependencies=[Depends(require_dm_read)],
)
def studies_lookup(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
):
    return lookup_studies(db, company_id=company_id, q=q, limit=limit)


@router.get(
    "/lookups/deviations",
    response_model=list[DeviationOption],
    dependencies=[Depends(require_dm_read)],
)
def deviations_lookup(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
):
    return lookup_deviations(db, company_id=company_id, q=q, limit=limit)


# ── Exports ───────────────────────────────────────────────────────────────


@router.get(
    "/exports/studies/{study_id}",
    response_model=StudyExportSummary,
    dependencies=[Depends(require_dm_read)],
)
def study_export_summary(db: DbSession, company_id: CurrentCompany, study_id: UUID):
    return study_ctx.study_summary(
        db,
        company_id=company_id,
        study_id=study_id,
        **services.record_template_flags(db, company_id=company_id, record_id=study_id),
    )


@router.get(
    "/exports/studies/{study_id}/change-order",
    dependencies=[Depends(require_dm_export_change_order)],
)
def export_change_order(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
    msa_date: date | None = Query(default=None),
    format: ExportFormat = Query(default="docx"),
):
    context, filename = study_ctx.change_order_ctx(
        db, company_id=company_id, study_id=study_id, msa_date=msa_date
    )
    data = services.render_document(
        db,
        company_id=company_id,
        discriminator=contract.CHANGE_ORDER,
        context=context,
        record_id=study_id,
    )
    return _document(data, filename, format)


@router.get(
    "/exports/studies/{study_id}/formulation-sheet",
    dependencies=[Depends(require_dm_export_formulation)],
)
def export_formulation_sheet(
    db: DbSession,
    company_id: CurrentCompany,
    study_id: UUID,
    format: ExportFormat = Query(default="docx"),
):
    context, filename = study_ctx.formulation_sheet_ctx(
        db, company_id=company_id, study_id=study_id
    )
    data = services.render_document(
        db,
        company_id=company_id,
        discriminator=contract.FORMULATION_SHEET,
        context=context,
        record_id=study_id,
    )
    return _document(data, filename, format)


@router.get(
    "/exports/deviations/{deviation_id}",
    response_model=DeviationExportSummary,
    dependencies=[Depends(require_dm_read)],
)
def deviation_export_summary(
    db: DbSession, company_id: CurrentCompany, deviation_id: UUID
):
    return deviation_ctx.deviation_summary(
        db,
        company_id=company_id,
        deviation_id=deviation_id,
        **services.record_template_flags(
            db, company_id=company_id, record_id=deviation_id
        ),
    )


@router.get(
    "/exports/deviations/{deviation_id}/report",
    dependencies=[Depends(require_dm_export_deviation)],
)
def export_deviation_report(
    db: DbSession,
    company_id: CurrentCompany,
    deviation_id: UUID,
    format: ExportFormat = Query(default="docx"),
):
    discriminator, context, filename = deviation_ctx.deviation_ctx(
        db, company_id=company_id, deviation_id=deviation_id
    )
    data = services.render_document(
        db,
        company_id=company_id,
        discriminator=discriminator,
        context=context,
        record_id=deviation_id,
    )
    return _document(data, filename, format)
