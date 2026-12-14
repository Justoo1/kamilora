"""Payslips to employees: email each employee their payslip (PDF) when a pay
run is posted, and on "Email payslips" for the ones not sent yet.

Only when an administrator has "Payslips to employees" switched on
(``core.email_settings.PAYROLL_PAYSLIPS``). The address is the employee's
work email, else their personal email. A payslip's ``emailed_at`` is stamped
once it has gone, so a payslip is emailed at most once; computing a reopened
run again clears the stamp only on a payslip whose figures changed (the
corrected payslip goes out when the run is posted again). Rendering and
sending run in the Celery task ``app.tasks.payroll.email_payslips``.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.hr.models import Employee
from core.email_settings import PAYROLL_PAYSLIPS, email_enabled

from ..models import PayPayslip, PayRun, RunState
from ..schemas import EmailResult
from .common import post_note

_log = logging.getLogger(__name__)


def employee_address(emp: Employee | None) -> str | None:
    if emp is None:
        return None
    for value in (emp.work_email, emp.personal_email):
        address = (value or "").strip()
        if address:
            return address
    return None


def _addresses(db: Session, employee_ids: list[UUID]) -> dict[UUID, str]:
    if not employee_ids:
        return {}
    out = {}
    for emp in db.query(Employee).filter(Employee.id.in_(employee_ids)):
        address = employee_address(emp)
        if address:
            out[emp.id] = address
    return out


def queue_payslips(db: Session, run: PayRun, *, company_id: UUID) -> EmailResult:
    """Queue the payslips of a posted or paid run that have not been emailed.
    Notes on the run the employees with no email address."""
    if run.state not in (RunState.posted, RunState.paid) or not email_enabled(
        PAYROLL_PAYSLIPS, company_id, db=db
    ):
        return EmailResult(queued=0, no_address=0)
    pending = [s for s in run.payslips if s.emailed_at is None]
    addresses = _addresses(db, [s.employee_id for s in pending])
    with_address = [s for s in pending if s.employee_id in addresses]
    without = [s for s in pending if s.employee_id not in addresses]
    if without:
        names = ", ".join(sorted(s.employee_name for s in without))
        post_note(
            db,
            res_model=PayRun.__chatter_model__,
            res_id=run.id,
            company_id=company_id,
            actor_id=None,
            body=f"No email address for: {names}. Their payslips were not emailed.",
        )
    if with_address:
        from tasks.payroll import email_payslips

        email_payslips.delay([str(s.id) for s in with_address], str(company_id))
    return EmailResult(queued=len(with_address), no_address=len(without))


def payslip_email(*, employee: str, month: str, company: str) -> str:
    """The email body. Every value is escaped: names are typed by people."""
    e = html.escape
    return f"""
    <div style="font-family: sans-serif; max-width: 480px;">
      <p>Dear {e(employee)},</p>
      <p>Please find attached your payslip for <strong>{e(month)}</strong>.</p>
      <p>If anything on it looks wrong, please contact the payroll office.</p>
      <p>{e(company)}</p>
    </div>
    """


def payslip_filename(name: str, month: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", f"payslip-{name}-{month}".lower()).strip("-")
    return f"{slug}.pdf"


def send_payslips(db: Session, payslip_ids: list[UUID], company_id: UUID) -> int:
    """Render and email each payslip; stamp each once sent. Returns how many
    went. Runs in the worker."""
    from core.mail_engines import send_email
    from core.report_engine import render_pdf

    from ..report_contexts import payslips_pdf_ctx

    if not email_enabled(PAYROLL_PAYSLIPS, company_id, db=db):
        return 0
    company = db.get(Company, company_id)
    company_name = (company.company_name if company else None) or "Payroll"
    sent_by_run: dict[UUID, list[str]] = {}
    for payslip_id in payslip_ids:
        slip = (
            db.query(PayPayslip)
            .filter(
                PayPayslip.id == payslip_id,
                PayPayslip.company_id == company_id,
                PayPayslip.emailed_at.is_(None),
            )
            .with_for_update(of=PayPayslip)
            .first()
        )
        if slip is None:
            db.rollback()
            continue
        run = slip.run
        if run.state not in (RunState.posted, RunState.paid):
            db.rollback()
            continue
        address = _addresses(db, [slip.employee_id]).get(slip.employee_id)
        if not address:
            db.rollback()
            continue
        try:
            pdf = render_pdf(
                "payroll/payslip.html",
                payslips_pdf_ctx(db, company_id=company_id, run=run, slips=[slip]),
            )
            month = f"{run.period:%B %Y}"
            send_email(
                to=address,
                subject=f"Your payslip for {month}",
                html_body=payslip_email(
                    employee=slip.employee_name, month=month, company=company_name
                ),
                attachments=[
                    {
                        "filename": payslip_filename(slip.employee_name, month),
                        "content": list(pdf),
                    }
                ],
            )
            slip.emailed_at = datetime.now(UTC)
            db.commit()
        except Exception:
            db.rollback()
            _log.exception("payroll: payslip %s not emailed", payslip_id)
            continue
        sent_by_run.setdefault(run.id, []).append(slip.employee_name)
    for run_id, names in sent_by_run.items():
        n = len(names)
        post_note(
            db,
            res_model=PayRun.__chatter_model__,
            res_id=run_id,
            company_id=company_id,
            actor_id=None,
            body=(
                f"Payslips emailed to {n} employee{'s' if n != 1 else ''}: "
                f"{', '.join(sorted(names))}."
            ),
        )
    return sum(len(v) for v in sent_by_run.values())
