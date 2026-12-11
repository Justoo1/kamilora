"""Bank-match suggestions for the lines auto-match leaves open: ranked, with
reasons, never in the wrong direction, and never reconciling anything."""

import uuid

from tests.helpers.users import bearer_for_email, create_verified_user


def _entry(
    client, headers, coa, journals, partner, *, date, amount, ref, money_in=True
):
    bank, other = coa["1010"]["id"], coa["4000"]["id"]
    debit_account, credit_account = (bank, other) if money_in else (other, bank)
    r = client.post(
        "/accounting/journal-entries",
        json={
            "journal_id": journals["BNK"]["id"],
            "date": date,
            "ref": ref,
            "lines": [
                {
                    "account_id": debit_account,
                    "debit": str(amount),
                    "partner_id": str(partner.id),
                },
                {"account_id": credit_account, "credit": str(amount)},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _statement_with_line(client, headers, journals, *, date, amount, memo):
    stmt = client.post(
        "/accounting/bank-statements",
        json={
            "journal_id": journals["BNK"]["id"],
            "date": date,
            "name": f"AI-STM-{uuid.uuid4().hex[:6]}",
        },
        headers=headers,
    )
    assert stmt.status_code == 201, stmt.text
    line = client.post(
        f"/accounting/bank-statements/{stmt.json()['id']}/lines",
        json={"date": date, "amount": str(amount), "payment_ref": memo},
        headers=headers,
    )
    assert line.status_code == 201, line.text
    return stmt.json()


def test_ranks_the_entry_the_memo_names_first_and_says_why(
    client, acct_admin_headers, coa, default_journals, default_partner
):
    tag = uuid.uuid4().hex[:6].upper()
    amount = 1000 + int(uuid.uuid4().int % 9000)  # unique to this test
    named = _entry(
        client,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        date="2026-03-10",
        amount=amount,
        ref=f"INV-{tag}",
    )
    _entry(
        client,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        date="2026-03-01",
        amount=amount,
        ref=f"OTHER-{tag}",
    )
    _entry(  # same amount, money OUT: never a match for money in
        client,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        date="2026-03-10",
        amount=amount,
        ref=f"OUT-{tag}",
        money_in=False,
    )
    stmt = _statement_with_line(
        client,
        acct_admin_headers,
        default_journals,
        date="2026-03-10",
        amount=amount,
        memo=f"Payment for INV-{tag}, thank you",
    )

    r = client.get(
        f"/accounting/bank-statements/{stmt['id']}/suggestions",
        headers=acct_admin_headers,
    )

    assert r.status_code == 200, r.text
    (line,) = r.json()
    best, *rest = line["suggestions"]
    assert best["move_id"] == named["id"]
    assert best["exact_amount"] is True
    assert f"Memo mentions INV-{tag}" in best["reasons"]
    assert "Same amount" in best["reasons"] and "Same day" in best["reasons"]
    assert rest and rest[0]["score"] < best["score"]
    refs = {s["move_ref"] for s in line["suggestions"]}
    assert not any(ref.startswith("OUT-") for ref in refs)
    # Suggestions only: the line is still open.
    detail = client.get(
        f"/accounting/bank-statements/{stmt['id']}", headers=acct_admin_headers
    ).json()
    assert detail["lines"][0]["is_reconciled"] is False


def test_needs_bank_reconciliation_read(client, db, acct_company, default_journals):
    email = f"nobank_{uuid.uuid4().hex[:8]}@test.com"
    create_verified_user(db, email=email, company_id=acct_company.id)
    r = client.get(
        f"/accounting/bank-statements/{uuid.uuid4()}/suggestions",
        headers=bearer_for_email(email),
    )
    assert r.status_code == 403


def test_the_assistant_reads_them_by_statement_name(
    client,
    db,
    acct_admin_creds,
    acct_admin_headers,
    coa,
    default_journals,
    default_partner,
):
    from api.v1.ai_assistant.tool_context import build_tool_context
    from api.v1.ai_assistant.tools import execute_tool
    from api.v1.users.models import User

    tag = uuid.uuid4().hex[:6].upper()
    _entry(
        client,
        acct_admin_headers,
        coa,
        default_journals,
        default_partner,
        date="2026-04-02",
        amount=777,
        ref=f"INV-{tag}",
    )
    stmt = _statement_with_line(
        client,
        acct_admin_headers,
        default_journals,
        date="2026-04-02",
        amount=777,
        memo=f"INV-{tag}",
    )
    admin = db.query(User).filter(User.email == acct_admin_creds["email"]).one()
    ctx = build_tool_context(db, user_id=admin.id, conversation_id=uuid.uuid4())

    outcome = execute_tool(
        db, ctx, name="suggest_bank_matches", arguments={"statement": stmt["name"]}
    )

    assert outcome.status == "ok", outcome.content
    assert f"Memo mentions INV-{tag}" in outcome.content
    assert f"/accounting/bank-reconciliation/{stmt['id']}" in outcome.content
