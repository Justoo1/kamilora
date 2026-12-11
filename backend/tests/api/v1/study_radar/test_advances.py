"""Customer advances: money held before it is earned (spec 9.3).

The legacy system had no notion of this at all. It inferred "deferred revenue"
from ``invoiced > recognised``, which is a different fact — that a study was
billed ahead of the work, not that a sponsor's cash is sitting against it. The
two diverge constantly, and only one of them is a liability somebody owes back.

What is tested here is mostly the money moving correctly: the receipt lands in a
liability rather than income, an application credits the right account, and the
balance cannot be overdrawn.
"""

from datetime import date
from decimal import Decimal

import pytest

TODAY = date(2026, 6, 15)


def _study(client, headers, sponsor_partner, *, value="100000.00"):
    study = client.post(
        "/study_radar/studies",
        headers=headers,
        json={"title": "Advance study", "sponsor_id": str(sponsor_partner.id)},
    )
    assert study.status_code == 201, study.text
    study = study.json()
    client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"financials": {"base_study_value": value}},
    )
    return study


def _advance(client, headers, ledger, study_id, amount="30000.00"):
    response = client.post(
        "/study_radar/advances",
        headers=headers,
        json={
            "study_id": study_id,
            "amount": amount,
            "received_date": TODAY.isoformat(),
            "reference": "Wire 4471",
            "bank_account_id": ledger["bank_account_id"],
            "liability_account_id": ledger["liability_account_id"],
            "journal_id": ledger["bank_journal_id"],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _billed_invoice(client, headers, ledger, study_id):
    """Generate the schedule and bill its first container, posted."""
    containers = client.post(
        f"/study_radar/studies/{study_id}/invoice-schedule/generate",
        headers=headers,
        json={},
    )
    assert containers.status_code == 200, containers.text
    first = containers.json()[0]

    raised = client.post(
        f"/study_radar/studies/{study_id}/invoices",
        headers=headers,
        json={
            "journal_id": ledger["journal_id"],
            "account_id": ledger["revenue_account_id"],
            "invoice_date": TODAY.isoformat(),
            "container_ids": [first["id"]],
        },
    )
    assert raised.status_code == 201, raised.text
    return raised.json(), first


# ── Receiving ─────────────────────────────────────────────────────────────────


def test_an_advance_starts_fully_unapplied(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    assert advance["status"] == "open"
    assert Decimal(advance["remaining_balance"]) == Decimal("30000.00")
    assert advance["applications"] == []


def test_the_receipt_credits_a_liability_not_revenue(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger, db
):
    """The mistake spec 9.3 exists to prevent. An advance is the sponsor's
    money held, not income earned."""
    from api.v1.accounting.models import AccountMoveLine

    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])
    assert advance["move_id"], "the receipt must be posted, not just recorded"

    lines = (
        db.query(AccountMoveLine)
        .filter(AccountMoveLine.move_id == advance["move_id"])
        .all()
    )
    assert len(lines) == 2

    debited = next(line for line in lines if line.debit > 0)
    credited = next(line for line in lines if line.credit > 0)
    assert str(debited.account_id) == sr_ledger["bank_account_id"]
    assert str(credited.account_id) == sr_ledger["liability_account_id"]
    assert str(credited.account_id) != sr_ledger["revenue_account_id"]
    assert debited.debit == credited.credit == Decimal("30000.000000")


def test_an_advance_defaults_to_the_studys_customer(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])
    assert advance["partner_id"] == str(sponsor_partner.id)


def test_a_study_with_no_customer_has_nobody_to_receive_from(
    client, seeded_config, sr_finance_headers, sr_ledger
):
    study = client.post(
        "/study_radar/studies",
        headers=sr_finance_headers,
        json={"title": "Nobody to bill"},
    ).json()

    response = client.post(
        "/study_radar/advances",
        headers=sr_finance_headers,
        json={
            "study_id": study["id"],
            "amount": "1000.00",
            "received_date": TODAY.isoformat(),
            "bank_account_id": sr_ledger["bank_account_id"],
            "liability_account_id": sr_ledger["liability_account_id"],
            "journal_id": sr_ledger["bank_journal_id"],
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "advance.no_partner"


def test_a_zero_or_negative_advance_is_rejected(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    for amount in ("0.00", "-500.00"):
        response = client.post(
            "/study_radar/advances",
            headers=sr_finance_headers,
            json={
                "study_id": study["id"],
                "amount": amount,
                "received_date": TODAY.isoformat(),
                "bank_account_id": sr_ledger["bank_account_id"],
                "liability_account_id": sr_ledger["liability_account_id"],
                "journal_id": sr_ledger["bank_journal_id"],
            },
        )
        assert response.status_code == 422, response.text


def test_the_money_on_an_advance_cannot_be_edited(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The amount and the accounts are what the postings were made against.
    Correcting those means a reversing entry, not a PATCH."""
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    for payload in (
        {"amount": "999.00"},
        {"remaining_balance": "0.00"},
        {"liability_account_id": sr_ledger["revenue_account_id"]},
    ):
        response = client.patch(
            f"/study_radar/advances/{advance['id']}",
            headers=sr_finance_headers,
            json=payload,
        )
        assert response.status_code == 422, response.text

    ok = client.patch(
        f"/study_radar/advances/{advance['id']}",
        headers=sr_finance_headers,
        json={"reference": "Wire 4471 (corrected)"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["reference"] == "Wire 4471 (corrected)"


# ── Applying ──────────────────────────────────────────────────────────────────


def test_applying_to_an_invoice_settles_it_from_money_already_held(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger, db
):
    from api.v1.accounting.models import AccountMoveLine, Invoice

    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])
    invoice, _ = _billed_invoice(client, sr_finance_headers, sr_ledger, study["id"])

    before = db.query(Invoice).filter(Invoice.id == invoice["invoice_id"]).first()
    residual_before = Decimal(before.amount_residual)

    applied = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "invoice",
            "amount": "5000.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "invoice_id": invoice["invoice_id"],
        },
    )
    assert applied.status_code == 200, applied.text
    assert Decimal(applied.json()["remaining_balance"]) == Decimal("25000.00")
    assert applied.json()["status"] == "partially_applied"

    application = applied.json()["applications"][0]
    assert application["applied_to"] == "invoice"
    assert application["invoice_id"] == invoice["invoice_id"]
    assert application["applied_by_id"]

    # DR the deposits liability, CR the receivable -- the debt was settled with
    # money already held.
    lines = (
        db.query(AccountMoveLine)
        .filter(AccountMoveLine.move_id == application["move_id"])
        .all()
    )
    debited = next(line for line in lines if line.debit > 0)
    credited = next(line for line in lines if line.credit > 0)
    assert str(debited.account_id) == sr_ledger["liability_account_id"]
    assert str(credited.account_id) == sr_ledger["receivable_account_id"]

    db.expire_all()
    after = db.query(Invoice).filter(Invoice.id == invoice["invoice_id"]).first()
    assert Decimal(after.amount_residual) == residual_before - Decimal("5000.00")


def test_recognising_directly_credits_revenue(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger, db
):
    """No invoice raised. The money is earned, so it leaves the liability and
    becomes income."""
    from api.v1.accounting.models import AccountMoveLine

    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    applied = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "direct_recognition",
            "amount": "10000.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "revenue_account_id": sr_ledger["revenue_account_id"],
        },
    )
    assert applied.status_code == 200, applied.text
    application = applied.json()["applications"][0]
    assert application["invoice_id"] is None

    lines = (
        db.query(AccountMoveLine)
        .filter(AccountMoveLine.move_id == application["move_id"])
        .all()
    )
    debited = next(line for line in lines if line.debit > 0)
    credited = next(line for line in lines if line.credit > 0)
    assert str(debited.account_id) == sr_ledger["liability_account_id"]
    assert str(credited.account_id) == sr_ledger["revenue_account_id"]


def test_applying_everything_marks_the_advance_applied(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    applied = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "direct_recognition",
            "amount": "30000.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "revenue_account_id": sr_ledger["revenue_account_id"],
        },
    ).json()
    assert Decimal(applied["remaining_balance"]) == Decimal("0.00")
    assert applied["status"] == "applied"


def test_an_advance_cannot_be_overdrawn(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The named regression. The database CHECK would catch it too, but as an
    opaque 409; the caller is told how much is actually left."""
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    response = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "direct_recognition",
            "amount": "30000.01",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "revenue_account_id": sr_ledger["revenue_account_id"],
        },
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "advance.insufficient_balance"
    assert response.json()["details"]["remaining_balance"] == "30000.00"

    unchanged = client.get(
        f"/study_radar/advances/{advance['id']}", headers=sr_finance_headers
    ).json()
    assert Decimal(unchanged["remaining_balance"]) == Decimal("30000.00")
    assert unchanged["applications"] == []


def test_the_balance_cannot_go_negative_at_the_database(
    client,
    db,
    seeded_company,
    seeded_config,
    sr_finance_headers,
    sponsor_partner,
    sr_ledger,
):
    """The service refuses first, but the constraint is what holds when an
    import or a fixture goes around it."""
    from sqlalchemy.exc import IntegrityError

    from api.v1.study_radar.models import CustomerAdvance

    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    row = db.query(CustomerAdvance).filter(CustomerAdvance.id == advance["id"]).first()
    row.remaining_balance = Decimal("-1.00")
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_the_balance_cannot_exceed_the_amount_received(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The other half of the same CHECK: an advance cannot be worth more than
    the money that arrived."""
    from sqlalchemy.exc import IntegrityError

    from api.v1.study_radar.models import CustomerAdvance

    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    row = db.query(CustomerAdvance).filter(CustomerAdvance.id == advance["id"]).first()
    row.remaining_balance = Decimal("30000.01")
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


# ── Mutual exclusivity (spec 9.3) ─────────────────────────────────────────────


def test_an_invoice_application_must_name_an_invoice(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    response = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "invoice",
            "amount": "100.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
        },
    )
    assert response.status_code == 422, response.text


def test_a_direct_recognition_must_not_name_an_invoice(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The two credit different accounts. Allowing both would let somebody
    settle a debt and take the same money to income."""
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])
    invoice, _ = _billed_invoice(client, sr_finance_headers, sr_ledger, study["id"])

    response = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "direct_recognition",
            "amount": "100.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "invoice_id": invoice["invoice_id"],
            "revenue_account_id": sr_ledger["revenue_account_id"],
        },
    )
    assert response.status_code == 422, response.text


def test_the_mutual_exclusivity_is_enforced_at_the_database(
    client,
    db,
    seeded_company,
    seeded_config,
    sr_finance_headers,
    sponsor_partner,
    sr_ledger,
):
    """Spec 9.3 asks for it in Postgres, not only in a service. Either half
    alone would post to the wrong account."""
    import uuid as uuid_module

    from sqlalchemy.exc import IntegrityError

    from api.v1.study_radar.models import AdvanceAppliedTo, StudyAdvanceApplication
    from api.v1.users.models import User

    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])
    actor_id = db.query(User.id).first()[0]

    db.add(
        StudyAdvanceApplication(
            company_id=seeded_company.id,
            advance_id=uuid_module.UUID(advance["id"]),
            applied_to=AdvanceAppliedTo.invoice,
            invoice_id=None,  # an invoice application naming no invoice
            amount=Decimal("1.00"),
            applied_by_id=actor_id,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_an_advance_cannot_settle_another_partners_invoice(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """One sponsor's money cannot pay another's debt."""
    from api.v1.partners.models import Partner, PartnerType

    other = Partner(
        company_id=seeded_config.id,
        name="Unrelated Sponsor",
        partner_type=PartnerType.company,
        is_customer=True,
    )
    db.add(other)
    db.commit()

    mine = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, mine["id"])

    theirs = client.post(
        "/study_radar/studies",
        headers=sr_finance_headers,
        json={"title": "Other sponsor study", "sponsor_id": str(other.id)},
    ).json()
    client.patch(
        f"/study_radar/studies/{theirs['id']}",
        headers=sr_finance_headers,
        json={"financials": {"base_study_value": "50000.00"}},
    )
    invoice, _ = _billed_invoice(client, sr_finance_headers, sr_ledger, theirs["id"])

    response = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "invoice",
            "amount": "100.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "invoice_id": invoice["invoice_id"],
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "advance.partner_mismatch"


def test_a_draft_invoice_has_no_debt_to_settle(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    containers = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=sr_finance_headers,
        json={},
    ).json()
    draft = client.post(
        f"/study_radar/studies/{study['id']}/invoices",
        headers=sr_finance_headers,
        json={
            "journal_id": sr_ledger["journal_id"],
            "account_id": sr_ledger["revenue_account_id"],
            "invoice_date": TODAY.isoformat(),
            "container_ids": [containers[0]["id"]],
            "post": False,
        },
    ).json()

    response = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "invoice",
            "amount": "100.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "invoice_id": draft["invoice_id"],
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "advance.invoice_not_posted"


# ── Closing ───────────────────────────────────────────────────────────────────


def test_closing_takes_the_remainder_off_the_books(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    closed = client.post(
        f"/study_radar/advances/{advance['id']}/close",
        headers=sr_finance_headers,
        json={"reason": "Refunded to the sponsor by separate transfer."},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    # The row and its balance survive; only its availability changes.
    assert Decimal(closed.json()["remaining_balance"]) == Decimal("30000.00")

    response = client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "direct_recognition",
            "amount": "100.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "revenue_account_id": sr_ledger["revenue_account_id"],
        },
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "advance.closed"


# ── The unapplied balance, summed live ────────────────────────────────────────


def test_the_unapplied_balance_reaches_the_revenue_endpoint(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Spec 9.3: the inferred "deferred" figure is now cross-checked against
    real advances rather than standing alone."""
    study = _study(client, sr_finance_headers, sponsor_partner)

    before = client.get(
        f"/study_radar/studies/{study['id']}/revenue", headers=sr_finance_headers
    ).json()
    assert Decimal(before["unapplied_advance_balance"]) == Decimal("0.00")

    _advance(client, sr_finance_headers, sr_ledger, study["id"])

    after = client.get(
        f"/study_radar/studies/{study['id']}/revenue", headers=sr_finance_headers
    ).json()
    assert Decimal(after["unapplied_advance_balance"]) == Decimal("30000.00")


def test_the_unapplied_balance_falls_as_the_advance_is_applied(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Summed live. There is no column behind it, so nothing has to be
    invalidated between the two reads."""
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])

    client.post(
        f"/study_radar/advances/{advance['id']}/apply",
        headers=sr_finance_headers,
        json={
            "applied_to": "direct_recognition",
            "amount": "12000.00",
            "applied_date": TODAY.isoformat(),
            "journal_id": sr_ledger["bank_journal_id"],
            "revenue_account_id": sr_ledger["revenue_account_id"],
        },
    )

    revenue = client.get(
        f"/study_radar/studies/{study['id']}/revenue", headers=sr_finance_headers
    ).json()
    assert Decimal(revenue["unapplied_advance_balance"]) == Decimal("18000.00")


def test_the_balance_appears_on_the_study_aggregate(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    _advance(client, sr_finance_headers, sr_ledger, study["id"])

    financials = client.get(
        f"/study_radar/studies/{study['id']}", headers=sr_finance_headers
    ).json()["financials"]
    assert Decimal(financials["unapplied_advance_balance"]) == Decimal("30000.00")


def test_no_cached_deferred_balance_column_survives():
    """The column this replaced was a second figure for the same money, free to
    drift from the liability account it mirrored."""
    from api.v1.study_radar.models import StudyFinancials

    assert "deferred_revenue_balance" not in StudyFinancials.__table__.columns


def test_a_closed_advance_stops_counting_as_available(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner)
    advance = _advance(client, sr_finance_headers, sr_ledger, study["id"])
    client.post(
        f"/study_radar/advances/{advance['id']}/close",
        headers=sr_finance_headers,
        json={"reason": "Written off."},
    )

    revenue = client.get(
        f"/study_radar/studies/{study['id']}/revenue", headers=sr_finance_headers
    ).json()
    assert Decimal(revenue["unapplied_advance_balance"]) == Decimal("0.00")


# ── Permissions ───────────────────────────────────────────────────────────────


def test_advances_are_behind_view_financials(
    client, seeded_config, sr_technician_headers
):
    response = client.get("/study_radar/advances", headers=sr_technician_headers)
    assert response.status_code == 403


def test_recording_an_advance_needs_manage_costing(
    client,
    seeded_config,
    sr_accounting_reviewer_headers,
    sr_finance_headers,
    sponsor_partner,
    sr_ledger,
):
    """An Accounting Reviewer may read the money without moving it."""
    study = _study(client, sr_finance_headers, sponsor_partner)
    assert (
        client.get(
            "/study_radar/advances", headers=sr_accounting_reviewer_headers
        ).status_code
        == 200
    )
    response = client.post(
        "/study_radar/advances",
        headers=sr_accounting_reviewer_headers,
        json={
            "study_id": study["id"],
            "amount": "1000.00",
            "received_date": TODAY.isoformat(),
            "bank_account_id": sr_ledger["bank_account_id"],
            "liability_account_id": sr_ledger["liability_account_id"],
            "journal_id": sr_ledger["bank_journal_id"],
        },
    )
    assert response.status_code == 403
