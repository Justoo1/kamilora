"""WIP & deferred-revenue posting: turning the report into the ledger (spec 7).

`services/reports/wip_deferred.py` already computed these numbers; this
module is what makes a posted entry agree with them, through the same
`accounting.create_manual_journal_entry` primitive `services/advances.py`
already uses. What is tested here is mostly the money moving correctly: a
study earning ahead of billing posts to WIP, one billed ahead of its work
posts to deferred revenue, a rerun with nothing changed posts nothing, and
every posted move balances and hits the account the settings name.

Ordering note: ``test_default_settings_are_unconfigured`` below uses its own
throwaway company precisely so it does not depend on running before anything
else in this file configures ``sr_wip_ledger`` (a real, shared, one-row-per-
company settings table) -- it would otherwise need to be first.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException

from .conftest import history

TODAY = date(2026, 6, 15)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _study(
    client, headers, sponsor_partner, db, *, value="100000.00", title="WIP study"
):
    """A priced, numbered study. Numbered directly via the ORM rather than
    walked through "won" -- see test_revenue.py::_study_ready_to_bill for why."""
    import uuid

    from api.v1.study_radar.models import Study

    study = client.post(
        "/study_radar/studies",
        headers=headers,
        json={"title": title, "sponsor_id": str(sponsor_partner.id)},
    )
    assert study.status_code == 201, study.text
    study = study.json()

    row = db.query(Study).filter(Study.id == uuid.UUID(study["id"])).first()
    row.study_number = f"TEST{study['id'][:8].upper()}"
    db.commit()

    priced = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"financials": {"base_study_value": value}},
    )
    assert priced.status_code == 200, priced.text
    return priced.json()


def _generate_schedule(client, headers, study_id):
    response = client.post(
        f"/study_radar/studies/{study_id}/invoice-schedule/generate",
        headers=headers,
        json={},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _bill(client, headers, ledger, study_id, container_ids):
    response = client.post(
        f"/study_radar/studies/{study_id}/invoices",
        headers=headers,
        json={
            "journal_id": ledger["journal_id"],
            "account_id": ledger["revenue_account_id"],
            "invoice_date": TODAY.isoformat(),
            "container_ids": [str(c) for c in container_ids],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _recognize_some_revenue(client, headers, study_id):
    """Complete every milestone in the first status, exactly like
    `test_revenue.py::test_work_ahead_of_the_billing_shows_as_wip` -- a status
    only earns its percentage once the study has passed it, so this leaves
    `revenue_recognized` positive but short of 100%."""
    template = next(
        t
        for t in client.get("/study_radar/milestone-templates", headers=headers).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study_id}/milestones/generate",
        headers=headers,
        json={"template_id": template["id"]},
    ).json()

    ordered = sorted(milestones, key=lambda m: m["sequence"])
    first_status = ordered[0]["status_id"]
    for milestone in ordered:
        if milestone["status_id"] != first_status:
            break
        done = client.post(
            f"/study_radar/studies/{study_id}/milestones/{milestone['id']}/complete",
            headers=headers,
            json={"reason": "Work done."},
        )
        assert done.status_code == 200, done.text


def _revenue(client, headers, study_id):
    response = client.get(f"/study_radar/studies/{study_id}/revenue", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _rebalance(client, headers, study_id):
    response = client.post(
        f"/study_radar/studies/{study_id}/wip/rebalance", headers=headers, json={}
    )
    assert response.status_code == 200, response.text
    return response.json()


# ── Settings ──────────────────────────────────────────────────────────────────


def test_default_settings_are_unconfigured(db):
    """A fresh company's settings row names no accounts, and posting against
    it is refused -- exercised against its own throwaway company so this does
    not depend on running before `sr_wip_ledger` is used anywhere in this
    file."""
    from api.v1.company.models import Company
    from api.v1.study_radar.services import wip_posting

    company = Company(company_name=f"WIP Unconfigured {uuid.uuid4().hex[:6]}")
    db.add(company)
    db.commit()

    settings = wip_posting.get_or_create_settings(db, company.id)
    assert settings.wip_account_id is None
    assert settings.deferred_revenue_account_id is None
    assert settings.default_revenue_account_id is None
    assert settings.journal_id is None

    with pytest.raises(HTTPException) as exc:
        wip_posting._require_configured(settings, revenue_account_id=None)
    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == "wip.settings_incomplete"


def test_settings_can_be_configured_and_read_back(
    client, seeded_config, sr_finance_headers, sr_ledger
):
    updated = client.put(
        "/study_radar/wip/settings",
        headers=sr_finance_headers,
        json={
            "wip_account_id": sr_ledger["receivable_account_id"],
            "deferred_revenue_account_id": sr_ledger["liability_account_id"],
            "default_revenue_account_id": sr_ledger["revenue_account_id"],
            "journal_id": sr_ledger["journal_id"],
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["wip_account_id"] == sr_ledger["receivable_account_id"]
    assert body["deferred_revenue_account_id"] == sr_ledger["liability_account_id"]
    assert body["default_revenue_account_id"] == sr_ledger["revenue_account_id"]
    assert body["journal_id"] == sr_ledger["journal_id"]

    read_back = client.get(
        "/study_radar/wip/settings", headers=sr_finance_headers
    ).json()
    assert read_back == body


# ── The posting fixture ──────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def sr_wip_ledger(db, seeded_company, sr_ledger):
    """WIP/deferred-revenue settings for the test tenant, reusing `sr_ledger`'s
    revenue account and journal so the invariant `domain/revenue.py`'s own
    docstring documents -- invoices and WIP entries both landing on the same
    revenue account -- actually holds in these tests."""
    from api.v1.accounting.models import Account, AccountType
    from api.v1.study_radar.services import wip_posting

    def account(code, name, atype):
        existing = (
            db.query(Account)
            .filter(Account.company_id == seeded_company.id, Account.code == code)
            .first()
        )
        if existing:
            return existing
        row = Account(company_id=seeded_company.id, code=code, name=name, type=atype)
        db.add(row)
        db.flush()
        return row

    wip_account = account("SR5100", "SR WIP", AccountType.asset)
    deferred_account = account("SR2300", "SR Deferred Revenue", AccountType.liability)

    settings = wip_posting.get_or_create_settings(db, seeded_company.id)
    settings.wip_account_id = wip_account.id
    settings.deferred_revenue_account_id = deferred_account.id
    settings.default_revenue_account_id = uuid.UUID(sr_ledger["revenue_account_id"])
    settings.journal_id = uuid.UUID(sr_ledger["journal_id"])
    db.commit()

    return {
        "wip_account_id": str(wip_account.id),
        "deferred_revenue_account_id": str(deferred_account.id),
        "default_revenue_account_id": sr_ledger["revenue_account_id"],
        "journal_id": sr_ledger["journal_id"],
    }


# ── Posting ───────────────────────────────────────────────────────────────────


def test_rebalance_posts_wip_for_earned_unbilled_work(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_wip_ledger, db
):
    from api.v1.accounting.models import AccountMove, AccountMoveLine

    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _recognize_some_revenue(client, sr_finance_headers, study["id"])

    revenue = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(revenue["wip"]) > Decimal("0")
    assert Decimal(revenue["deferred"]) == Decimal("0")

    entry = _rebalance(client, sr_finance_headers, study["id"])
    assert entry is not None
    assert Decimal(entry["wip_delta"]) == Decimal(revenue["wip"])
    assert Decimal(entry["deferred_delta"]) == Decimal("0.00")
    assert Decimal(entry["revenue_delta"]) == Decimal(revenue["wip"])

    move = db.query(AccountMove).filter(AccountMove.id == entry["move_id"]).one()
    assert move.state.value == "posted"
    lines = db.query(AccountMoveLine).filter(AccountMoveLine.move_id == move.id).all()
    total_debit = sum(line.debit for line in lines)
    total_credit = sum(line.credit for line in lines)
    assert total_debit == total_credit
    by_account = {str(line.account_id): (line.debit, line.credit) for line in lines}
    assert by_account[sr_wip_ledger["wip_account_id"]] == (total_debit, Decimal("0"))
    assert by_account[sr_wip_ledger["default_revenue_account_id"]] == (
        Decimal("0"),
        total_credit,
    )

    # Idempotent: nothing changed since, so nothing posts.
    again = client.post(
        f"/study_radar/studies/{study['id']}/wip/rebalance",
        headers=sr_finance_headers,
        json={},
    )
    assert again.status_code == 200, again.text
    assert again.json() is None


def test_a_rebalance_that_posts_logs_the_wip_change(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_wip_ledger, db
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _recognize_some_revenue(client, sr_finance_headers, study["id"])
    entry = _rebalance(client, sr_finance_headers, study["id"])
    assert entry is not None

    text = history(client, sr_finance_headers, study["id"])
    assert "Revenue updated." in text
    assert "wip:" in text


def test_a_no_op_rebalance_logs_nothing(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_wip_ledger, db
):
    """A rerun with nothing changed posts nothing (`plan.is_noop`) -- and
    therefore has no before/after to log either."""
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    _recognize_some_revenue(client, sr_finance_headers, study["id"])
    _rebalance(client, sr_finance_headers, study["id"])
    before = len(history(client, sr_finance_headers, study["id"]))

    again = client.post(
        f"/study_radar/studies/{study['id']}/wip/rebalance",
        headers=sr_finance_headers,
        json={},
    )
    assert again.status_code == 200, again.text
    assert again.json() is None
    assert len(history(client, sr_finance_headers, study["id"])) == before


def test_rebalance_reverses_wip_and_establishes_deferred_once_overbilled(
    client,
    seeded_config,
    sr_finance_headers,
    sponsor_partner,
    sr_wip_ledger,
    sr_ledger,
    db,
):
    """The entry sequence this feature exists for: work earned ahead of
    billing posts to WIP, and once billing overtakes it, the same study's
    next rebalance reverses that WIP and opens deferred revenue instead --
    one combined entry, not two."""
    from api.v1.accounting.models import AccountMove, AccountMoveLine

    study = _study(client, sr_finance_headers, sponsor_partner, db)
    containers = _generate_schedule(client, sr_finance_headers, study["id"])
    _recognize_some_revenue(client, sr_finance_headers, study["id"])

    first = _rebalance(client, sr_finance_headers, study["id"])
    assert first is not None
    assert Decimal(first["wip_delta"]) > Decimal("0")

    # Bill the whole schedule -- the full study value, which must exceed the
    # partial percentage recognized above.
    _bill(
        client,
        sr_finance_headers,
        sr_ledger,
        study["id"],
        [c["id"] for c in containers],
    )

    revenue = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(revenue["deferred"]) > Decimal("0")
    assert Decimal(revenue["wip"]) == Decimal("0.00")

    second = _rebalance(client, sr_finance_headers, study["id"])
    assert second is not None
    assert Decimal(second["wip_delta"]) == -Decimal(first["wip_delta"])
    assert Decimal(second["deferred_delta"]) == Decimal(revenue["deferred"])
    assert Decimal(second["revenue_delta"]) == Decimal(second["wip_delta"]) - Decimal(
        second["deferred_delta"]
    )

    move2 = db.query(AccountMove).filter(AccountMove.id == second["move_id"]).one()
    assert move2.state.value == "posted"
    lines2 = db.query(AccountMoveLine).filter(AccountMoveLine.move_id == move2.id).all()
    assert sum(line.debit for line in lines2) == sum(line.credit for line in lines2)

    entries = client.get(
        f"/study_radar/studies/{study['id']}/wip-entries", headers=sr_finance_headers
    ).json()
    assert len(entries) == 2
    assert {e["id"] for e in entries} == {first["id"], second["id"]}


def test_a_study_with_nothing_earned_or_billed_posts_nothing(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_wip_ledger
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    response = client.post(
        f"/study_radar/studies/{study['id']}/wip/rebalance",
        headers=sr_finance_headers,
        json={},
    )
    assert response.status_code == 200, response.text
    assert response.json() is None


def test_rebalance_all_is_per_study_isolated(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_wip_ledger
):
    """Spec 7's batch run: every active study rebalances in its own
    transaction. One study's own posting is still findable in the batch's
    results regardless of how many unrelated studies also ran."""
    study = _study(client, sr_finance_headers, sponsor_partner, db, title="Batch study")
    _recognize_some_revenue(client, sr_finance_headers, study["id"])

    response = client.post(
        "/study_radar/wip/rebalance", headers=sr_finance_headers, json={}
    )
    assert response.status_code == 200, response.text
    results = response.json()
    row = next(r for r in results if r["study_id"] == study["id"])
    assert row["outcome"] == "posted"
    assert row["entry"] is not None

    again = client.post(
        "/study_radar/wip/rebalance", headers=sr_finance_headers, json={}
    ).json()
    row2 = next(r for r in again if r["study_id"] == study["id"])
    assert row2["outcome"] == "no_change"
    assert row2["entry"] is None


# ── A study's own revenue account ────────────────────────────────────────────
#
# A study billed to a different income account (a different service line)
# needs its rebalance to land on that same account, not the company-wide
# default -- otherwise the revenue leg and the study's own invoices disagree
# on which account recognised revenue actually lives in.


def _income_account(db, seeded_company, code, name):
    from api.v1.accounting.models import Account, AccountType

    existing = (
        db.query(Account)
        .filter(Account.company_id == seeded_company.id, Account.code == code)
        .first()
    )
    if existing:
        return existing
    row = Account(
        company_id=seeded_company.id, code=code, name=name, type=AccountType.income
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_resolve_revenue_account_prefers_the_studys_own_override():
    """Pure resolution logic, unit-tested directly -- no DB needed since it is
    plain attribute reads."""
    from types import SimpleNamespace
    from uuid import uuid4

    from api.v1.study_radar.services.wip_posting import _resolve_revenue_account

    override_id = uuid4()
    study = SimpleNamespace(financials=SimpleNamespace(revenue_account_id=override_id))
    settings = SimpleNamespace(default_revenue_account_id=uuid4())
    assert _resolve_revenue_account(study, settings) == override_id


def test_resolve_revenue_account_falls_back_to_the_company_default():
    from types import SimpleNamespace
    from uuid import uuid4

    from api.v1.study_radar.services.wip_posting import _resolve_revenue_account

    default_id = uuid4()
    study = SimpleNamespace(financials=SimpleNamespace(revenue_account_id=None))
    settings = SimpleNamespace(default_revenue_account_id=default_id)
    assert _resolve_revenue_account(study, settings) == default_id


def test_resolve_revenue_account_handles_a_study_with_no_financials_row():
    from types import SimpleNamespace
    from uuid import uuid4

    from api.v1.study_radar.services.wip_posting import _resolve_revenue_account

    default_id = uuid4()
    study = SimpleNamespace(financials=None)
    settings = SimpleNamespace(default_revenue_account_id=default_id)
    assert _resolve_revenue_account(study, settings) == default_id


def test_a_studys_own_revenue_account_overrides_the_company_default(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_wip_ledger, db
):
    from api.v1.accounting.models import AccountMoveLine

    override = _income_account(db, seeded_config, "SR4100", "SR Segment Revenue")
    assert str(override.id) != sr_wip_ledger["default_revenue_account_id"]

    study = _study(client, sr_finance_headers, sponsor_partner, db)
    priced = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_finance_headers,
        json={"financials": {"revenue_account_id": str(override.id)}},
    )
    assert priced.status_code == 200, priced.text
    assert priced.json()["financials"]["revenue_account_id"] == str(override.id)

    _recognize_some_revenue(client, sr_finance_headers, study["id"])
    entry = _rebalance(client, sr_finance_headers, study["id"])
    assert entry is not None

    lines = (
        db.query(AccountMoveLine)
        .filter(AccountMoveLine.move_id == entry["move_id"])
        .all()
    )
    by_account = {str(line.account_id): (line.debit, line.credit) for line in lines}
    assert str(override.id) in by_account
    assert sr_wip_ledger["default_revenue_account_id"] not in by_account


def test_the_override_can_be_cleared_back_to_the_company_default(
    client, seeded_config, sr_finance_headers, sponsor_partner, sr_wip_ledger, db
):
    override = _income_account(db, seeded_config, "SR4200", "SR Another Revenue")
    study = _study(client, sr_finance_headers, sponsor_partner, db)

    set_response = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_finance_headers,
        json={"financials": {"revenue_account_id": str(override.id)}},
    )
    assert set_response.json()["financials"]["revenue_account_id"] == str(override.id)

    cleared = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=sr_finance_headers,
        json={"financials": {"revenue_account_id": ""}},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["financials"]["revenue_account_id"] is None


def test_a_missing_company_default_is_satisfied_by_a_per_study_override(db):
    """The company's own revenue account is unset, but WIP, deferred and the
    journal are -- the study's own override alone should be enough to pass
    the completeness check."""
    from api.v1.company.models import Company
    from api.v1.study_radar.services import wip_posting

    company = Company(company_name=f"WIP PartialSettings {uuid.uuid4().hex[:6]}")
    db.add(company)
    db.commit()

    settings = wip_posting.get_or_create_settings(db, company.id)
    from api.v1.accounting.models import Account, AccountType, Journal, JournalType

    def account(code, atype):
        row = Account(company_id=company.id, code=code, name=code, type=atype)
        db.add(row)
        db.flush()
        return row

    wip_account = account("PS-WIP", AccountType.asset)
    deferred_account = account("PS-DEF", AccountType.liability)
    journal = Journal(
        company_id=company.id,
        name="Partial Journal",
        code="PSJ",
        type=JournalType.misc,
    )
    db.add(journal)
    db.flush()

    settings.wip_account_id = wip_account.id
    settings.deferred_revenue_account_id = deferred_account.id
    settings.journal_id = journal.id
    db.commit()
    assert settings.default_revenue_account_id is None

    # With no per-study override, the completeness check still refuses.
    with pytest.raises(HTTPException):
        wip_posting._require_configured(settings, revenue_account_id=None)

    # With an override standing in, it is satisfied.
    override = account("PS-REV", AccountType.income)
    db.commit()
    wip_posting._require_configured(settings, revenue_account_id=override.id)


# ── Permissions ───────────────────────────────────────────────────────────────


def test_wip_settings_are_behind_view_financials(
    client, seeded_config, sr_technician_headers
):
    response = client.get("/study_radar/wip/settings", headers=sr_technician_headers)
    assert response.status_code == 403


def test_configuring_wip_settings_needs_manage_costing(
    client, seeded_config, sr_accounting_reviewer_headers, sr_ledger
):
    """An Accounting Reviewer may read the configuration without changing it."""
    assert (
        client.get(
            "/study_radar/wip/settings", headers=sr_accounting_reviewer_headers
        ).status_code
        == 200
    )
    response = client.put(
        "/study_radar/wip/settings",
        headers=sr_accounting_reviewer_headers,
        json={"journal_id": sr_ledger["journal_id"]},
    )
    assert response.status_code == 403


def test_rebalancing_needs_manage_costing(
    client,
    db,
    seeded_config,
    sr_finance_headers,
    sr_accounting_reviewer_headers,
    sponsor_partner,
):
    study = _study(client, sr_finance_headers, sponsor_partner, db)
    response = client.post(
        f"/study_radar/studies/{study['id']}/wip/rebalance",
        headers=sr_accounting_reviewer_headers,
        json={},
    )
    assert response.status_code == 403
