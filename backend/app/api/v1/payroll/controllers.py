"""Payroll API, mounted at /api/v1/payroll (permission app ``hr_payroll``).

Verbs: Payroll User ``read``; Payroll Manager adds ``create update
compute``; Payroll Admin adds ``delete configure post pay reopen``.
Static paths (``/profiles/bulk-delete``, ``/runs/bulk-delete``, ...) are
declared before the ``/{id}`` routes they share a prefix with.
"""

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .models import PaymentMethod, RunState
from .report_contexts import paye_pdf_ctx, payslips_pdf_ctx, ssnit_pdf_ctx
from .schemas import (
    BandSetIn,
    BandSetOut,
    BulkDeleteResult,
    BulkIds,
    EmailResult,
    EmployeeOption,
    MarkPaid,
    Options,
    PayslipOut,
    ProfileCreate,
    ProfileListItem,
    ProfileOut,
    ProfileUpdate,
    ReasonIn,
    RunCreate,
    RunListItem,
    RunOut,
    RunUpdate,
    SettingsIn,
    SettingsOut,
)
from .services import profiles as profile_services
from .services import reports as report_services
from .services import runs as run_services
from .services import settings as settings_services
from .services import tax_bands as band_services
from .services.common import conflict, today
from .services.notices import payslip_filename

APP = "hr_payroll"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_create = Depends(require_permission(APP, ["create"]))
can_update = Depends(require_permission(APP, ["update"]))
can_compute = Depends(require_permission(APP, ["compute"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_configure = Depends(require_permission(APP, ["configure"]))
can_post = Depends(require_permission(APP, ["post"]))
can_pay = Depends(require_permission(APP, ["pay"]))
can_reopen = Depends(require_permission(APP, ["reopen"]))

NO_CONTENT = status.HTTP_204_NO_CONTENT
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(content: bytes, filename: str) -> Response:
    return Response(
        content=content,
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Settings ──────────────────────────────────────────────────────────────────


@router.get("/settings", response_model=SettingsOut, dependencies=[can_read])
def get_settings(db: DbSession, company_id: CurrentCompany):
    return settings_services.get_settings(db, company_id=company_id)


@router.put("/settings", response_model=SettingsOut, dependencies=[can_configure])
def update_settings(
    data: SettingsIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return settings_services.update_settings(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/settings/setup-accounts",
    response_model=SettingsOut,
    dependencies=[can_configure],
)
def setup_accounts(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    return settings_services.setup_accounts(
        db, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get("/options", response_model=Options, dependencies=[can_read])
def get_options(db: DbSession, company_id: CurrentCompany):
    return settings_services.options(db, company_id=company_id)


# ── PAYE tax bands ────────────────────────────────────────────────────────────


@router.get("/tax-bands", response_model=list[BandSetOut], dependencies=[can_read])
def list_band_sets(db: DbSession, company_id: CurrentCompany):
    return band_services.list_sets(
        db, company_id=company_id, today=today(db, company_id)
    )


@router.post(
    "/tax-bands",
    response_model=BandSetOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_band_set(
    data: BandSetIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return band_services.create_set(
        db,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        today=today(db, company_id),
    )


@router.get("/tax-bands/{set_id}", response_model=BandSetOut, dependencies=[can_read])
def get_band_set(set_id: UUID, db: DbSession, company_id: CurrentCompany):
    return band_services.get_set_out(
        db, set_id, company_id=company_id, today=today(db, company_id)
    )


@router.put(
    "/tax-bands/{set_id}", response_model=BandSetOut, dependencies=[can_configure]
)
def update_band_set(
    set_id: UUID,
    data: BandSetIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return band_services.update_set(
        db,
        set_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        today=today(db, company_id),
    )


@router.delete(
    "/tax-bands/{set_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_band_set(
    set_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    band_services.delete_set(
        db, set_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


# ── Pay profiles ──────────────────────────────────────────────────────────────


@router.get("/profiles", response_model=Page[ProfileListItem], dependencies=[can_read])
def list_profiles(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    on_payroll: bool | None = None,
    payment_method: PaymentMethod | None = None,
    sort: str | None = None,
):
    query = profile_services.profiles_query(
        db,
        company_id=company_id,
        q=q,
        on_payroll=on_payroll,
        payment_method=payment_method,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: profile_services.decorate(db, rows)
    )


@router.get(
    "/profiles/employee-options",
    response_model=list[EmployeeOption],
    dependencies=[can_read],
)
def profile_employee_options(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=500),
):
    return profile_services.employee_options(
        db, company_id=company_id, q=q, limit=limit
    )


@router.post(
    "/profiles/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_delete],
)
def bulk_delete_profiles(
    data: BulkIds,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return profile_services.bulk_delete(
        db, data.ids, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/profiles",
    response_model=ProfileOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_profile(
    data: ProfileCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return profile_services.create_profile(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/profiles/{profile_id}", response_model=ProfileOut, dependencies=[can_read]
)
def get_profile(profile_id: UUID, db: DbSession, company_id: CurrentCompany):
    return profile_services.get_profile_out(db, profile_id, company_id=company_id)


@router.put(
    "/profiles/{profile_id}", response_model=ProfileOut, dependencies=[can_update]
)
def update_profile(
    profile_id: UUID,
    data: ProfileUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return profile_services.update_profile(
        db,
        profile_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.delete(
    "/profiles/{profile_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_profile(
    profile_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    profile_services.delete_profile(
        db, profile_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


# ── Pay runs ──────────────────────────────────────────────────────────────────


@router.get("/runs", response_model=Page[RunListItem], dependencies=[can_read])
def list_runs(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    state: RunState | None = None,
    year: int | None = Query(None, ge=1900, le=9999),
    sort: str | None = None,
):
    query = run_services.runs_query(
        db, company_id=company_id, q=q, state=state, year=year, sort=sort
    )
    return paginate_query(
        db, query, transformer=lambda rows: run_services.decorate(db, rows)
    )


@router.post(
    "/runs/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_runs(data: BulkIds, db: DbSession, company_id: CurrentCompany):
    return run_services.bulk_delete(db, data.ids, company_id=company_id)


@router.post(
    "/runs",
    response_model=RunOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_run(
    data: RunCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return run_services.create_run(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get("/runs/{run_id}", response_model=RunOut, dependencies=[can_read])
def get_run(run_id: UUID, db: DbSession, company_id: CurrentCompany):
    return run_services.get_run_out(db, run_id, company_id=company_id)


@router.patch("/runs/{run_id}", response_model=RunOut, dependencies=[can_update])
def update_run(
    run_id: UUID,
    data: RunUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return run_services.update_run(
        db, run_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete("/runs/{run_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_run(run_id: UUID, db: DbSession, company_id: CurrentCompany):
    run_services.delete_run(db, run_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.post(
    "/runs/{run_id}/compute", response_model=RunOut, dependencies=[can_compute]
)
def compute_run(
    run_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return run_services.compute(
        db, run_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post("/runs/{run_id}/post", response_model=RunOut, dependencies=[can_post])
def post_run(
    run_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return run_services.post_run(
        db, run_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post("/runs/{run_id}/mark-paid", response_model=RunOut, dependencies=[can_pay])
def mark_run_paid(
    run_id: UUID,
    data: MarkPaid,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return run_services.mark_paid(
        db, run_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post("/runs/{run_id}/reopen", response_model=RunOut, dependencies=[can_reopen])
def reopen_run(
    run_id: UUID,
    data: ReasonIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return run_services.reopen(
        db,
        run_id,
        data.reason,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.post("/runs/{run_id}/cancel", response_model=RunOut, dependencies=[can_delete])
def cancel_run(
    run_id: UUID,
    data: ReasonIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return run_services.cancel_run(
        db,
        run_id,
        data.reason,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.post(
    "/runs/{run_id}/email", response_model=EmailResult, dependencies=[can_post]
)
def email_run_payslips(run_id: UUID, db: DbSession, company_id: CurrentCompany):
    return run_services.email_payslips(db, run_id, company_id=company_id)


# No ".pdf" on the path: download managers take over any URL ending in .pdf
# and the page's Print button fails (core/report_engine.pdf_response).
@router.get("/runs/{run_id}/pdf", dependencies=[can_read])
async def run_payslips_pdf(
    run_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
):
    def _ctx():
        run = run_services.get_run(db, run_id, company_id=company_id)
        if not run.payslips:
            raise conflict("This pay run has no payslips yet. Compute it first.")
        slips = report_services.ordered(run)
        ctx = payslips_pdf_ctx(db, company_id=company_id, run=run, slips=slips)
        ctx["filename"] = report_services.slug(f"payslips {run.period:%B %Y}")
        return ctx

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "payroll/payslip.html", ctx)
    return pdf_response(pdf, f"{ctx['filename']}.pdf", inline=inline)


@router.get(
    "/runs/{run_id}/payslips/{payslip_id}",
    response_model=PayslipOut,
    dependencies=[can_read],
)
def get_payslip(
    run_id: UUID, payslip_id: UUID, db: DbSession, company_id: CurrentCompany
):
    slip = run_services.get_payslip(db, run_id, payslip_id, company_id=company_id)
    return run_services.payslip_out(slip)


@router.get("/runs/{run_id}/payslips/{payslip_id}/pdf", dependencies=[can_read])
async def payslip_pdf(
    run_id: UUID,
    payslip_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
):
    def _ctx():
        slip = run_services.get_payslip(db, run_id, payslip_id, company_id=company_id)
        run = slip.run
        ctx = payslips_pdf_ctx(db, company_id=company_id, run=run, slips=[slip])
        ctx["filename"] = payslip_filename(slip.employee_name, f"{run.period:%B %Y}")
        return ctx

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "payroll/payslip.html", ctx)
    return pdf_response(pdf, ctx["filename"], inline=inline)


# ── Run reports ───────────────────────────────────────────────────────────────


@router.get("/runs/{run_id}/reports/paye/pdf", dependencies=[can_read])
async def paye_pdf(
    run_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
):
    def _ctx():
        run = run_services.get_run(db, run_id, company_id=company_id)
        ctx = paye_pdf_ctx(db, company_id=company_id, run=run)
        ctx["filename"] = report_services.report_filename(run, "paye", "pdf")
        return ctx

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "payroll/paye_schedule.html", ctx)
    return pdf_response(pdf, ctx["filename"], inline=inline)


@router.get("/runs/{run_id}/reports/paye/xlsx", dependencies=[can_read])
def paye_xlsx(run_id: UUID, db: DbSession, company_id: CurrentCompany):
    run = run_services.get_run(db, run_id, company_id=company_id)
    return _xlsx(*report_services.paye_xlsx(run))


@router.get("/runs/{run_id}/reports/ssnit/pdf", dependencies=[can_read])
async def ssnit_pdf(
    run_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
):
    def _ctx():
        run = run_services.get_run(db, run_id, company_id=company_id)
        ctx = ssnit_pdf_ctx(db, company_id=company_id, run=run)
        ctx["filename"] = report_services.report_filename(run, "ssnit", "pdf")
        return ctx

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "payroll/ssnit.html", ctx)
    return pdf_response(pdf, ctx["filename"], inline=inline)


@router.get("/runs/{run_id}/reports/ssnit/xlsx", dependencies=[can_read])
def ssnit_xlsx(run_id: UUID, db: DbSession, company_id: CurrentCompany):
    run = run_services.get_run(db, run_id, company_id=company_id)
    return _xlsx(*report_services.ssnit_xlsx(run))


@router.get("/runs/{run_id}/reports/bank/xlsx", dependencies=[can_read])
def bank_xlsx(run_id: UUID, db: DbSession, company_id: CurrentCompany):
    run = run_services.get_run(db, run_id, company_id=company_id)
    return _xlsx(*report_services.bank_xlsx(run))
