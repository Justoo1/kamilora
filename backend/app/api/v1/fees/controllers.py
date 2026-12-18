"""Fees API, mounted at /api/v1/fees.

Static paths (``/items/bulk-delete``, ``/bills/extra``) are declared before
the ``/{id}`` routes they share a prefix with. Accounting work (invoices,
payments, cancelling) goes through accounting's services, so a bursar needs
no accounting group: the fees permissions are checked here.

Verbs: ``read`` to see; ``create`` to record payments and raise extra or
draft bills; ``update`` to edit and post drafts, opt students into optional
items, email bills and receipts and send reminders; ``delete`` to delete
draft bills; ``configure`` for fee items, structures and settings; ``bill``
for term billing runs; ``discount`` for discounts; ``void`` to cancel bills
and void receipts.
"""

import asyncio
import re
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.accounting.report_contexts import invoice_pdf_ctx
from api.v1.auth.dependencies import CurrentUser, require_permission
from api.v1.partners.models import Partner
from api.v1.school.models import SchStudent
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf
from core.validators import field_error

from .models import BillKind, ReceiptStatus, ReminderKind
from .report_contexts import (
    collections_ctx,
    guardian_statement_ctx,
    outstanding_ctx,
    receipt_ctx,
    student_statement_ctx,
)
from .schemas import (
    AccountOption,
    BillingPreview,
    BillingResult,
    BillingRunIn,
    BillLinesIn,
    BillListItem,
    BillOut,
    BulkDeleteResult,
    BulkIds,
    CollectionsReport,
    Dashboard,
    DiscountIn,
    DiscountOut,
    DiscountPatch,
    EmailResult,
    ExtraBillIn,
    FeeItemIn,
    FeeItemOut,
    FeeItemPatch,
    JournalOption,
    OutstandingReport,
    PaymentIn,
    ReasonIn,
    ReceiptListItem,
    ReceiptOut,
    ReminderOut,
    ReminderSendIn,
    ReminderSendResult,
    SettingsIn,
    SettingsOut,
    StructureCopyIn,
    StructureIn,
    StructureListItem,
    StructureOut,
    StudentFeesListItem,
    StudentFeesOut,
    StudentOptionsIn,
    StudentOptionsOut,
    YearCopyIn,
    YearCopyPreview,
    YearCopyResult,
)
from .services import billing as billing_services
from .services import bills as bill_services
from .services import config as config_services
from .services import notices as notice_services
from .services import payments as payment_services
from .services import reports as report_services
from .services import students as student_services
from .services.common import get_or_404

APP = "fees"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_create = Depends(require_permission(APP, ["create"]))
can_update = Depends(require_permission(APP, ["update"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_configure = Depends(require_permission(APP, ["configure"]))
can_bill = Depends(require_permission(APP, ["bill"]))
can_discount = Depends(require_permission(APP, ["discount"]))
can_void = Depends(require_permission(APP, ["void"]))

NO_CONTENT = status.HTTP_204_NO_CONTENT
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(content: bytes, filename: str) -> Response:
    return Response(
        content=content,
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _check_range(date_from: date | None, date_to: date | None) -> None:
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "To must be on or after From.")


# ── Dashboard ─────────────────────────────────────────────────────────────────


@router.get("/dashboard", response_model=Dashboard, dependencies=[can_read])
def get_dashboard(
    db: DbSession, company_id: CurrentCompany, term_id: UUID | None = None
):
    return report_services.dashboard(db, company_id=company_id, term_id=term_id)


# ── Options ───────────────────────────────────────────────────────────────────


@router.get(
    "/options/journals", response_model=list[JournalOption], dependencies=[can_read]
)
def journal_options(
    db: DbSession,
    company_id: CurrentCompany,
    kind: Literal["sales", "payment"] | None = None,
):
    return config_services.journal_options(db, company_id=company_id, kind=kind)


@router.get(
    "/options/income-accounts",
    response_model=list[AccountOption],
    dependencies=[can_read],
)
def income_account_options(db: DbSession, company_id: CurrentCompany):
    return config_services.income_account_options(db, company_id=company_id)


@router.get(
    "/options/payment-journals",
    response_model=list[JournalOption],
    dependencies=[can_read],
)
def payment_journal_options(db: DbSession, company_id: CurrentCompany):
    """The journals a payment may be recorded in (Fees settings)."""
    return config_services.get_settings(db, company_id=company_id).payment_journals


# ── Settings ──────────────────────────────────────────────────────────────────


@router.get("/settings", response_model=SettingsOut, dependencies=[can_read])
def get_settings(db: DbSession, company_id: CurrentCompany):
    return config_services.get_settings(db, company_id=company_id)


@router.put("/settings", response_model=SettingsOut, dependencies=[can_configure])
def update_settings(db: DbSession, company_id: CurrentCompany, data: SettingsIn):
    return config_services.update_settings(db, data, company_id=company_id)


# ── Fee items ─────────────────────────────────────────────────────────────────


@router.get("/items", response_model=list[FeeItemOut], dependencies=[can_read])
def list_items(
    db: DbSession,
    company_id: CurrentCompany,
    include_inactive: bool = False,
    q: str | None = None,
):
    return config_services.list_items(
        db, company_id=company_id, include_inactive=include_inactive, q=q
    )


@router.post(
    "/items",
    response_model=FeeItemOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_item(db: DbSession, company_id: CurrentCompany, data: FeeItemIn):
    return config_services.create_item(db, data, company_id=company_id)


@router.post(
    "/items/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_configure]
)
def bulk_delete_items(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return config_services.bulk_delete_items(db, data.ids, company_id=company_id)


@router.patch(
    "/items/{item_id}", response_model=FeeItemOut, dependencies=[can_configure]
)
def update_item(
    db: DbSession, company_id: CurrentCompany, item_id: UUID, data: FeeItemPatch
):
    return config_services.update_item(db, item_id, data, company_id=company_id)


@router.delete("/items/{item_id}", status_code=NO_CONTENT, dependencies=[can_configure])
def delete_item(db: DbSession, company_id: CurrentCompany, item_id: UUID):
    config_services.delete_item(db, item_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Fee structures ────────────────────────────────────────────────────────────


@router.get(
    "/structures", response_model=Page[StructureListItem], dependencies=[can_read]
)
def list_structures(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    academic_year_id: UUID | None = None,
    grade_level_id: UUID | None = None,
    programme_id: UUID | None = None,
    sort: str | None = None,
):
    query = config_services.structures_query(
        db,
        company_id=company_id,
        q=q,
        academic_year_id=academic_year_id,
        grade_level_id=grade_level_id,
        programme_id=programme_id,
        sort=sort,
    )
    return paginate_query(db, query, transformer=config_services.decorate_structures)


@router.post(
    "/structures",
    response_model=StructureOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_structure(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: StructureIn,
):
    return config_services.create_structure(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/structures/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_configure],
)
def bulk_delete_structures(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return config_services.bulk_delete_structures(db, data.ids, company_id=company_id)


@router.get(
    "/structures/copy-year",
    response_model=YearCopyPreview,
    dependencies=[can_configure],
)
def copy_year_preview(
    db: DbSession, company_id: CurrentCompany, from_year_id: UUID, to_year_id: UUID
):
    """What copying a whole year's fee structures would do (School's
    year-end screen)."""
    return config_services.copy_year_preview(
        db, from_year_id, to_year_id, company_id=company_id
    )


@router.post(
    "/structures/copy-year",
    response_model=YearCopyResult,
    dependencies=[can_configure],
)
def copy_year(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: YearCopyIn,
):
    return config_services.copy_year(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/structures/{structure_id}", response_model=StructureOut, dependencies=[can_read]
)
def get_structure(db: DbSession, company_id: CurrentCompany, structure_id: UUID):
    return config_services.get_structure(db, structure_id, company_id=company_id)


@router.put(
    "/structures/{structure_id}",
    response_model=StructureOut,
    dependencies=[can_configure],
)
def update_structure(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    structure_id: UUID,
    data: StructureIn,
):
    return config_services.update_structure(
        db, structure_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete(
    "/structures/{structure_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_structure(db: DbSession, company_id: CurrentCompany, structure_id: UUID):
    config_services.delete_structure(db, structure_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.post(
    "/structures/{structure_id}/copy",
    response_model=StructureOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def copy_structure(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    structure_id: UUID,
    data: StructureCopyIn,
):
    return config_services.copy_structure(
        db, structure_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


# ── Students ──────────────────────────────────────────────────────────────────


@router.get(
    "/students", response_model=Page[StudentFeesListItem], dependencies=[can_read]
)
def list_students(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    class_id: UUID | None = None,
    owing: bool = False,
    overdue: bool = False,
    include_left: bool = False,
    sort: str | None = None,
):
    query = student_services.students_query(
        db,
        company_id=company_id,
        q=q,
        class_id=class_id,
        owing=owing,
        overdue=overdue,
        include_left=include_left,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: student_services.decorate_students(db, rows)
    )


@router.get(
    "/students/{student_id}", response_model=StudentFeesOut, dependencies=[can_read]
)
def get_student(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    return student_services.student_fees(db, student_id, company_id=company_id)


@router.get(
    "/students/{student_id}/options",
    response_model=StudentOptionsOut,
    dependencies=[can_read],
)
def get_student_options(
    db: DbSession,
    company_id: CurrentCompany,
    student_id: UUID,
    academic_year_id: UUID | None = None,
):
    return student_services.get_options(
        db, student_id, company_id=company_id, academic_year_id=academic_year_id
    )


@router.put(
    "/students/{student_id}/options",
    response_model=StudentOptionsOut,
    dependencies=[can_update],
)
def set_student_options(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
    data: StudentOptionsIn,
):
    return student_services.set_options(
        db, student_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/students/{student_id}/discounts",
    response_model=list[DiscountOut],
    dependencies=[can_read],
)
def list_student_discounts(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    return student_services.list_discounts(db, student_id, company_id=company_id)


@router.get(
    "/students/{student_id}/reminders",
    response_model=list[ReminderOut],
    dependencies=[can_read],
)
def list_student_reminders(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    get_or_404(db, SchStudent, student_id, company_id=company_id, label="Student")
    rows = notice_services.reminders_query(
        db, company_id=company_id, student_id=student_id
    ).all()
    return [notice_services.reminder_out(r) for r in rows]


# No ".pdf" on the path: download managers take over any URL ending in .pdf
# and the page's Print button fails (core/report_engine.pdf_response).
@router.get("/students/{student_id}/statement/pdf", dependencies=[can_read])
async def student_statement_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    student_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    inline: bool = Query(default=True),
):
    _check_range(date_from, date_to)

    def _ctx():
        student = get_or_404(
            db, SchStudent, student_id, company_id=company_id, label="Student"
        )
        return student_statement_ctx(
            db, student, company_id=company_id, date_from=date_from, date_to=date_to
        )

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "fees/student_statement.html", ctx)
    st = ctx["statement"].student
    name = _slug(f"fees-statement-{st.student_number}-{st.full_name}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


@router.get("/guardians/{partner_id}/statement/pdf", dependencies=[can_read])
async def guardian_statement_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    partner_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    inline: bool = Query(default=True),
):
    """Every child billed to this guardian, with the total owed."""
    _check_range(date_from, date_to)

    def _ctx():
        partner = get_or_404(
            db, Partner, partner_id, company_id=company_id, label="Guardian"
        )
        return guardian_statement_ctx(
            db, partner, company_id=company_id, date_from=date_from, date_to=date_to
        )

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "fees/guardian_statement.html", ctx)
    name = _slug(f"fees-statement-{ctx['guardian'].name}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


# ── Discounts ─────────────────────────────────────────────────────────────────


@router.post(
    "/discounts",
    response_model=DiscountOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_discount],
)
def create_discount(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: DiscountIn,
):
    return student_services.create_discount(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.patch(
    "/discounts/{discount_id}", response_model=DiscountOut, dependencies=[can_discount]
)
def update_discount(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    discount_id: UUID,
    data: DiscountPatch,
):
    return student_services.update_discount(
        db, discount_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete(
    "/discounts/{discount_id}", status_code=NO_CONTENT, dependencies=[can_discount]
)
def delete_discount(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    discount_id: UUID,
):
    student_services.delete_discount(
        db, discount_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


# ── Billing a term ────────────────────────────────────────────────────────────


@router.post("/billing/preview", response_model=BillingPreview, dependencies=[can_bill])
def billing_preview(db: DbSession, company_id: CurrentCompany, data: BillingRunIn):
    """What a billing run would create. Writes nothing."""
    return billing_services.preview(db, data, company_id=company_id)


@router.post("/billing/confirm", response_model=BillingResult, dependencies=[can_bill])
def billing_confirm(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: BillingRunIn,
):
    return billing_services.confirm(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


# ── Bills ─────────────────────────────────────────────────────────────────────


@router.get("/bills", response_model=Page[BillListItem], dependencies=[can_read])
def list_bills(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    state: Literal[
        "draft", "unpaid", "partly_paid", "paid", "cancelled", "open", "overdue"
    ]
    | None = None,
    kind: BillKind | None = None,
    term_id: UUID | None = None,
    class_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    student_id: UUID | None = None,
    guardian_id: UUID | None = None,
    overdue: bool = False,
    sort: str | None = None,
):
    query = bill_services.bills_query(
        db,
        company_id=company_id,
        q=q,
        state=state,
        kind=kind,
        term_id=term_id,
        class_id=class_id,
        academic_year_id=academic_year_id,
        student_id=student_id,
        guardian_id=guardian_id,
        overdue=overdue,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: bill_services.decorate(
            db, rows, company_id=company_id
        ),
    )


@router.post(
    "/bills/extra",
    response_model=BillOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_extra_bill(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ExtraBillIn,
):
    return bill_services.create_extra_bill(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/bills/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_bills(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    """Delete draft bills (and their draft invoices)."""
    return bill_services.bulk_delete(db, data.ids, company_id=company_id)


@router.get("/bills/{bill_id}", response_model=BillOut, dependencies=[can_read])
def get_bill(db: DbSession, company_id: CurrentCompany, bill_id: UUID):
    return bill_services.get_bill(db, bill_id, company_id=company_id)


@router.put("/bills/{bill_id}/lines", response_model=BillOut, dependencies=[can_update])
def update_bill_lines(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    bill_id: UUID,
    data: BillLinesIn,
):
    return bill_services.update_lines(
        db, bill_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post("/bills/{bill_id}/post", response_model=BillOut, dependencies=[can_update])
def post_bill(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, bill_id: UUID
):
    return bill_services.post_bill(
        db, bill_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post("/bills/{bill_id}/cancel", response_model=BillOut, dependencies=[can_void])
def cancel_bill(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    bill_id: UUID,
    data: ReasonIn,
):
    return bill_services.cancel_bill(
        db, bill_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete("/bills/{bill_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_bill(db: DbSession, company_id: CurrentCompany, bill_id: UUID):
    bill_services.delete_bill(db, bill_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.post(
    "/bills/{bill_id}/email", response_model=EmailResult, dependencies=[can_update]
)
def email_bill(db: DbSession, company_id: CurrentCompany, bill_id: UUID):
    return notice_services.email_bill(db, bill_id, company_id=company_id)


@router.get("/bills/{bill_id}/pdf", dependencies=[can_read])
async def bill_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    bill_id: UUID,
    inline: bool = Query(default=True),
):
    """The bill as accounting's invoice PDF, under the fees permissions."""

    def _ctx():
        bill = bill_services.get_bill_row(db, bill_id, company_id=company_id)
        return invoice_pdf_ctx(
            db, company_id=company_id, invoice_id=bill.invoice_id
        ), bill

    ctx, bill = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "accounting/invoice.html", ctx)
    number = ctx["invoice"].get("number") or "draft"
    name = _slug(f"fee-bill-{number}-{bill.student.full_name}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


# ── Payments and receipts ─────────────────────────────────────────────────────


@router.post(
    "/payments",
    response_model=ReceiptOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def record_payment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: PaymentIn,
):
    """Record a payment against a student: allocated to the chosen bills,
    else to the open bills oldest due first, under one receipt."""
    return payment_services.record_payment(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get("/receipts", response_model=Page[ReceiptListItem], dependencies=[can_read])
def list_receipts(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = None,
    student_id: UUID | None = None,
    journal_id: UUID | None = None,
    status_: ReceiptStatus | None = Query(default=None, alias="status"),
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = None,
):
    query = payment_services.receipts_query(
        db,
        company_id=company_id,
        q=q,
        student_id=student_id,
        journal_id=journal_id,
        status=status_,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: payment_services.decorate(
            db, rows, company_id=company_id
        ),
    )


@router.get(
    "/receipts/{receipt_id}", response_model=ReceiptOut, dependencies=[can_read]
)
def get_receipt(db: DbSession, company_id: CurrentCompany, receipt_id: UUID):
    return payment_services.get_receipt(db, receipt_id, company_id=company_id)


@router.post(
    "/receipts/{receipt_id}/void", response_model=ReceiptOut, dependencies=[can_void]
)
def void_receipt(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    receipt_id: UUID,
    data: ReasonIn,
):
    return payment_services.void_receipt(
        db, receipt_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/receipts/{receipt_id}/email",
    response_model=EmailResult,
    dependencies=[can_update],
)
def email_receipt(db: DbSession, company_id: CurrentCompany, receipt_id: UUID):
    return notice_services.email_receipt(db, receipt_id, company_id=company_id)


@router.get("/receipts/{receipt_id}/pdf", dependencies=[can_read])
async def receipt_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    receipt_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        receipt = payment_services.get_receipt_row(
            db, receipt_id, company_id=company_id
        )
        return receipt_ctx(db, receipt, company_id=company_id)

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "fees/receipt.html", ctx)
    name = _slug(f"receipt-{ctx['receipt'].number}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


# ── Reports ───────────────────────────────────────────────────────────────────


def _outstanding(db, company_id, as_of, class_id, term_id, q) -> OutstandingReport:
    return report_services.outstanding(
        db, company_id=company_id, as_of=as_of, class_id=class_id, term_id=term_id, q=q
    )


@router.get(
    "/reports/outstanding", response_model=OutstandingReport, dependencies=[can_read]
)
def outstanding_report(
    db: DbSession,
    company_id: CurrentCompany,
    as_of: date | None = None,
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    q: str | None = None,
):
    return _outstanding(db, company_id, as_of, class_id, term_id, q)


@router.get("/reports/outstanding/pdf", dependencies=[can_read])
async def outstanding_report_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    as_of: date | None = None,
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    q: str | None = None,
    inline: bool = Query(default=True),
):
    def _ctx():
        report = _outstanding(db, company_id, as_of, class_id, term_id, q)
        return outstanding_ctx(db, report, company_id=company_id)

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "fees/outstanding.html", ctx)
    return pdf_response(
        pdf, f"outstanding-fees-{ctx['data'].as_of.isoformat()}.pdf", inline=inline
    )


@router.get("/reports/outstanding/xlsx", dependencies=[can_read])
def outstanding_report_xlsx(
    db: DbSession,
    company_id: CurrentCompany,
    as_of: date | None = None,
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    q: str | None = None,
):
    report = _outstanding(db, company_id, as_of, class_id, term_id, q)
    return _xlsx(*report_services.outstanding_xlsx(report))


@router.get(
    "/reports/collections", response_model=CollectionsReport, dependencies=[can_read]
)
def collections_report(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    journal_id: UUID | None = None,
):
    _check_range(date_from, date_to)
    return report_services.collections(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        journal_id=journal_id,
    )


@router.get("/reports/collections/pdf", dependencies=[can_read])
async def collections_report_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    journal_id: UUID | None = None,
    inline: bool = Query(default=True),
):
    _check_range(date_from, date_to)

    def _ctx():
        report = report_services.collections(
            db,
            company_id=company_id,
            date_from=date_from,
            date_to=date_to,
            journal_id=journal_id,
        )
        return collections_ctx(db, report, company_id=company_id)

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "fees/collections.html", ctx)
    name = f"fee-collections-{date_from.isoformat()}-{date_to.isoformat()}"
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


@router.get("/reports/collections/xlsx", dependencies=[can_read])
def collections_report_xlsx(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date,
    date_to: date,
    journal_id: UUID | None = None,
):
    _check_range(date_from, date_to)
    report = report_services.collections(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        journal_id=journal_id,
    )
    return _xlsx(*report_services.collections_xlsx(report))


# ── Reminders ─────────────────────────────────────────────────────────────────


@router.get("/reminders", response_model=Page[ReminderOut], dependencies=[can_read])
def list_reminders(
    db: DbSession,
    company_id: CurrentCompany,
    student_id: UUID | None = None,
    kind: ReminderKind | None = None,
):
    query = notice_services.reminders_query(
        db, company_id=company_id, student_id=student_id, kind=kind
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: [notice_services.reminder_out(r) for r in rows],
    )


@router.post(
    "/reminders/send", response_model=ReminderSendResult, dependencies=[can_update]
)
def send_reminders(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ReminderSendIn,
):
    """Email a reminder to the guardians of each chosen student with overdue
    bills (never past the settings' limit per bill)."""
    return notice_services.queue_manual_reminders(
        db, data.student_ids, company_id=company_id, actor_id=current_user.get_uuid()
    )


# ── Online payments (Phase 10) ────────────────────────────────────────────────

from .online_controllers import router as online_router  # noqa: E402

router.include_router(online_router)
