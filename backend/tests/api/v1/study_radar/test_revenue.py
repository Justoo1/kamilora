"""The revenue engine, against real accounting documents (spec 5.3).

These are the tests the rewrite exists for. The legacy module shipped none, and
its ``check_payments()`` carried three defects that finance has lived with:

1. Credit notes were **added** to ``revenue_invoiced`` instead of subtracted.
2. The study-to-document link was "any accounting document", so payments and
   transfers inflated the total too.
3. The totals were cached, and their declared dependencies did not include the
   dates that bucket them — so editing a date left them wrong, with nothing to
   invalidate.

One named regression test per defect, plus the boundary rules that make them
impossible to reintroduce. They go through the real ``accounting.services``,
not a stub: the whole point of the second defect is that it lived in the join,
and a fake would join however the test told it to.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from .conftest import history

TODAY = date(2026, 6, 15)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _study_ready_to_bill(client, headers, sponsor_partner, db, *, value="100000.00"):
    """A study with a sponsor, a value, a study number and a generated billing
    schedule.

    Numbered directly via the ORM rather than walked through "won": that
    transition needs a sale order, a costing date and numbering parts none of
    these tests set up, and a study number is a guarded field the API won't
    take a PATCH for (see test_milestones.py's ``_assign_study_number``, the
    same pattern used here).
    """
    from api.v1.study_radar.models import Study

    study = client.post(
        "/study_radar/studies",
        headers=headers,
        json={"title": "Revenue study", "sponsor_id": str(sponsor_partner.id)},
    )
    assert study.status_code == 201, study.text
    study = study.json()

    row = db.query(Study).filter(Study.id == uuid.UUID(study["id"])).first()
    row.study_number = f"TEST{study['id'][:8].upper()}"
    db.commit()
    study["study_number"] = row.study_number

    priced = client.patch(
        f"/study_radar/studies/{study['id']}",
        headers=headers,
        json={"financials": {"base_study_value": value}},
    )
    assert priced.status_code == 200, priced.text

    generated = client.post(
        f"/study_radar/studies/{study['id']}/invoice-schedule/generate",
        headers=headers,
        json={},
    )
    assert generated.status_code == 200, generated.text
    return study, generated.json()


def _revenue(client, headers, study_id, as_of=TODAY):
    response = client.get(
        f"/study_radar/studies/{study_id}/revenue?as_of={as_of.isoformat()}",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _bill(client, headers, ledger, study_id, container_ids, *, post=True):
    response = client.post(
        f"/study_radar/studies/{study_id}/invoices",
        headers=headers,
        json={
            "journal_id": ledger["journal_id"],
            "account_id": ledger["revenue_account_id"],
            "invoice_date": TODAY.isoformat(),
            "container_ids": [str(c) for c in container_ids],
            "post": post,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _credit_note(client, headers, ledger, sponsor_partner, invoice_id, amount):
    """A customer credit note against an invoice, raised the ordinary way.

    Through the accounting module, exactly as finance would — not through any
    Study Radar endpoint. That it still reduces the study's revenue is the
    point.
    """
    created = client.post(
        "/accounting/credit-notes",
        headers=headers,
        json={
            "partner_id": str(sponsor_partner.id),
            "journal_id": ledger["journal_id"],
            "date": TODAY.isoformat(),
            "invoice_type": "out_refund",
            "source_invoice_id": str(invoice_id),
            "lines": [
                {
                    "account_id": ledger["revenue_account_id"],
                    "description": "Scope reduced",
                    "quantity": "1",
                    "price_unit": str(amount),
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    note = created.json()
    posted = client.post(f"/accounting/credit-notes/{note['id']}/post", headers=headers)
    assert posted.status_code == 200, posted.text
    return posted.json()


# ── Defect 1: credit notes ────────────────────────────────────────────────────


def test_credit_note_reduces_revenue_invoiced(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The headline defect.

    ``check_payments()`` returned ``amount_total`` for every move linked to the
    study, so a credit note *increased* what the study looked to have been
    billed. Here the sign comes from the document type, decided once when the
    ``InvoiceFact`` is built.
    """
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    first = containers[0]
    invoice = _bill(client, sr_finance_headers, sr_ledger, study["id"], [first["id"]])

    before = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(before["revenue_invoiced"]) == Decimal(first["amount_to_invoice"])

    _credit_note(
        client,
        sr_finance_headers,
        sr_ledger,
        sponsor_partner,
        invoice["invoice_id"],
        Decimal("5000.00"),
    )

    after = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(after["revenue_invoiced"]) == Decimal(
        before["revenue_invoiced"]
    ) - Decimal("5000.00")
    assert Decimal(after["revenue_invoiced"]) < Decimal(before["revenue_invoiced"])


def test_a_credit_note_raised_in_accounting_still_reaches_the_study(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Finance credits an invoice, not a Study Radar container.

    The link is found through accounting's own ``source_invoice_id``. Requiring
    somebody to also attach the note to a container would mean a study's revenue
    silently ignored every credit note raised the ordinary way — which is all of
    them.
    """
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    invoice = _bill(
        client, sr_finance_headers, sr_ledger, study["id"], [containers[0]["id"]]
    )
    note = _credit_note(
        client,
        sr_finance_headers,
        sr_ledger,
        sponsor_partner,
        invoice["invoice_id"],
        Decimal("1000.00"),
    )

    # Nothing in Study Radar points at the credit note. The reduction is found
    # through accounting's own source_invoice_id, which is the only reason a
    # note raised the ordinary way reaches the study at all.
    schedule = client.get(
        f"/study_radar/studies/{study['id']}/invoice-schedule",
        headers=sr_finance_headers,
    ).json()
    assert note["id"] not in {c["invoice_id"] for c in schedule}

    revenue = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(revenue["revenue_invoiced"]) == Decimal(
        containers[0]["amount_to_invoice"]
    ) - Decimal("1000.00")


# ── Defect 2: only customer invoices count ────────────────────────────────────


def test_payment_does_not_affect_revenue_invoiced(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Being paid is not being billed.

    The legacy link was a generic "any accounting document" relation, so a
    payment against a study's invoice added its amount a second time. Payments
    are ``Payment`` rows with their own journal entry, and nothing in the bridge
    queries either — there is no "exclude payments" branch to get wrong.
    """
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    invoice = _bill(
        client, sr_finance_headers, sr_ledger, study["id"], [containers[0]["id"]]
    )
    before = _revenue(client, sr_finance_headers, study["id"])

    paid = client.post(
        "/accounting/payments",
        headers=sr_finance_headers,
        json={
            "partner_id": str(sponsor_partner.id),
            "journal_id": sr_ledger["bank_journal_id"],
            "date": TODAY.isoformat(),
            "amount": "1000.00",
            "invoice_id": str(invoice["invoice_id"]),
        },
    )
    assert paid.status_code in (200, 201), paid.text

    after = _revenue(client, sr_finance_headers, study["id"])
    assert after["revenue_invoiced"] == before["revenue_invoiced"]


def test_a_draft_invoice_is_not_revenue(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """A draft invoice is a proposal. Counting it would recognise money nobody
    has been billed for."""
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(
        client,
        sr_finance_headers,
        sr_ledger,
        study["id"],
        [containers[0]["id"]],
        post=False,
    )
    revenue = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(revenue["revenue_invoiced"]) == Decimal("0.00")


def test_an_unrelated_studys_invoice_is_not_counted(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Two studies for the same sponsor, billed on the same journal. The only
    thing that attributes an invoice to a study is the container link."""
    mine, my_containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    theirs, their_containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(
        client,
        sr_finance_headers,
        sr_ledger,
        theirs["id"],
        [their_containers[0]["id"]],
    )

    assert Decimal(
        _revenue(client, sr_finance_headers, mine["id"])["revenue_invoiced"]
    ) == Decimal("0.00")
    assert Decimal(
        _revenue(client, sr_finance_headers, theirs["id"])["revenue_invoiced"]
    ) > Decimal("0.00")
    # The first study really did have something billable; it simply was not
    # billed, which is the distinction the test is making.
    assert my_containers[0]["amount_to_invoice"] != "0.00"


# ── Defect 3: nothing is cached ───────────────────────────────────────────────


def test_date_edit_changes_revenue_with_no_cache_to_invalidate(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Editing an in-life date moves recognised revenue, immediately.

    The legacy cache depended on line amounts but not on the dates that bucket
    them, so this edit left the totals silently wrong. Nothing here is
    invalidated between the two reads, because there is nothing to invalidate:
    the Experimental window is read from the milestones on every call.
    """
    study, _ = _study_ready_to_bill(client, sr_finance_headers, sponsor_partner, db)

    template = next(
        t
        for t in client.get(
            "/study_radar/milestone-templates", headers=sr_finance_headers
        ).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study['id']}/milestones/generate",
        headers=sr_finance_headers,
        json={"template_id": template["id"]},
    ).json()

    statuses = {
        s["id"]: s["code"]
        for s in client.get("/study_radar/statuses", headers=sr_finance_headers).json()
    }
    experimental = [
        m for m in milestones if statuses.get(m["status_id"]) == "experimental"
    ]
    assert experimental, "the seeded template must cover the Experimental stage"

    # A window the as-of date sits squarely inside, so the prorated slice is
    # strictly between nothing and all of it.
    window_start = TODAY - timedelta(days=10)
    for milestone in experimental:
        client.patch(
            f"/study_radar/studies/{study['id']}/milestones/{milestone['id']}",
            headers=sr_finance_headers,
            json={
                "date_estimated_start": window_start.isoformat(),
                "date_estimated_completion": (
                    window_start + timedelta(days=20)
                ).isoformat(),
            },
        )

    # Put the study into Experimental by completing everything before it.
    ordered = sorted(
        client.get(
            f"/study_radar/studies/{study['id']}/milestones", headers=sr_finance_headers
        ).json(),
        key=lambda m: m["sequence"],
    )
    experimental_ids = {m["id"] for m in experimental}
    for milestone in ordered:
        if milestone["id"] in experimental_ids:
            break
        client.post(
            f"/study_radar/studies/{study['id']}/milestones/{milestone['id']}/complete",
            headers=sr_finance_headers,
            json={"reason": "Walking the study into in-life."},
        )

    before = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal("0") < Decimal(before["percent_complete"]) < Decimal("100")

    # Stretch the window. Nothing else changes; no cache is cleared.
    for milestone in experimental:
        client.patch(
            f"/study_radar/studies/{study['id']}/milestones/{milestone['id']}",
            headers=sr_finance_headers,
            json={
                "date_estimated_completion": (
                    window_start + timedelta(days=60)
                ).isoformat()
            },
        )

    after = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(after["percent_complete"]) < Decimal(before["percent_complete"])
    assert Decimal(after["revenue_recognized"]) < Decimal(before["revenue_recognized"])


def test_the_same_as_of_date_gives_the_same_answer_twice(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Reproducibility (spec 9.6): nothing in the read path calls today()."""
    study, _ = _study_ready_to_bill(client, sr_finance_headers, sponsor_partner, db)
    first = _revenue(client, sr_finance_headers, study["id"], as_of=date(2026, 3, 1))
    second = _revenue(client, sr_finance_headers, study["id"], as_of=date(2026, 3, 1))
    assert first == second


def test_no_revenue_figure_is_stored_on_the_study():
    """Defect 3, structurally. If a column existed, the bug could come back.

    Asserted against the table rather than against a response, because the
    response could stop serialising a column that was still there and still
    going stale.
    """
    from api.v1.study_radar.models import StudyFinancials

    columns = set(StudyFinancials.__table__.columns.keys())
    assert not columns & {
        "revenue_recognized",
        "revenue_invoiced",
        "revenue_variance",
        "percent_complete",
    }


# ── The variance, and what it means ───────────────────────────────────────────


def test_billing_ahead_of_the_work_shows_as_deferred(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Billed but not yet earned. A study invoiced on award has done no work."""
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(client, sr_finance_headers, sr_ledger, study["id"], [containers[0]["id"]])

    revenue = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(revenue["revenue_recognized"]) == Decimal("0.00")
    assert Decimal(revenue["revenue_variance"]) < Decimal("0")
    assert Decimal(revenue["deferred"]) > Decimal("0")
    assert Decimal(revenue["wip"]) == Decimal("0")


def test_work_ahead_of_the_billing_shows_as_wip(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Earned but unbilled — the other side of the same number."""
    study, _ = _study_ready_to_bill(client, sr_finance_headers, sponsor_partner, db)

    template = next(
        t
        for t in client.get(
            "/study_radar/milestone-templates", headers=sr_finance_headers
        ).json()
        if t["code"] == "standard"
    )
    milestones = client.post(
        f"/study_radar/studies/{study['id']}/milestones/generate",
        headers=sr_finance_headers,
        json={"template_id": template["id"]},
    ).json()

    # Every milestone in the first status. A status earns its percentage only
    # once the study has passed it, so stopping part-way through would leave
    # nothing recognised -- correctly, and the test would prove nothing.
    ordered = sorted(milestones, key=lambda m: m["sequence"])
    first_status = ordered[0]["status_id"]
    for milestone in ordered:
        if milestone["status_id"] != first_status:
            break
        done = client.post(
            f"/study_radar/studies/{study['id']}/milestones/{milestone['id']}/complete",
            headers=sr_finance_headers,
            json={"reason": "Work done."},
        )
        assert done.status_code == 200, done.text

    revenue = _revenue(client, sr_finance_headers, study["id"])
    assert Decimal(revenue["revenue_recognized"]) > Decimal("0")
    assert Decimal(revenue["revenue_invoiced"]) == Decimal("0.00")
    assert Decimal(revenue["wip"]) == Decimal(revenue["revenue_recognized"])
    assert Decimal(revenue["deferred"]) == Decimal("0")


def test_money_crossing_the_accounting_boundary_is_rounded_once():
    """Accounting stores Numeric(18, 6); this module uses Numeric(16, 2).

    One rule, half-up, in one function — spec 3.5 singles it out for finance
    sign-off, so it is worth a test that names the behaviour rather than an
    idiom scattered across the services.
    """
    from api.v1.study_radar.services.accounting_bridge import to_module_money

    assert to_module_money(Decimal("100.004999")) == Decimal("100.00")
    assert to_module_money(Decimal("100.005000")) == Decimal("100.01")
    assert to_module_money(Decimal("100.015000")) == Decimal("100.02")  # half-UP
    assert to_module_money(None) == Decimal("0.00")


# ── Permissions ───────────────────────────────────────────────────────────────


def test_revenue_is_behind_view_financials(
    client,
    db,
    seeded_config,
    sr_technician_headers,
    sr_finance_headers,
    sponsor_partner,
):
    study, _ = _study_ready_to_bill(client, sr_finance_headers, sponsor_partner, db)
    response = client.get(
        f"/study_radar/studies/{study['id']}/revenue", headers=sr_technician_headers
    )
    assert response.status_code == 403


# ── Listing a study's invoices (the human-facing view, not the revenue engine) ─
#
# `GET /studies/{id}/invoices` backs the "show all invoices of this study"
# button on the Accounting tab. Unlike `revenue_invoiced` above, it is not
# limited to posted customer documents — a draft awaiting posting is still
# something worth showing the person who asked.


def test_lists_an_invoice_billed_against_this_study(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    invoice = _bill(
        client, sr_finance_headers, sr_ledger, study["id"], [containers[0]["id"]]
    )

    rows = client.get(
        f"/study_radar/studies/{study['id']}/invoices", headers=sr_finance_headers
    )
    assert rows.status_code == 200, rows.text
    [row] = rows.json()
    assert row["id"] == invoice["invoice_id"]
    assert row["number"] == invoice["invoice_number"]
    assert row["status"] == invoice["invoice_status"]


def test_a_draft_invoice_is_still_listed(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """The revenue engine cannot count a draft; the person asking "what's been
    invoiced" still wants to see it, since it exists and is on its way."""
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    draft = _bill(
        client,
        sr_finance_headers,
        sr_ledger,
        study["id"],
        [containers[0]["id"]],
        post=False,
    )

    rows = client.get(
        f"/study_radar/studies/{study['id']}/invoices", headers=sr_finance_headers
    ).json()
    assert draft["invoice_id"] in {row["id"] for row in rows}
    assert next(r for r in rows if r["id"] == draft["invoice_id"])["status"] == "draft"


def test_a_credit_note_reached_through_accounting_is_listed_too(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    invoice = _bill(
        client, sr_finance_headers, sr_ledger, study["id"], [containers[0]["id"]]
    )
    note = _credit_note(
        client,
        sr_finance_headers,
        sr_ledger,
        sponsor_partner,
        invoice["invoice_id"],
        Decimal("1000.00"),
    )

    rows = client.get(
        f"/study_radar/studies/{study['id']}/invoices", headers=sr_finance_headers
    ).json()
    assert {invoice["invoice_id"], note["id"]} <= {row["id"] for row in rows}


def test_a_study_with_no_billing_yet_lists_no_invoices(
    client, db, seeded_config, sr_finance_headers, sponsor_partner
):
    study, _ = _study_ready_to_bill(client, sr_finance_headers, sponsor_partner, db)
    rows = client.get(
        f"/study_radar/studies/{study['id']}/invoices", headers=sr_finance_headers
    )
    assert rows.status_code == 200, rows.text
    assert rows.json() == []


def test_listing_invoices_is_also_behind_view_financials(
    client,
    db,
    seeded_config,
    sr_technician_headers,
    sr_finance_headers,
    sponsor_partner,
):
    study, _ = _study_ready_to_bill(client, sr_finance_headers, sponsor_partner, db)
    response = client.get(
        f"/study_radar/studies/{study['id']}/invoices", headers=sr_technician_headers
    )
    assert response.status_code == 403


# ── Delete guard: a study with a live accounting invoice ───────────────────────


def test_a_study_with_an_invoice_cannot_be_deleted(
    client,
    db,
    seeded_config,
    sr_finance_headers,
    sr_admin_headers,
    sponsor_partner,
    sr_ledger,
):
    """``invoice_id`` is ``SET NULL`` on delete, so the generic FK-reference
    guard can't see it -- this is the one path that would otherwise silently
    sever accounting's only link back to the study."""
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(client, sr_finance_headers, sr_ledger, study["id"], [containers[0]["id"]])

    response = client.delete(
        f"/study_radar/studies/{study['id']}?reason=cleanup",
        headers=sr_admin_headers,
    )
    assert response.status_code == 409
    assert response.json()["code"] == "study.invoiced"

    # Untouched -- still there for the caller to cancel/archive instead.
    assert (
        client.get(
            f"/study_radar/studies/{study['id']}", headers=sr_admin_headers
        ).status_code
        == 200
    )


def test_a_draft_invoiced_study_is_still_blocked_from_deletion(
    client,
    db,
    seeded_config,
    sr_finance_headers,
    sr_admin_headers,
    sponsor_partner,
    sr_ledger,
):
    """The guard doesn't care whether the invoice is posted or still draft --
    the container is already linked, which is the thing that would be lost."""
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(
        client,
        sr_finance_headers,
        sr_ledger,
        study["id"],
        [containers[0]["id"]],
        post=False,
    )

    response = client.delete(
        f"/study_radar/studies/{study['id']}?reason=cleanup",
        headers=sr_admin_headers,
    )
    assert response.status_code == 409
    assert response.json()["code"] == "study.invoiced"


def test_bulk_delete_blocks_on_any_invoiced_study_in_the_selection(
    client,
    db,
    seeded_config,
    sr_finance_headers,
    sr_admin_headers,
    sponsor_partner,
    sr_ledger,
):
    invoiced, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(client, sr_finance_headers, sr_ledger, invoiced["id"], [containers[0]["id"]])
    clean, _ = _study_ready_to_bill(client, sr_finance_headers, sponsor_partner, db)

    response = client.post(
        "/study_radar/studies/bulk-delete",
        headers=sr_admin_headers,
        json={"ids": [invoiced["id"], clean["id"]], "reason": "cleanup"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "study.invoiced"

    # All-or-nothing -- the clean study must survive too.
    assert (
        client.get(
            f"/study_radar/studies/{clean['id']}", headers=sr_admin_headers
        ).status_code
        == 200
    )


# ── Revenue changes reach the audit trail ───────────────────────────────────────


def test_raising_and_posting_an_invoice_logs_the_revenue_change(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """Revenue invoiced moves the moment the invoice posts -- the bridge only
    reads posted documents -- and the audit trail says what it moved to."""
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(client, sr_finance_headers, sr_ledger, study["id"], [containers[0]["id"]])

    text = history(client, sr_finance_headers, study["id"])
    assert "Revenue updated." in text
    assert "revenue_invoiced:" in text


def test_a_draft_invoice_does_not_yet_move_recorded_revenue(
    client, db, seeded_config, sr_finance_headers, sponsor_partner, sr_ledger
):
    """A draft invoice is not yet revenue (the bridge only reads posted
    documents), so raising one without posting it logs nothing new here."""
    study, containers = _study_ready_to_bill(
        client, sr_finance_headers, sponsor_partner, db
    )
    _bill(
        client,
        sr_finance_headers,
        sr_ledger,
        study["id"],
        [containers[0]["id"]],
        post=False,
    )

    text = history(client, sr_finance_headers, study["id"])
    assert "Revenue updated." not in text
