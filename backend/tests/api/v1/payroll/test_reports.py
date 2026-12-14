"""Payslip PDFs, the PAYE / SSNIT / bank reports, and emailing payslips."""

import io
from unittest.mock import patch

import pytest
from openpyxl import load_workbook

from api.v1.payroll.models import PayPayslip
from core.email_settings import PAYROLL_PAYSLIPS
from tests.api.v1.payroll.conftest import (
    P,
    new_profile,
    new_run,
    run_action,
    setup_accounts,
    thread,
)


@pytest.fixture
def computed(client, pay_admin, employee):
    """A computed February 2026 run: Ama Owusu (bank, work email) on basic
    3,000 and Kofi Mensah (mobile money, personal email only) on 2,000;
    Yaw Boateng (cash) has no email address."""
    h = pay_admin["headers"]
    new_profile(
        client,
        h,
        employee("Ama", "Owusu", work_email="ama@work.example").id,
        "3000.00",
        ssnit_number="C000000000001",
    )
    new_profile(
        client,
        h,
        employee("Kofi", "Mensah", personal_email="kofi@home.example").id,
        "2000.00",
        payment_method="mobile_money",
        mobile_money_number="0241234567",
    )
    new_profile(
        client, h, employee("Yaw", "Boateng").id, "1500.00", payment_method="cash"
    )
    run = new_run(client, h)
    return run_action(client, h, run["id"], "compute")


def _rows(content):
    ws = load_workbook(io.BytesIO(content)).active
    return [list(r) for r in ws.iter_rows(values_only=True)]


def test_payslip_pdfs(client, pay_user, computed):
    h = pay_user["headers"]
    r = client.get(f"{P}/runs/{computed['id']}/pdf?inline=false", headers=h)
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    assert "payslips-february-2026.pdf" in r.headers["content-disposition"]

    slip = computed["payslips"][0]
    r = client.get(
        f"{P}/runs/{computed['id']}/payslips/{slip['id']}/pdf?inline=false", headers=h
    )
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    assert "payslip-ama-owusu-february-2026.pdf" in r.headers["content-disposition"]


def test_paye_and_ssnit_reports(client, pay_user, computed):
    h = pay_user["headers"]
    for kind in ("paye", "ssnit"):
        r = client.get(f"{P}/runs/{computed['id']}/reports/{kind}/pdf", headers=h)
        assert r.status_code == 200, (kind, r.text)
        assert r.content.startswith(b"%PDF")

    r = client.get(f"{P}/runs/{computed['id']}/reports/paye/xlsx", headers=h)
    assert r.status_code == 200, r.text
    rows = _rows(r.content)
    assert rows[0][0] == "PAYE schedule — February 2026 (draft figures)"
    assert rows[1][1:] == [
        "Employee",
        "TIN / Ghana Card",
        "Basic salary",
        "Allowances",
        "Taxable income",
        "PAYE",
    ]
    by_name = {row[1]: row for row in rows[2:-1]}
    # Ama: taxable 2,835.00, PAYE 386.88 (test_calculation).
    assert by_name["Ama Owusu"][5:] == [2835, 386.88]
    # Total PAYE: Ama 386.88; Kofi taxable 1,890 → 18.50 + 1,160 @ 17.5%
    # (203.00) = 221.50; Yaw taxable 1,417.50 → 18.50 + 687.50 @ 17.5%
    # (120.3125 → 120.31) = 138.81. 386.88 + 221.50 + 138.81 = 747.19.
    assert rows[-1][1] == "Total"
    assert float(rows[-1][6]) == pytest.approx(747.19)

    r = client.get(f"{P}/runs/{computed['id']}/reports/ssnit/xlsx", headers=h)
    rows = _rows(r.content)
    assert rows[1][5:] == [
        "Employee 5.5%",
        "Employer 13%",
        "Total",
        "Tier 1 13.5%",
        "Tier 2 5%",
    ]
    ama = next(row for row in rows if row[1] == "Ama Owusu")
    assert ama[2] == "C000000000001"
    assert [float(v) for v in ama[5:]] == [165, 390, 555, 405, 150]


def test_bank_payment_list(client, pay_user, computed):
    r = client.get(
        f"{P}/runs/{computed['id']}/reports/bank/xlsx", headers=pay_user["headers"]
    )
    assert r.status_code == 200, r.text
    assert "bank-payment-list-february-2026.xlsx" in r.headers["content-disposition"]
    rows = _rows(r.content)
    by_name = {row[1]: row for row in rows[2:-1]}
    assert by_name["Ama Owusu"][2:6] == ["Bank", "GCB Bank", "Accra Main", "1234567890"]
    assert by_name["Kofi Mensah"][2:6] == ["Mobile money", None, None, "0241234567"]
    assert by_name["Yaw Boateng"][2:6] == ["Cash", None, None, None]
    assert float(by_name["Ama Owusu"][6]) == pytest.approx(2448.12)


def _switch(db, company_id, enabled):
    from api.v1.company.models import EmailNotificationSetting

    db.query(EmailNotificationSetting).filter(
        EmailNotificationSetting.company_id == company_id,
        EmailNotificationSetting.category == PAYROLL_PAYSLIPS,
    ).delete()
    db.add(
        EmailNotificationSetting(
            company_id=company_id, category=PAYROLL_PAYSLIPS, enabled=enabled
        )
    )
    db.commit()


@pytest.fixture
def sent():
    with patch("core.mail_engines.send_email") as send:
        yield send


def test_posting_emails_each_payslip_once(
    client, db, company, pay_admin, computed, sent
):
    _switch(db, company.id, True)
    h = pay_admin["headers"]
    setup_accounts(client, h)
    run = run_action(client, h, computed["id"], "post")
    calls = {c.kwargs["to"]: c.kwargs for c in sent.call_args_list}
    assert sorted(calls) == ["ama@work.example", "kofi@home.example"]
    ama = calls["ama@work.example"]
    assert ama["subject"] == "Your payslip for February 2026"
    attachment = ama["attachments"][0]
    assert attachment["filename"] == "payslip-ama-owusu-february-2026.pdf"
    assert bytes(attachment["content"]).startswith(b"%PDF")

    run = client.get(f"{P}/runs/{run['id']}", headers=h).json()
    stamped = {s["employee"]["name"]: s["emailed_at"] for s in run["payslips"]}
    assert stamped["Ama Owusu"] and stamped["Kofi Mensah"]
    assert stamped["Yaw Boateng"] is None
    trail = thread(client, h, "pay_runs", run["id"])
    assert "No email address for: Yaw Boateng." in trail
    assert "Payslips emailed to 2 employees: Ama Owusu, Kofi Mensah." in trail

    # Emailing again sends nothing new.
    sent.reset_mock()
    r = client.post(f"{P}/runs/{run['id']}/email", headers=h)
    assert r.json() == {"queued": 0, "no_address": 1}
    assert sent.call_count == 0

    # Reopen and post again with nothing changed: no second email.
    run_action(client, h, run["id"], "reopen", {"reason": "Check"})
    run_action(client, h, run["id"], "compute")
    run_action(client, h, run["id"], "post")
    assert sent.call_count == 0
    assert (
        db.query(PayPayslip)
        .filter(PayPayslip.run_id == run["id"], PayPayslip.emailed_at.isnot(None))
        .count()
        == 2
    )


def test_switched_off_sends_nothing(client, db, company, pay_admin, computed, sent):
    _switch(db, company.id, False)
    h = pay_admin["headers"]
    setup_accounts(client, h)
    run = run_action(client, h, computed["id"], "post")
    assert run["emails_enabled"] is False
    assert sent.call_count == 0
    r = client.post(f"{P}/runs/{run['id']}/email", headers=h)
    assert r.status_code == 409
    assert "switched off" in r.text


def test_draft_cant_be_emailed(client, db, company, pay_admin, computed):
    _switch(db, company.id, True)
    r = client.post(f"{P}/runs/{computed['id']}/email", headers=pay_admin["headers"])
    assert r.status_code == 409
