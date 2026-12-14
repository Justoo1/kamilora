import asyncio
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi_pagination import Page, paginate
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf
from core.validators import FieldValueError, check_date_order, field_error

from . import budgets, outstanding, reconciliation
from .models import (
    BankStatementState,
    BudgetState,
    InvoiceStatus,
    InvoiceType,
    MoveState,
    MoveType,
    PaymentState,
)
from .reports import (
    balance_sheet_report,
    cash_flow_statement_report,
    general_ledger_report,
    partner_ageing_report,
    partner_ledger_report,
    profit_and_loss_report,
    trial_balance_report,
)
from .schemas import (
    AccountCreate,
    AccountingSearchResponse,
    AccountMoveResponse,
    AccountResponse,
    AccountUpdate,
    AppliedCreditItem,
    ApplyOutstandingInput,
    AutoMatchResponse,
    BalanceSheetReport,
    BankLineSuggestions,
    BankStatementCreate,
    BankStatementLineCreate,
    BankStatementLineResponse,
    BankStatementLineUpdate,
    BankStatementListItem,
    BankStatementResponse,
    BankStatementUpdate,
    BillCreate,
    BudgetBulkDeleteResult,
    BudgetBulkIds,
    BudgetCreate,
    BudgetDuplicateIn,
    BudgetListItem,
    BudgetOption,
    BudgetReasonIn,
    BudgetResponse,
    BudgetUpdate,
    BudgetVsActualReport,
    CashFlowReport,
    CreditNoteCreate,
    CsvImportResponse,
    GeneralLedgerReport,
    InvoiceCreate,
    InvoiceListItem,
    InvoiceResponse,
    InvoiceUpdate,
    JournalCreate,
    JournalEntryInput,
    JournalItemResponse,
    JournalResponse,
    JournalUpdate,
    MatchingGroupLine,
    OutstandingCreditItem,
    OutstandingEntryResponse,
    PartnerAgeingReport,
    PartnerLedgerReport,
    PaymentCreate,
    PaymentResponse,
    ProfitAndLossReport,
    ReconcileInput,
    ReconcilePaymentInput,
    ReconciliationLogEntry,
    ResetOrCancelInput,
    ReverseInvoiceInput,
    TaxCreate,
    TaxGroupCreate,
    TaxGroupResponse,
    TaxGroupUpdate,
    TaxResponse,
    TaxUpdate,
    TrialBalanceReport,
    UnreconcileInput,
    plain_text,
)
from .services import (
    auto_match_statement,
    cancel_bill,
    cancel_credit_note,
    cancel_invoice,
    cancel_payment,
    create_account,
    create_bank_statement,
    create_bill,
    create_credit_note,
    create_invoice,
    create_journal,
    create_manual_journal_entry,
    create_statement_line,
    create_tax,
    create_tax_group,
    delete_account,
    delete_bank_statement,
    delete_bill,
    delete_credit_note,
    delete_invoice,
    delete_journal,
    delete_payment,
    delete_statement_line,
    delete_tax,
    delete_tax_group,
    get_bank_statement,
    get_bill,
    get_credit_note,
    get_invoice,
    get_journal_entry,
    get_outstanding_entries,
    get_payment,
    get_tax,
    get_tax_group,
    import_statement_csv,
    list_accounts,
    list_bank_statements,
    list_bills,
    list_credit_notes,
    list_invoices,
    list_journal_entries,
    list_journals,
    list_payments,
    list_tax_groups,
    list_taxes,
    post_bill,
    post_credit_note,
    post_invoice,
    reconcile_payment,
    reconcile_statement_line,
    register_payment,
    reset_bill_to_draft,
    reset_credit_note_to_draft,
    reset_invoice_to_draft,
    reset_statement_to_draft,
    reverse_invoice,
    search_accounting,
    undo_reconciliation,
    unreconcile_payment,
    update_account,
    update_bank_statement,
    update_bill,
    update_credit_note,
    update_invoice,
    update_journal,
    update_statement_line,
    update_tax,
    update_tax_group,
    validate_statement,
)

router = APIRouter()


# ── Shared request checks ─────────────────────────────────────────────────────

SearchQuery = Query(default=None, max_length=200, description="Search text")
SortQuery = Query(
    default=None,
    max_length=64,
    description="Column key to sort by; prefix with '-' for descending",
)


def _check_range(
    date_from: date | None,
    date_to: date | None,
    *,
    start_label: str = "From date",
    end_label: str = "To date",
    end_field: str = "date_to",
) -> None:
    """A from/to pair must not run backwards (CB-01) — a field error, not an
    empty report that looks like "no activity"."""
    try:
        check_date_order(
            date_from,
            date_to,
            start_label=start_label,
            end_label=end_label,
            end_field=end_field,
        )
    except FieldValueError as exc:
        raise field_error(exc.field, str(exc)) from exc


def _check_line_descriptions(lines) -> None:
    """A document line typed by a person needs a description (whitespace or an
    empty rich-text paragraph is not one). Documents generated by Sales,
    Purchase and Facility build their own lines and are not held to this."""
    if lines is None:
        return
    for index, line in enumerate(lines):
        if not plain_text(line.description):
            raise field_error(
                f"lines.{index}.description",
                f"Row {index + 1}: Description is required.",
            )


# ── Accounts ──────────────────────────────────────────────────────────────────


@router.post(
    "/accounts",
    response_model=AccountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a ledger account",
)
def create_account_endpoint(
    data: AccountCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounts", ["create"])),
):
    return create_account(db, data, company_id=company_id)


@router.delete(
    "/accounts/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a ledger account — blocked if referenced by any journal or invoice lines",
)
def delete_account_endpoint(
    account_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounts", ["delete"])),
):
    delete_account(db, account_id, company_id=company_id)


@router.patch(
    "/accounts/{account_id}",
    response_model=AccountResponse,
    summary="Partially update a ledger account (name, notes, is_reconcilable)",
)
def update_account_endpoint(
    account_id: UUID,
    data: AccountUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounts", ["update"])),
):
    return update_account(db, account_id, data, company_id=company_id)


@router.get(
    "/accounts",
    response_model=list[AccountResponse],
    summary="List all accounts in the chart of accounts",
)
def list_accounts_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    active: bool | None = Query(None),
    q: str | None = SearchQuery,
):
    return list_accounts(db, company_id=company_id, active=active, q=q)


# ── Journals ──────────────────────────────────────────────────────────────────


@router.post(
    "/journals",
    response_model=JournalResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an accounting journal",
)
def create_journal_endpoint(
    data: JournalCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("journals", ["create"])),
):
    return create_journal(db, data, company_id=company_id)


@router.delete(
    "/journals/{journal_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a journal — blocked if it has any invoices, entries, or payments",
)
def delete_journal_endpoint(
    journal_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("journals", ["delete"])),
):
    delete_journal(db, journal_id, company_id=company_id)


@router.patch(
    "/journals/{journal_id}",
    response_model=JournalResponse,
    summary="Partially update a journal (name, default accounts)",
)
def update_journal_endpoint(
    journal_id: UUID,
    data: JournalUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("journals", ["update"])),
):
    return update_journal(db, journal_id, data, company_id=company_id)


@router.get(
    "/journals",
    response_model=list[JournalResponse],
    summary="List all journals",
)
def list_journals_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    q: str | None = SearchQuery,
):
    return list_journals(db, company_id=company_id, q=q)


# ── Tax Groups ────────────────────────────────────────────────────────────────


@router.post(
    "/tax-groups",
    response_model=TaxGroupResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a tax group",
)
def create_tax_group_endpoint(
    data: TaxGroupCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("taxes", ["create"])),
):
    return create_tax_group(db, data, company_id=company_id)


@router.get(
    "/tax-groups",
    response_model=list[TaxGroupResponse],
    summary="List all tax groups",
)
def list_tax_groups_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    q: str | None = SearchQuery,
):
    return list_tax_groups(db, company_id=company_id, q=q)


@router.get(
    "/tax-groups/{group_id}",
    response_model=TaxGroupResponse,
    summary="Retrieve a single tax group",
)
def get_tax_group_endpoint(
    group_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_tax_group(db, group_id, company_id=company_id)


@router.patch(
    "/tax-groups/{group_id}",
    response_model=TaxGroupResponse,
    summary="Update a tax group",
)
def update_tax_group_endpoint(
    group_id: UUID,
    data: TaxGroupUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("taxes", ["update"])),
):
    return update_tax_group(db, group_id, data, company_id=company_id)


@router.delete(
    "/tax-groups/{group_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a tax group — blocked if taxes are assigned to it",
)
def delete_tax_group_endpoint(
    group_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("taxes", ["delete"])),
):
    delete_tax_group(db, group_id, company_id=company_id)


# ── Taxes ─────────────────────────────────────────────────────────────────────


@router.post(
    "/taxes",
    response_model=TaxResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a tax",
)
def create_tax_endpoint(
    data: TaxCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("taxes", ["create"])),
):
    return create_tax(db, data, company_id=company_id)


@router.get(
    "/taxes",
    response_model=list[TaxResponse],
    summary="List taxes (active only by default)",
)
def list_taxes_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    include_inactive: bool = Query(default=False),
    q: str | None = SearchQuery,
):
    return list_taxes(db, company_id=company_id, active_only=not include_inactive, q=q)


@router.get(
    "/taxes/{tax_id}",
    response_model=TaxResponse,
    summary="Retrieve a single tax",
)
def get_tax_endpoint(
    tax_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_tax(db, tax_id, company_id=company_id)


@router.patch(
    "/taxes/{tax_id}",
    response_model=TaxResponse,
    summary="Update a tax",
)
def update_tax_endpoint(
    tax_id: UUID,
    data: TaxUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("taxes", ["update"])),
):
    return update_tax(db, tax_id, data, company_id=company_id)


@router.delete(
    "/taxes/{tax_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a tax — blocked if applied to any invoice lines",
)
def delete_tax_endpoint(
    tax_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("taxes", ["delete"])),
):
    delete_tax(db, tax_id, company_id=company_id)


# ── Customer Invoices ─────────────────────────────────────────────────────────


@router.post(
    "/invoices",
    response_model=InvoiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft customer invoice",
)
def create_invoice_endpoint(
    data: InvoiceCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    _check_line_descriptions(data.lines)
    return create_invoice(db, data, company_id=company_id)


@router.get(
    "/invoices",
    response_model=Page[InvoiceListItem],
    summary="List customer invoices (paginated)",
)
def list_invoices_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    invoice_status: InvoiceStatus | None = Query(default=None, alias="status"),
    partner_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    _check_range(date_from, date_to)
    invoices = list_invoices(
        db,
        company_id=company_id,
        status_filter=invoice_status,
        partner_id=partner_id,
        invoice_type=InvoiceType.out_invoice,
        date_from=date_from,
        date_to=date_to,
        q=q,
        sort=sort,
    )
    return paginate(invoices)


@router.delete(
    "/invoices/{invoice_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a draft customer invoice — blocked if already posted or paid",
)
def delete_invoice_endpoint(
    invoice_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    delete_invoice(db, invoice_id, company_id=company_id)


@router.patch(
    "/invoices/{invoice_id}",
    response_model=InvoiceResponse,
    summary="Partially update a draft customer invoice (header fields and/or lines)",
)
def update_invoice_endpoint(
    invoice_id: UUID,
    data: InvoiceUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    _check_line_descriptions(data.lines)
    return update_invoice(db, invoice_id, data, company_id=company_id)


@router.get(
    "/invoices/{invoice_id}",
    response_model=InvoiceResponse,
    summary="Retrieve a single customer invoice with its lines",
)
def get_invoice_endpoint(
    invoice_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_invoice(db, invoice_id, company_id=company_id)


@router.post(
    "/invoices/{invoice_id}/post",
    response_model=InvoiceResponse,
    summary="Post a customer invoice — DR Accounts Receivable / CR Revenue",
)
def post_invoice_endpoint(
    invoice_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return post_invoice(db, invoice_id, company_id=company_id)


@router.post(
    "/invoices/{invoice_id}/reset-to-draft",
    response_model=InvoiceResponse,
    summary="Reset a posted/paid/reversed/cancelled invoice back to draft (Odoo's button_draft)",
)
def reset_invoice_to_draft_endpoint(
    invoice_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["update"])),
):
    return reset_invoice_to_draft(db, invoice_id, data, company_id=company_id)


@router.post(
    "/invoices/{invoice_id}/cancel",
    response_model=InvoiceResponse,
    summary="Cancel an invoice (Odoo's button_cancel — resets to draft first if posted)",
)
def cancel_invoice_endpoint(
    invoice_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    return cancel_invoice(db, invoice_id, data, company_id=company_id)


@router.post(
    "/invoices/{invoice_id}/reverse",
    response_model=InvoiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a customer credit note (out_refund) that reverses this invoice",
)
def reverse_invoice_endpoint(
    invoice_id: UUID,
    data: ReverseInvoiceInput,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return reverse_invoice(db, invoice_id, data, company_id=company_id)


# ── Outstanding credits ───────────────────────────────────────────────────────


@router.get(
    "/invoices/{invoice_id}/outstanding",
    response_model=list[OutstandingCreditItem],
    summary="Candidate unapplied payments/credit notes to settle this document",
)
def list_outstanding_credits_endpoint(
    invoice_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return outstanding.list_candidates(db, invoice_id, company_id=company_id)


@router.post(
    "/invoices/{invoice_id}/outstanding/apply",
    response_model=InvoiceResponse,
    summary="Apply one or more outstanding credits to this document",
)
def apply_outstanding_credit_endpoint(
    invoice_id: UUID,
    data: ApplyOutstandingInput,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("accounting", ["apply_outstanding"])),
):
    return outstanding.apply(
        db,
        invoice_id,
        company_id=company_id,
        line_ids=data.line_ids,
        amount=data.amount,
        user_id=current_user.get_uuid(),
    )


@router.get(
    "/invoices/{invoice_id}/reconciled",
    response_model=list[AppliedCreditItem],
    summary="Credits already applied to this document (the 'Less payment' panel)",
)
def list_applied_credits_endpoint(
    invoice_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return outstanding.list_applied(db, invoice_id, company_id=company_id)


# ── Vendor Bills ──────────────────────────────────────────────────────────────


@router.post(
    "/bills",
    response_model=InvoiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft vendor bill",
)
def create_bill_endpoint(
    data: BillCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    _check_line_descriptions(data.lines)
    return create_bill(db, data, company_id=company_id)


@router.get(
    "/bills",
    response_model=Page[InvoiceListItem],
    summary="List vendor bills (paginated)",
)
def list_bills_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    invoice_status: InvoiceStatus | None = Query(default=None, alias="status"),
    partner_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    _check_range(date_from, date_to)
    bills = list_bills(
        db,
        company_id=company_id,
        status_filter=invoice_status,
        partner_id=partner_id,
        date_from=date_from,
        date_to=date_to,
        q=q,
        sort=sort,
    )
    return paginate(bills)


@router.delete(
    "/bills/{bill_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a draft vendor bill — blocked if already posted or paid",
)
def delete_bill_endpoint(
    bill_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    delete_bill(db, bill_id, company_id=company_id)


@router.patch(
    "/bills/{bill_id}",
    response_model=InvoiceResponse,
    summary="Partially update a draft vendor bill (header fields and/or lines)",
)
def update_bill_endpoint(
    bill_id: UUID,
    data: InvoiceUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    _check_line_descriptions(data.lines)
    return update_bill(db, bill_id, data, company_id=company_id)


@router.get(
    "/bills/{bill_id}",
    response_model=InvoiceResponse,
    summary="Retrieve a single vendor bill with its lines",
)
def get_bill_endpoint(
    bill_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_bill(db, bill_id, company_id=company_id)


@router.post(
    "/bills/{bill_id}/post",
    response_model=InvoiceResponse,
    summary="Post a vendor bill — DR Expense per line / CR Accounts Payable",
)
def post_bill_endpoint(
    bill_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return post_bill(db, bill_id, company_id=company_id)


@router.post(
    "/bills/{bill_id}/reset-to-draft",
    response_model=InvoiceResponse,
    summary="Reset a posted/paid/reversed/cancelled bill back to draft (Odoo's button_draft)",
)
def reset_bill_to_draft_endpoint(
    bill_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["update"])),
):
    return reset_bill_to_draft(db, bill_id, data, company_id=company_id)


@router.post(
    "/bills/{bill_id}/cancel",
    response_model=InvoiceResponse,
    summary="Cancel a bill (Odoo's button_cancel — resets to draft first if posted)",
)
def cancel_bill_endpoint(
    bill_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    return cancel_bill(db, bill_id, data, company_id=company_id)


@router.post(
    "/bills/{bill_id}/reverse",
    response_model=InvoiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a vendor credit note (in_refund) that reverses this bill",
)
def reverse_bill_endpoint(
    bill_id: UUID,
    data: ReverseInvoiceInput,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return reverse_invoice(db, bill_id, data, company_id=company_id)


# ── Credit Notes ──────────────────────────────────────────────────────────────


@router.post(
    "/credit-notes",
    response_model=InvoiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft credit note (out_refund or in_refund)",
)
def create_credit_note_endpoint(
    data: CreditNoteCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    _check_line_descriptions(data.lines)
    return create_credit_note(db, data, company_id=company_id)


@router.get(
    "/credit-notes",
    response_model=Page[InvoiceListItem],
    summary="List credit notes (paginated)",
)
def list_credit_notes_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    invoice_status: InvoiceStatus | None = Query(default=None, alias="status"),
    partner_id: UUID | None = Query(default=None),
    invoice_type: InvoiceType | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    _check_range(date_from, date_to)
    credit_notes = list_credit_notes(
        db,
        company_id=company_id,
        status_filter=invoice_status,
        partner_id=partner_id,
        invoice_type=invoice_type,
        date_from=date_from,
        date_to=date_to,
        q=q,
        sort=sort,
    )
    return paginate(credit_notes)


@router.delete(
    "/credit-notes/{credit_note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a draft credit note — blocked if already posted or paid",
)
def delete_credit_note_endpoint(
    credit_note_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    delete_credit_note(db, credit_note_id, company_id=company_id)


@router.patch(
    "/credit-notes/{credit_note_id}",
    response_model=InvoiceResponse,
    summary="Partially update a draft credit note (header fields and/or lines)",
)
def update_credit_note_endpoint(
    credit_note_id: UUID,
    data: InvoiceUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    _check_line_descriptions(data.lines)
    return update_credit_note(db, credit_note_id, data, company_id=company_id)


@router.get(
    "/credit-notes/{credit_note_id}",
    response_model=InvoiceResponse,
    summary="Retrieve a single credit note with its lines",
)
def get_credit_note_endpoint(
    credit_note_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_credit_note(db, credit_note_id, company_id=company_id)


@router.post(
    "/credit-notes/{credit_note_id}/post",
    response_model=InvoiceResponse,
    summary="Post a credit note — generates reverse journal entry",
)
def post_credit_note_endpoint(
    credit_note_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return post_credit_note(db, credit_note_id, company_id=company_id)


@router.post(
    "/credit-notes/{credit_note_id}/reset-to-draft",
    response_model=InvoiceResponse,
    summary="Reset a posted/cancelled credit note back to draft (Odoo's button_draft)",
)
def reset_credit_note_to_draft_endpoint(
    credit_note_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["update"])),
):
    return reset_credit_note_to_draft(db, credit_note_id, data, company_id=company_id)


@router.post(
    "/credit-notes/{credit_note_id}/cancel",
    response_model=InvoiceResponse,
    summary="Cancel a credit note (Odoo's button_cancel — resets to draft first if posted)",
)
def cancel_credit_note_endpoint(
    credit_note_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    return cancel_credit_note(db, credit_note_id, data, company_id=company_id)


# ── Payments ──────────────────────────────────────────────────────────────────


@router.post(
    "/payments",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a payment — settles an invoice (DR Cash/CR AR) or bill (DR AP/CR Cash)",
)
def register_payment_endpoint(
    data: PaymentCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return register_payment(db, data, company_id=company_id)


@router.get(
    "/payments",
    response_model=Page[PaymentResponse],
    summary="List payments (paginated)",
)
def list_payments_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    partner_id: UUID | None = Query(default=None),
    invoice_id: UUID | None = Query(default=None),
    state: PaymentState | None = Query(default=None),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    payment_type: str | None = Query(default=None, pattern="^(inbound|outbound)$"),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    _check_range(date_from, date_to)
    payments = list_payments(
        db,
        company_id=company_id,
        partner_id=partner_id,
        invoice_id=invoice_id,
        state=state,
        date_from=date_from,
        date_to=date_to,
        payment_type=payment_type,
        q=q,
        sort=sort,
    )
    return paginate(payments)


@router.get(
    "/payments/{payment_id}",
    response_model=PaymentResponse,
    summary="Retrieve a single payment",
)
def get_payment_endpoint(
    payment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_payment(db, payment_id, company_id=company_id)


@router.post(
    "/payments/{payment_id}/cancel",
    response_model=PaymentResponse,
    summary="Cancel a registered payment — unreconciles it and reopens the invoice it paid",
)
def cancel_payment_endpoint(
    payment_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    return cancel_payment(db, payment_id, data, company_id=company_id)


@router.post(
    "/payments/{payment_id}/unreconcile",
    response_model=PaymentResponse,
    summary="Unreconcile a payment — frees it to be applied elsewhere; stays posted",
)
def unreconcile_payment_endpoint(
    payment_id: UUID,
    data: ResetOrCancelInput,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("accounting", ["unreconcile"])),
):
    return unreconcile_payment(
        db, payment_id, data, company_id=company_id, user_id=current_user.get_uuid()
    )


@router.post(
    "/payments/{payment_id}/reconcile",
    response_model=PaymentResponse,
    summary="Apply a free payment to an invoice — the reverse of unreconcile",
)
def reconcile_payment_endpoint(
    payment_id: UUID,
    data: ReconcilePaymentInput,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("accounting", ["apply_outstanding"])),
):
    return reconcile_payment(
        db, payment_id, data, company_id=company_id, user_id=current_user.get_uuid()
    )


@router.delete(
    "/payments/{payment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a cancelled payment",
)
def delete_payment_endpoint(
    payment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["delete"])),
):
    delete_payment(db, payment_id, company_id=company_id)


# ── Reconciliation: unreconcile, matching codes, audit log ───────────────────


@router.post(
    "/unreconcile",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a reconciliation — reopens the invoice, deletes its matching code",
)
def unreconcile_endpoint(
    data: UnreconcileInput,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("accounting", ["unreconcile"])),
):
    reconciliation.unreconcile(
        db,
        company_id=company_id,
        partial_ids=data.partial_ids,
        line_ids=data.line_ids,
        full_reconcile_id=data.full_reconcile_id,
        user_id=current_user.get_uuid(),
        reason=data.reason,
    )


@router.get(
    "/matching/{code}",
    response_model=list[MatchingGroupLine],
    summary="Resolve a matching code (e.g. 'A123') to every line it covers",
)
def resolve_matching_code_endpoint(
    code: str,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return reconciliation.resolve_matching_code(db, code, company_id=company_id)


@router.get(
    "/reconciliation-log",
    response_model=list[ReconciliationLogEntry],
    summary="Audit trail of every reconcile/unreconcile",
)
def list_reconciliation_log_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    user_id: UUID | None = Query(default=None),
    matching_code: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    return reconciliation.list_log(
        db,
        company_id=company_id,
        user_id=user_id,
        matching_code=matching_code,
        limit=limit,
        offset=offset,
    )


# ── Journal Items (line-level list, spec 5) ──────────────────────────────────


@router.get(
    "/journal-items",
    response_model=Page[JournalItemResponse],
    summary="List journal items (paginated) — the Matching column/filter, Unreconciled redefined",
)
def list_journal_items_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    account_id: UUID | None = Query(default=None),
    partner_id: UUID | None = Query(default=None),
    journal_id: UUID | None = Query(default=None),
    state: str | None = Query(default=None, pattern="^(posted|draft|all)$"),
    matching: str | None = Query(default=None, max_length=20),
    unreconciled: bool = Query(default=False),
    receivable: bool = Query(default=False),
    payable: bool = Query(default=False),
    overdue: bool = Query(default=False),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    _check_range(date_from, date_to)
    items = reconciliation.list_journal_items(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        account_id=account_id,
        partner_id=partner_id,
        journal_id=journal_id,
        state=state,
        matching=matching,
        unreconciled=unreconciled,
        receivable=receivable,
        payable=payable,
        overdue=overdue,
        q=q,
        sort=sort,
    )
    return paginate(items)


@router.get(
    "/journal-items/{line_id}",
    response_model=JournalItemResponse,
    summary="Retrieve a single journal item",
)
def get_journal_item_endpoint(
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return reconciliation.get_journal_item(db, line_id, company_id=company_id)


@router.get(
    "/journal-items/{line_id}/matching-group",
    response_model=list[MatchingGroupLine],
    summary="Every line transitively connected to this one through a partial",
)
def get_journal_item_matching_group_endpoint(
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return reconciliation.get_group(db, company_id=company_id, line_ids={line_id})


# ── Journal Entries ───────────────────────────────────────────────────────────


@router.get(
    "/journal-entries",
    response_model=Page[AccountMoveResponse],
    summary="List journal entries (paginated)",
)
def list_journal_entries_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    move_type: MoveType | None = Query(default=None),
    move_state: MoveState | None = Query(default=None, alias="state"),
    partner_id: UUID | None = Query(default=None),
    journal_id: UUID | None = Query(default=None),
    exclude_journal_id: UUID | None = Query(default=None),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    entries = list_journal_entries(
        db,
        company_id=company_id,
        move_type=move_type,
        state=move_state,
        partner_id=partner_id,
        journal_id=journal_id,
        exclude_journal_id=exclude_journal_id,
        q=q,
        sort=sort,
    )
    return paginate(entries)


@router.get(
    "/journal-entries/{move_id}",
    response_model=AccountMoveResponse,
    summary="Retrieve a journal entry with its debit/credit lines",
)
def get_journal_entry_endpoint(
    move_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_journal_entry(db, move_id, company_id=company_id)


@router.post(
    "/journal-entries",
    response_model=AccountMoveResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and post a miscellaneous journal entry",
)
def create_journal_entry_endpoint(
    data: JournalEntryInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("journal_entries", ["create"])),
):
    move = create_manual_journal_entry(
        db, data, company_id=company_id, allow_archived=False
    )
    db.commit()
    db.refresh(move)
    return get_journal_entry(db, move.id, company_id=company_id)


# ── Bank Reconciliation ───────────────────────────────────────────────────────


@router.post(
    "/bank-statements",
    response_model=BankStatementResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a bank statement",
)
def create_bank_statement_endpoint(
    data: BankStatementCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["create"])),
):
    return create_bank_statement(db, data, company_id=company_id)


@router.get(
    "/bank-statements",
    response_model=Page[BankStatementListItem],
    summary="List bank statements (paginated)",
)
def list_bank_statements_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    journal_id: UUID | None = Query(default=None),
    state: BankStatementState | None = Query(default=None),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    stmts = list_bank_statements(
        db,
        company_id=company_id,
        journal_id=journal_id,
        state=state,
        q=q,
        sort=sort,
    )
    return paginate(stmts)


@router.get(
    "/bank-statements/outstanding",
    response_model=list[OutstandingEntryResponse],
    summary="Get unreconciled GL entries for a bank/cash journal",
)
def get_outstanding_entries_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    journal_id: UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
):
    _check_range(date_from, date_to)
    return get_outstanding_entries(
        db,
        journal_id,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )


@router.get(
    "/bank-statements/{stmt_id}",
    response_model=BankStatementResponse,
    summary="Retrieve a bank statement with all lines",
)
def get_bank_statement_endpoint(
    stmt_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_bank_statement(db, stmt_id, company_id=company_id)


@router.patch(
    "/bank-statements/{stmt_id}",
    response_model=BankStatementResponse,
    summary="Update a draft/open bank statement header",
)
def update_bank_statement_endpoint(
    stmt_id: UUID,
    data: BankStatementUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["update"])),
):
    return update_bank_statement(db, stmt_id, data, company_id=company_id)


@router.delete(
    "/bank-statements/{stmt_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a draft bank statement",
)
def delete_bank_statement_endpoint(
    stmt_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["delete"])),
):
    delete_bank_statement(db, stmt_id, company_id=company_id)


@router.post(
    "/bank-statements/{stmt_id}/import-csv",
    response_model=CsvImportResponse,
    summary="Import bank statement lines from a CSV file",
)
async def import_csv_endpoint(
    stmt_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["create", "update"])),
    file: UploadFile = File(...),
):
    content = await file.read()
    result = import_statement_csv(db, stmt_id, content, company_id=company_id)
    return result


@router.post(
    "/bank-statements/{stmt_id}/lines",
    response_model=BankStatementLineResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Manually add a line to a bank statement",
)
def create_statement_line_endpoint(
    stmt_id: UUID,
    data: BankStatementLineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["create"])),
):
    return create_statement_line(db, stmt_id, data, company_id=company_id)


@router.patch(
    "/bank-statements/lines/{line_id}",
    response_model=BankStatementLineResponse,
    summary="Update an unreconciled bank statement line",
)
def update_statement_line_endpoint(
    line_id: UUID,
    data: BankStatementLineUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["update"])),
):
    return update_statement_line(db, line_id, data, company_id=company_id)


@router.delete(
    "/bank-statements/lines/{line_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an unreconciled bank statement line",
)
def delete_statement_line_endpoint(
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["delete"])),
):
    delete_statement_line(db, line_id, company_id=company_id)


@router.post(
    "/bank-statements/lines/{line_id}/reconcile",
    response_model=BankStatementLineResponse,
    summary="Manually reconcile a statement line against GL entries",
)
def reconcile_line_endpoint(
    line_id: UUID,
    data: ReconcileInput,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["update"])),
):
    return reconcile_statement_line(db, line_id, data, company_id=company_id)


@router.delete(
    "/bank-statements/lines/{line_id}/reconcile",
    response_model=BankStatementLineResponse,
    summary="Undo reconciliation for a statement line",
)
def undo_reconciliation_endpoint(
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["delete"])),
):
    return undo_reconciliation(db, line_id, company_id=company_id)


@router.post(
    "/bank-statements/{stmt_id}/auto-match",
    response_model=AutoMatchResponse,
    summary="Auto-match statement lines to outstanding GL entries by amount/date",
)
def auto_match_endpoint(
    stmt_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["create"])),
):
    return auto_match_statement(db, stmt_id, company_id=company_id)


@router.get(
    "/bank-statements/{stmt_id}/suggestions",
    response_model=list[BankLineSuggestions],
    summary="Ranked match suggestions, with reasons, for the lines auto-match left open",
)
def bank_match_suggestions_endpoint(
    stmt_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["read"])),
):
    """Suggestions only: matching stays the reconcile call, made by a person."""
    from .bank_suggestions import suggest_matches

    return suggest_matches(db, stmt_id, company_id=company_id)


@router.post(
    "/bank-statements/{stmt_id}/validate",
    response_model=BankStatementResponse,
    summary="Validate (close) a fully-reconciled bank statement",
)
def validate_statement_endpoint(
    stmt_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["update"])),
):
    return validate_statement(db, stmt_id, company_id=company_id)


@router.post(
    "/bank-statements/{stmt_id}/reset",
    response_model=BankStatementResponse,
    summary="Reset an open bank statement back to draft",
)
def reset_statement_endpoint(
    stmt_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("bank_reconciliation", ["update"])),
):
    return reset_statement_to_draft(db, stmt_id, company_id=company_id)


# ── Global Search ──────────────────────────────────────────────────────────────


@router.get(
    "/search",
    response_model=AccountingSearchResponse,
    summary="Cross-entity quick search (invoices, bills, credit notes, accounts, journals, partners)",
)
def search_accounting_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str = Query(..., min_length=1, max_length=200, description="Search term"),
    limit: int = Query(default=5, ge=1, le=20, description="Max hits per category"),
    _=Depends(require_permission("accounting", ["read"])),
):
    results = search_accounting(db, company_id=company_id, q=q, limit=limit)
    return AccountingSearchResponse(results=results)


# ── Reports ───────────────────────────────────────────────────────────────────


@router.get(
    "/reports/general-ledger",
    response_model=GeneralLedgerReport,
    summary="General ledger — per-account transaction listing with running balance",
)
def get_general_ledger(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    account_ids: list[UUID] | None = Query(default=None),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    return general_ledger_report(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        account_ids=account_ids,
    )


@router.get(
    "/reports/trial-balance",
    response_model=TrialBalanceReport,
    summary="Trial balance — opening, period, and closing debit/credit per account",
)
def get_trial_balance(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    return trial_balance_report(
        db, company_id=company_id, date_from=date_from, date_to=date_to
    )


@router.get(
    "/reports/balance-sheet",
    response_model=BalanceSheetReport,
    summary="Balance sheet — assets, liabilities, and equity at a given date",
)
def get_balance_sheet(
    as_of_date: date,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["read"])),
):
    return balance_sheet_report(db, company_id=company_id, as_of_date=as_of_date)


@router.get(
    "/reports/profit-and-loss",
    response_model=ProfitAndLossReport,
    summary="Profit and loss — income vs expenses for a period",
)
def get_profit_and_loss(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    return profit_and_loss_report(
        db, company_id=company_id, date_from=date_from, date_to=date_to
    )


@router.get(
    "/reports/partner-ageing",
    response_model=PartnerAgeingReport,
    summary="Partner ageing — outstanding invoices bucketed by days overdue",
)
def get_partner_ageing(
    as_of_date: date,
    db: DbSession,
    company_id: CurrentCompany,
    report_type: Literal["receivable", "payable"] = Query(default="receivable"),
    partner_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, as_of_date, end_label="As of date", end_field="as_of_date")
    return partner_ageing_report(
        db,
        company_id=company_id,
        as_of_date=as_of_date,
        report_type=report_type,
        partner_id=partner_id,
        date_from=date_from,
    )


@router.get(
    "/reports/cash-flow",
    response_model=CashFlowReport,
    summary="Cash flow statement — cash inflows and outflows via cash/bank journals",
)
def get_cash_flow(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    return cash_flow_statement_report(
        db, company_id=company_id, date_from=date_from, date_to=date_to
    )


@router.get(
    "/reports/partner-ledger",
    response_model=PartnerLedgerReport,
    summary="Partner ledger — per-partner transaction listing with running balance",
)
def get_partner_ledger(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    partner_id: UUID | None = Query(default=None),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    return partner_ledger_report(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        partner_id=partner_id,
    )


# ── Budgets ───────────────────────────────────────────────────────────────────
# Static paths (``/budgets/bulk-delete``) before ``/budgets/{budget_id}``.

_budget_read = Depends(require_permission("budgets", ["read"]))
_budget_create = Depends(require_permission("budgets", ["create"]))
_budget_update = Depends(require_permission("budgets", ["update"]))
_budget_delete = Depends(require_permission("budgets", ["delete"]))
_budget_approve = Depends(require_permission("budgets", ["approve"]))


@router.get(
    "/budgets",
    response_model=Page[BudgetListItem],
    summary="List budgets (paginated; search, state filter, sort)",
    dependencies=[_budget_read],
)
def list_budgets_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    state: BudgetState | None = Query(default=None),
    q: str | None = SearchQuery,
    sort: str | None = SortQuery,
):
    query = budgets.budgets_query(
        db, company_id=company_id, q=q, state=state, sort=sort
    )
    return paginate_query(db, query, transformer=budgets.list_rows)


@router.post(
    "/budgets",
    response_model=BudgetResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft budget with its lines",
    dependencies=[_budget_create],
)
def create_budget_endpoint(
    data: BudgetCreate, db: DbSession, company_id: CurrentCompany
):
    return budgets.create_budget(db, data, company_id=company_id)


@router.get(
    "/budgets/options",
    response_model=list[BudgetOption],
    summary="Every budget, newest first, for a picker",
    dependencies=[_budget_read],
)
def budget_options_endpoint(db: DbSession, company_id: CurrentCompany):
    return budgets.budget_options(db, company_id=company_id)


@router.post(
    "/budgets/bulk-delete",
    response_model=BudgetBulkDeleteResult,
    summary="Delete several draft budgets; the others are listed with the reason",
    dependencies=[_budget_delete],
)
def bulk_delete_budgets_endpoint(
    data: BudgetBulkIds, db: DbSession, company_id: CurrentCompany
):
    return budgets.bulk_delete_budgets(db, data.ids, company_id=company_id)


@router.get(
    "/budgets/{budget_id}",
    response_model=BudgetResponse,
    summary="Retrieve a budget with its lines",
    dependencies=[_budget_read],
)
def get_budget_endpoint(budget_id: UUID, db: DbSession, company_id: CurrentCompany):
    return budgets.get_budget(db, budget_id, company_id=company_id)


@router.patch(
    "/budgets/{budget_id}",
    response_model=BudgetResponse,
    summary="Update a draft budget (header and/or all its lines)",
    dependencies=[_budget_update],
)
def update_budget_endpoint(
    budget_id: UUID, data: BudgetUpdate, db: DbSession, company_id: CurrentCompany
):
    return budgets.update_budget(db, budget_id, data, company_id=company_id)


@router.delete(
    "/budgets/{budget_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a draft budget",
    dependencies=[_budget_delete],
)
def delete_budget_endpoint(budget_id: UUID, db: DbSession, company_id: CurrentCompany):
    budgets.delete_budget(db, budget_id, company_id=company_id)


@router.post(
    "/budgets/{budget_id}/approve",
    response_model=BudgetResponse,
    summary="Approve a draft budget (locks it)",
    dependencies=[_budget_approve],
)
def approve_budget_endpoint(budget_id: UUID, db: DbSession, company_id: CurrentCompany):
    return budgets.approve_budget(db, budget_id, company_id=company_id)


@router.post(
    "/budgets/{budget_id}/reset-to-draft",
    response_model=BudgetResponse,
    summary="Set an approved or cancelled budget back to draft, with a reason",
    dependencies=[_budget_approve],
)
def reset_budget_to_draft_endpoint(
    budget_id: UUID, data: BudgetReasonIn, db: DbSession, company_id: CurrentCompany
):
    return budgets.reset_budget_to_draft(
        db, budget_id, company_id=company_id, reason=data.reason
    )


@router.post(
    "/budgets/{budget_id}/cancel",
    response_model=BudgetResponse,
    summary="Cancel a draft or approved budget",
    dependencies=[_budget_approve],
)
def cancel_budget_endpoint(budget_id: UUID, db: DbSession, company_id: CurrentCompany):
    return budgets.cancel_budget(db, budget_id, company_id=company_id)


@router.post(
    "/budgets/{budget_id}/duplicate",
    response_model=BudgetResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Copy a budget's lines into a new draft for another period",
    dependencies=[_budget_create],
)
def duplicate_budget_endpoint(
    budget_id: UUID,
    data: BudgetDuplicateIn,
    db: DbSession,
    company_id: CurrentCompany,
):
    return budgets.duplicate_budget(db, budget_id, data, company_id=company_id)


@router.get(
    "/budgets/{budget_id}/report",
    response_model=BudgetVsActualReport,
    summary="Budget vs actual — each line against posted actuals in the range",
    dependencies=[_budget_read],
)
def get_budget_report_endpoint(
    budget_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    as_of_date: date | None = Query(default=None),
):
    return budgets.budget_report(
        db, budget_id, company_id=company_id, as_of_date=as_of_date
    )


# ── PDF report endpoints ──────────────────────────────────────────────────────

from .report_contexts import (  # noqa: E402
    balance_sheet_ctx,
    budget_vs_actual_ctx,
    cash_flow_ctx,
    general_ledger_ctx,
    invoice_pdf_ctx,
    partner_ageing_ctx,
    partner_ledger_ctx,
    payment_receipt_ctx,
    profit_and_loss_ctx,
    trial_balance_ctx,
)


@router.get("/reports/general-ledger/pdf", summary="General ledger PDF")
async def get_general_ledger_pdf(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    account_ids: list[UUID] | None = Query(default=None),
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        general_ledger_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        account_ids=account_ids,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/general_ledger.html", ctx)
    return pdf_response(pdf, f"general-ledger-{date_from}-{date_to}.pdf", inline=inline)


@router.get("/reports/trial-balance/pdf", summary="Trial balance PDF")
async def get_trial_balance_pdf(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        trial_balance_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/trial_balance.html", ctx)
    return pdf_response(pdf, f"trial-balance-{date_from}-{date_to}.pdf", inline=inline)


@router.get("/reports/balance-sheet/pdf", summary="Balance sheet PDF")
async def get_balance_sheet_pdf(
    as_of_date: date,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    ctx = await asyncio.to_thread(
        balance_sheet_ctx,
        db,
        company_id=company_id,
        as_of_date=as_of_date,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/balance_sheet.html", ctx)
    return pdf_response(pdf, f"balance-sheet-{as_of_date}.pdf", inline=inline)


@router.get("/reports/profit-and-loss/pdf", summary="Profit and loss PDF")
async def get_profit_and_loss_pdf(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        profit_and_loss_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/profit_and_loss.html", ctx)
    return pdf_response(
        pdf, f"profit-and-loss-{date_from}-{date_to}.pdf", inline=inline
    )


@router.get("/reports/partner-ageing/pdf", summary="Partner ageing PDF")
async def get_partner_ageing_pdf(
    as_of_date: date,
    db: DbSession,
    company_id: CurrentCompany,
    report_type: Literal["receivable", "payable"] = Query(default="receivable"),
    partner_id: UUID | None = Query(default=None),
    date_from: date | None = Query(default=None),
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, as_of_date, end_label="As of date", end_field="as_of_date")
    ctx = await asyncio.to_thread(
        partner_ageing_ctx,
        db,
        company_id=company_id,
        as_of_date=as_of_date,
        report_type=report_type,
        partner_id=partner_id,
        date_from=date_from,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/partner_ageing.html", ctx)
    return pdf_response(pdf, f"partner-ageing-{as_of_date}.pdf", inline=inline)


@router.get("/reports/cash-flow/pdf", summary="Cash flow statement PDF")
async def get_cash_flow_pdf(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        cash_flow_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/cash_flow.html", ctx)
    return pdf_response(pdf, f"cash-flow-{date_from}-{date_to}.pdf", inline=inline)


@router.get("/reports/partner-ledger/pdf", summary="Partner ledger PDF")
async def get_partner_ledger_pdf(
    date_from: date,
    date_to: date,
    db: DbSession,
    company_id: CurrentCompany,
    partner_id: UUID | None = Query(default=None),
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    _check_range(date_from, date_to)
    ctx = await asyncio.to_thread(
        partner_ledger_ctx,
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        partner_id=partner_id,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/partner_ledger.html", ctx)
    return pdf_response(pdf, f"partner-ledger-{date_from}-{date_to}.pdf", inline=inline)


@router.get("/budgets/{budget_id}/report/pdf", summary="Budget vs actual PDF")
async def get_budget_report_pdf(
    budget_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    as_of_date: date | None = Query(default=None),
    inline: bool = Query(default=True),
    _=Depends(require_permission("budgets", ["read"])),
):
    ctx = await asyncio.to_thread(
        budget_vs_actual_ctx,
        db,
        company_id=company_id,
        budget_id=budget_id,
        as_of_date=as_of_date,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/budget_vs_actual.html", ctx)
    data = ctx["data"]
    return pdf_response(
        pdf,
        f"budget-vs-actual-{ctx['file_slug']}-{data['as_of_date']}.pdf",
        inline=inline,
    )


@router.get("/invoices/{invoice_id}/pdf", summary="Invoice / bill / credit note PDF")
async def get_invoice_pdf(
    invoice_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    ctx = await asyncio.to_thread(
        invoice_pdf_ctx,
        db,
        company_id=company_id,
        invoice_id=invoice_id,
    )
    number = ctx["invoice"].get("number") or str(invoice_id)
    safe_name = number.replace("/", "-")
    pdf = await asyncio.to_thread(render_pdf, "accounting/invoice.html", ctx)
    return pdf_response(pdf, f"invoice-{safe_name}.pdf", inline=inline)


@router.get("/payments/{payment_id}/pdf", summary="Payment receipt PDF")
async def get_payment_pdf(
    payment_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    inline: bool = Query(default=True),
    _=Depends(require_permission("accounting", ["read"])),
):
    ctx = await asyncio.to_thread(
        payment_receipt_ctx,
        db,
        company_id=company_id,
        payment_id=payment_id,
    )
    pdf = await asyncio.to_thread(render_pdf, "accounting/payment_receipt.html", ctx)
    return pdf_response(pdf, f"payment-{payment_id}.pdf", inline=inline)
