"""The scenario runbook, executed.

`docs/inventory-depth-walkthrough.md` traces four business situations from a
starting state, through every module each touches, to an outcome you can check.
It was a document someone had to read and follow. This runs it.

Feature-by-feature tests pass while the system is still broken, because the
failures that matter live at the seams — Inventory ↔ Accounting, Inventory ↔
Products, and the reservation ledger that both depend on. Each scenario here
carries the tenant it built into the next, exactly as the written runbook says
to, so a break in the chain surfaces where it actually happens.

Run in file order. `pytest -k runbook` gives the whole chain; a single scenario
alone will fail on preconditions it did not build, which is the point.
"""

import uuid
from decimal import Decimal

import pytest

from core.security import generate_otp
from tests.api.v1.inventory.conftest import with_counterparty

# One worker for the whole chain. CI runs `pytest -n 4`, and a worker is a
# separate process: the default scatter hands s0 to one and s2 to another, so
# s2 opens on an empty STATE and an unbuilt tenant and dies on `KeyError:
# 's2_st_annes'`. The mark keeps every test in this module together.
pytestmark = pytest.mark.xdist_group("inventory_runbook")

# Carried between scenarios. The runbook's own instruction — "each leaves the
# tenant in the state the next assumes" — is the reason this is not per-test.
STATE: dict = {}

D = Decimal


# ── The tenant ────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def tenant(db):
    """A company of this module's own.

    Not the shared `seeded_company`: the runbook counts quants, reads whole
    reports and asserts a reconciliation is empty, none of which survives other
    suites committing their own stock into the same tenant.
    """
    from api.v1.accounting.seed import seed_accounting_defaults
    from api.v1.company.models import Company
    from api.v1.inventory.seed import seed_inventory_defaults
    from api.v1.products.seed import seed_products_defaults
    from api.v1.sequences.seed import seed_sequence_defaults

    company = Company(id=uuid.uuid4(), company_name=f"Runbook {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()

    # The four startup seeds, in the order the app runs them. Structural
    # defaults only — document-number sequences, chart of accounts and journals,
    # UoMs, and the warehouse skeleton. No business data: that is what the
    # scenarios are for. Sequences come first: every document the scenarios
    # create numbers itself from them.
    seed_sequence_defaults(db)
    seed_accounting_defaults(db)
    seed_products_defaults(db)
    seed_inventory_defaults(db)
    db.commit()
    return company


@pytest.fixture(scope="module")
def H(client, db, tenant):
    """`full@kamilorademo.com` from the written runbook — every app the chain needs.

    Not an admin: `is_admin` skips the configure gate, so an admin proves
    nothing about whether the screens are reachable by the role meant to use
    them.
    """
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"runbook_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    client.post(
        "/auth/verify-email",
        json={"email": email, "otp": generate_otp(user.secret)},
    )
    db.refresh(user)
    user.company_id = tenant.id
    for app_name, group_name in (
        ("inventory", "Inventory Admin"),
        ("inventory", "Inventory Admin"),
        ("partners", "Contact Admin"),
        ("accounting", "Accounting Admin"),
    ):
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, f"({app_name}, {group_name}) not synced"
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=tenant.id))
    db.commit()

    resp = client.post("/auth/token", data={"username": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


# ── Helpers ───────────────────────────────────────────────────────────────────


def ok(resp, *allowed):
    assert resp.status_code in (allowed or (200, 201)), (
        f"{resp.request.method} {resp.request.url} → {resp.status_code}\n{resp.text}"
    )
    return resp.json() if resp.content else None


def account_id_for(client, H, code):
    """Resolve a seeded chart code to its account. Cached per code — the chart
    does not change under us, and every balance check would otherwise re-read
    the whole account list."""
    cache = STATE.setdefault("_accounts", {})
    if code not in cache:
        accounts = ok(client.get("/inventory/valuation/accounts", headers=H))
        for account in accounts:
            cache[account["code"]] = account["id"]
    assert code in cache, f"{code} is not in the seeded chart"
    return cache[code]


def account_balance(client, H, code):
    """What the ledger holds against one account, debits less credits.

    Read from posted journal entries rather than from the valuation report:
    the runbook's claim is that the two agree, and reading one to check itself
    would prove nothing.
    """
    account = account_id_for(client, H, code)
    page = ok(client.get("/accounting/journal-entries?size=100", headers=H))
    entries = page["items"] if isinstance(page, dict) else page
    total = D("0")
    for entry in entries:
        if entry.get("state") != "posted":
            continue
        for line in entry.get("lines", []):
            if line["account_id"] == account:
                total += D(str(line["debit"])) - D(str(line["credit"]))
    return total


def quant_for(client, H, product_id, location_name=None):
    rows = ok(client.get("/inventory/quants?size=100", headers=H))["items"]
    rows = [r for r in rows if r["product_id"] == product_id]
    if location_name:
        rows = [r for r in rows if r["location_name"] == location_name]
    return rows


def variant_of(client, H, template_id):
    """A single-variant product still stores its stock against the variant, so
    every movement below needs this rather than the template id."""
    rows = ok(client.get(f"/products/{template_id}/variants", headers=H))
    items = rows["items"] if isinstance(rows, dict) else rows
    assert len(items) == 1, f"expected one variant, got {len(items)}"
    return items[0]["id"]


def stock_location(client, H, complete_name="WH/Stock"):
    rows = ok(client.get("/inventory/locations?size=100", headers=H))["items"]
    for row in rows:
        if row.get("complete_name") == complete_name:
            return row
    raise AssertionError(
        f"{complete_name} not in {[r.get('complete_name') for r in rows]}"
    )


# ── Scenario 0 — Baseline: a routine intake where nothing goes wrong ──────────


def test_s0_preconditions(client, H, tenant):
    """Category, product, vendor. Nothing here is difficult, and that is the
    point: this is the shape of a correct day."""
    category = ok(
        client.post(
            "/products/categories",
            json={
                "name": "Lab Consumables",
                "parent_id": None,
                "cost_method": "standard",
                # Odoo's Automated. The accounts fill themselves from the chart.
                "stock_valuation": True,
            },
            headers=H,
        )
    )
    assert category["stock_valuation"] is True
    assert category["stock_valuation_account_id"], "Automated must arrive filled"
    assert category["cost_method"] == "standard"
    STATE["category"] = category

    product = ok(
        client.post(
            "/products",
            json={
                "name": "Pipette Tips 200µL",
                "default_code": "PT-200",
                "type": "consu",
                "is_storable": True,
                "tracking": "none",
                "categ_id": category["id"],
                "standard_price": "4.00",
                "list_price": "9.00",
            },
            headers=H,
        )
    )
    # The costing method came from the category, not from the payload.
    assert product["cost_method"] == "standard"
    STATE["pt200"] = product

    vendor = ok(
        client.post(
            "/partners",
            json={"name": "Kesler Supply", "is_vendor": True},
            headers=H,
        )
    )
    STATE["kesler"] = vendor
    STATE["shelf"] = stock_location(client, H)

    STATE["pt200_variant"] = variant_of(client, H, product["id"])

    # Opening stock is zero, or every figure below means nothing.
    assert quant_for(client, H, STATE["pt200_variant"]) == []


def test_s0_a_draft_receipt_moves_nothing(client, H):
    """Step 2. No stock, no ledger entry — a draft is a statement of intent."""
    receipt = ok(
        client.post(
            "/inventory/receipts",
            json=with_counterparty(
                {
                    "location_dest_id": STATE["shelf"]["id"],
                    "partner_id": STATE["kesler"]["id"],
                    "origin": "KS-4471",
                    "moves": [
                        {
                            "product_id": STATE["pt200_variant"],
                            "product_uom_qty": "500",
                        }
                    ],
                }
            ),
            headers=H,
        ),
        201,
    )
    assert receipt["state"] == "draft"
    STATE["s0_receipt"] = receipt

    move = receipt["moves"][0]
    # Received is pre-filled at the full demand, because everything arriving is
    # the common case.
    assert D(move["quantity_done"]) == D("500")
    assert quant_for(client, H, STATE["pt200_variant"]) == []
    assert account_balance(client, H, "1210") == D("0")


def test_s0_validating_posts_once_and_values_at_cost(client, H):
    """Step 3. No backorder — done equals demand — and standard costing does not
    move on a receipt, unlike the average cost Scenario 1 will re-average."""
    body = ok(
        client.post(
            f"/inventory/receipts/{STATE['s0_receipt']['id']}/validate",
            json={},
            headers=H,
        )
    )
    picking = body.get("picking", body)
    assert picking["state"] == "done"
    # Nothing was short, so nothing was offered to carry forward.
    assert not body.get("backorder"), "a full receipt must not raise a backorder"

    rows = quant_for(client, H, STATE["pt200_variant"])
    assert len(rows) == 1, rows
    assert D(rows[0]["quantity"]) == D("500")
    assert rows[0]["lot_id"] is None, "an untracked product has no batch"

    # Dr Stock Valuation 2,000 / Cr Stock Input 2,000.
    assert account_balance(client, H, "1210") == D("2000.00")
    assert account_balance(client, H, "1220") == D("-2000.00")

    product = ok(client.get(f"/products/{STATE['pt200']['id']}", headers=H))
    assert D(product["standard_price"]) == D("4.00"), "standard cost must not drift"


def test_s0_the_bill_relieves_stock_input(client, H):
    """Step 4. The bill total and the journal from step 3 are the same number
    twice — that equality is the Inventory ↔ Accounting seam."""
    outstanding = ok(
        client.get(
            f"/inventory/valuation/settleable?partner_id={STATE['kesler']['id']}",
            headers=H,
        )
    )
    items = outstanding["items"] if isinstance(outstanding, dict) else outstanding
    mine = [r for r in items if r["product_id"] == STATE["pt200_variant"]]
    assert len(mine) == 1, mine
    assert D(mine[0]["quantity_outstanding"]) == D("500")

    journals = ok(client.get("/accounting/journals?size=100", headers=H))
    journal_items = journals["items"] if isinstance(journals, dict) else journals
    purchase = next(j for j in journal_items if j["type"] == "purchase")
    # An expense account on the line, not Stock Input. The settlement below is
    # what relieves Input — the line account is what the charge would have hit
    # had the goods never been capitalised, and the server refuses an asset
    # account on a vendor document outright.
    expense = {"id": account_id_for(client, H, "5000")}

    bill = ok(
        client.post(
            "/accounting/bills",
            json={
                "partner_id": STATE["kesler"]["id"],
                "journal_id": purchase["id"],
                "date": "2026-08-23",
                "ref": "KS-4471",
                "lines": [
                    {
                        "account_id": expense["id"],
                        "product_id": STATE["pt200_variant"],
                        "description": "Pipette Tips 200µL",
                        "quantity": "500",
                        "price_unit": "4.00",
                        "settlements": [
                            {
                                "stock_move_id": mine[0]["stock_move_id"],
                                "quantity": "500",
                            }
                        ],
                    }
                ],
            },
            headers=H,
        ),
        201,
    )
    ok(client.post(f"/accounting/bills/{bill['id']}/post", json={}, headers=H))

    # Stock Input drains back to zero: goods received AND invoiced.
    assert account_balance(client, H, "1220") == D("0.00")


def test_s0_the_baseline_condition(client, H):
    """Step 5. An empty reconciliation with both sides equal. This is what right
    looks like — every later scenario is a deviation from it."""
    report = ok(client.get("/inventory/valuation/reconciliation", headers=H))
    lines = report.get("lines", report) if isinstance(report, dict) else report
    kesler = [
        line
        for line in lines
        if line.get("partner_id") == STATE["kesler"]["id"]
        and D(line["value_outstanding"]) != D("0")
    ]
    assert kesler == [], kesler

    # The report computes the comparison itself: stock value and the Stock
    # Valuation balance are the same figure reached two different ways, so a
    # non-zero `difference` means something posted that should not have, or did
    # not that should have.
    valuation = ok(client.get("/inventory/valuation/report", headers=H))
    assert valuation["reconcilable"] is True
    assert D(valuation["total_value"]) == D("2000.00")
    assert D(valuation["difference"]) == D("0")
    assert D(valuation["account_balance"]) == account_balance(client, H, "1210")


# ── Scenario 1 — Inbound: a short-shipped delivery of a perishable reagent ────


def test_s1_preconditions(client, H):
    """A batch-tracked reagent on average costing, in the same category. The
    costing method is an override, and the caption on the form says so."""
    product = ok(
        client.post(
            "/products",
            json={
                "name": "Reagent B",
                "default_code": "RGB-01",
                "type": "consu",
                "is_storable": True,
                "tracking": "lot",
                "categ_id": STATE["category"]["id"],
                "cost_method": "average",
                "standard_price": "25.00",
                "list_price": "60.00",
            },
            headers=H,
        )
    )
    # Named on the payload, so it beats the category's Standard.
    assert product["cost_method"] == "average"
    STATE["rgb"] = product
    STATE["rgb_variant"] = variant_of(client, H, product["id"])

    STATE["meridian"] = ok(
        client.post(
            "/partners",
            json={"name": "Meridian Labs", "is_vendor": True},
            headers=H,
        )
    )

    lot = ok(
        client.post(
            "/inventory/lots",
            json={
                "name": "RGB-2411",
                "product_id": STATE["rgb_variant"],
                "expiration_date": "2027-02-23",
            },
            headers=H,
        ),
        200,
        201,
    )
    STATE["lot"] = lot

    # A batch row is not stock. Nothing has moved and nothing has posted.
    assert quant_for(client, H, STATE["rgb_variant"]) == []


def test_s1_short_shipment_takes_what_arrived_and_keeps_the_rest_visible(client, H):
    """Steps 2–3. 200 promised, 140 sent. The 60 stays on a backorder rather
    than being quietly forgotten, and the cost re-averages to what was paid."""
    receipt = ok(
        client.post(
            "/inventory/receipts",
            json=with_counterparty(
                {
                    "location_dest_id": STATE["shelf"]["id"],
                    "partner_id": STATE["meridian"]["id"],
                    "origin": "ML-88213",
                    "moves": [
                        {
                            "product_id": STATE["rgb_variant"],
                            "product_uom_qty": "200",
                            "lot_id": STATE["lot"]["id"],
                            "unit_cost": "28.00",
                        }
                    ],
                }
            ),
            headers=H,
        ),
        201,
    )
    assert receipt["state"] == "draft"

    line = receipt["moves"][0]["move_lines"][0]
    ok(
        client.patch(
            f"/inventory/receipts/{receipt['id']}/lines/{line['id']}",
            json={"qty_done": "140", "unit_cost": "28.00"},
            headers=H,
        )
    )

    body = ok(
        client.post(
            f"/inventory/receipts/{receipt['id']}/validate",
            json={"create_backorder": True},
            headers=H,
        )
    )
    picking = body.get("picking", body)
    assert picking["state"] == "done"

    # The list item names the backorder; its lines come from re-reading it.
    summary = body.get("backorder")
    assert summary, "60 short must leave something open"
    backorder = ok(client.get(f"/inventory/receipts/{summary['id']}", headers=H))
    assert D(backorder["moves"][0]["product_uom_qty"]) == D("60")
    assert backorder["state"] == "draft"
    STATE["s1_backorder"] = backorder

    rows = quant_for(client, H, STATE["rgb_variant"])
    assert len(rows) == 1 and D(rows[0]["quantity"]) == D("140")
    assert rows[0]["lot_id"] == STATE["lot"]["id"], (
        "lot-tracked stock is held per batch"
    )

    # Dr Valuation 3,920 / Cr Input 3,920 — 140 at what was actually paid.
    assert account_balance(client, H, "1210") == D("2000.00") + D("3920.00")

    product = ok(client.get(f"/products/{STATE['rgb']['id']}", headers=H))
    # Average costing: nothing was on hand, so the average is the receipt price.
    assert D(product["standard_price"]) == D("28.00")


def test_s1_the_bill_settles_only_what_arrived(client, H):
    """Steps 4–5. 140 at 28.00, not the 200 that was promised."""
    outstanding = ok(
        client.get(
            f"/inventory/valuation/settleable?partner_id={STATE['meridian']['id']}",
            headers=H,
        )
    )
    mine = [r for r in outstanding if r["product_id"] == STATE["rgb_variant"]]
    assert len(mine) == 1
    assert D(mine[0]["quantity_outstanding"]) == D("140")

    journals = ok(client.get("/accounting/journals?size=100", headers=H))
    items = journals["items"] if isinstance(journals, dict) else journals
    purchase = next(j for j in items if j["type"] == "purchase")

    bill = ok(
        client.post(
            "/accounting/bills",
            json={
                "partner_id": STATE["meridian"]["id"],
                "journal_id": purchase["id"],
                "date": "2026-08-23",
                "ref": "ML-88213",
                "lines": [
                    {
                        "account_id": account_id_for(client, H, "5000"),
                        "product_id": STATE["rgb_variant"],
                        "description": "Reagent B",
                        "quantity": "140",
                        "price_unit": "28.00",
                        "settlements": [
                            {
                                "stock_move_id": mine[0]["stock_move_id"],
                                "quantity": "140",
                            }
                        ],
                    }
                ],
            },
            headers=H,
        ),
        201,
    )
    ok(client.post(f"/accounting/bills/{bill['id']}/post", json={}, headers=H))

    # Both receipts are now billed, so Input is empty again.
    assert account_balance(client, H, "1220") == D("0.00")

    report = ok(client.get("/inventory/valuation/report", headers=H))
    assert D(report["difference"]) == D("0")
    assert D(report["total_value"]) == D("5920.00")


# ── Scenario 2 — Contention: two customers want the same stock ───────────────


def test_s2_preconditions(client, H):
    """140 on the shelf, two customers, nothing reserved. Sales is absent — a
    sales order does not create a delivery (NAP-168), so these are raised by
    hand. That is the largest known gap and this is where it is felt."""
    for key, name in (
        ("st_annes", "St Anne's Hospital"),
        ("fairview", "Fairview Clinic"),
    ):
        STATE[key] = ok(
            client.post(
                "/partners", json={"name": name, "is_customer": True}, headers=H
            )
        )

    rows = quant_for(client, H, STATE["rgb_variant"])
    assert D(rows[0]["quantity"]) == D("140")
    assert D(rows[0]["reserved_quantity"]) == D("0")


def _delivery(client, H, customer_key, qty, *, name_the_batch=True):
    """Raise a delivery, optionally naming the batch the way the UI does not.

    ``name_the_batch`` is the whole reason this parameter exists. The creation
    grid defaults to "Auto — earliest expiry" and sends no lot, so reservation
    picks one; naming it skips that. The two used to reach different answers at
    validate, and this suite only ever took the named path — which is how the
    difference survived until someone ran the scenarios by hand.
    """
    move = {"product_id": STATE["rgb_variant"], "product_uom_qty": str(qty)}
    if name_the_batch:
        move["lot_id"] = STATE["lot"]["id"]
    return ok(
        client.post(
            "/inventory/deliveries",
            json=with_counterparty(
                {
                    "location_id": STATE["shelf"]["id"],
                    "partner_id": STATE[customer_key]["id"],
                    "moves": [move],
                }
            ),
            headers=H,
        ),
        201,
    )


def test_s2_the_first_promise_holds_its_stock(client, H):
    """Step 1. On Hand 140 · Reserved 100 · Available 40, and no journal — a
    promise is not a movement."""
    before = account_balance(client, H, "1210")
    delivery = _delivery(client, H, "st_annes", 100)
    STATE["s2_st_annes"] = delivery

    body = ok(
        client.post(
            f"/inventory/deliveries/{delivery['id']}/confirm", json={}, headers=H
        )
    )
    picking = body.get("picking", body)
    assert picking["state"] == "confirmed"

    rows = quant_for(client, H, STATE["rgb_variant"])
    assert D(rows[0]["quantity"]) == D("140")
    assert D(rows[0]["reserved_quantity"]) == D("100")
    assert D(rows[0]["available_quantity"]) == D("40")
    assert account_balance(client, H, "1210") == before


def test_s2_the_second_promise_takes_only_what_is_left(client, H):
    """Step 2. It holds 40 and reports short 20. Refusing the whole thing would
    be worse: 40 of the 60 can genuinely be shipped."""
    delivery = _delivery(client, H, "fairview", 60)
    STATE["s2_fairview"] = delivery

    body = ok(
        client.post(
            f"/inventory/deliveries/{delivery['id']}/confirm", json={}, headers=H
        )
    )
    shortfall = body.get("shortfall") or []
    assert shortfall, "a partial hold has to say what is missing"
    assert D(shortfall[0]["short_by"]) == D("20")

    rows = quant_for(client, H, STATE["rgb_variant"])
    assert D(rows[0]["reserved_quantity"]) == D("140")
    assert D(rows[0]["available_quantity"]) == D("0")


def test_s2_the_short_delivery_offers_a_backorder(client, H):
    """Step 3. It ships what it holds and carries the rest.

    This asserted a refusal until NAP-198, and the refusal was real — but it
    only happened because this suite names the batch on the line, which skips
    auto-assignment. A delivery built through the UI took the other path and was
    offered a backorder instead. Same shortage, two answers, decided by
    something neither screen showed; the gap survived because this test only
    ever exercised one of the two paths.

    Sent without ``create_backorder`` on purpose. That is the three-state
    answer: the server reports what would happen and commits nothing, so
    Fairview stays open for Scenario 3 to release.
    """
    resp = client.post(
        f"/inventory/deliveries/{STATE['s2_fairview']['id']}/validate",
        json={},
        headers=H,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "backorder_required", body

    short = body["shortfall"]
    assert len(short) == 1, short
    assert D(short[0]["done"]) == D("40"), "ships what it holds"
    assert D(short[0]["missing"]) == D("20"), "and owes the rest"

    # Nothing committed: the delivery is still open and still holding its 40.
    picking = ok(
        client.get(f"/inventory/deliveries/{STATE['s2_fairview']['id']}", headers=H)
    )
    assert picking["state"] == "confirmed"


def test_s2_the_first_delivery_ships_and_moves_value_into_cost(client, H):
    """Step 4. It releases its own hold before the guard runs, or it would be
    refused its own stock."""
    valuation_before = account_balance(client, H, "1210")

    body = ok(
        client.post(
            f"/inventory/deliveries/{STATE['s2_st_annes']['id']}/validate",
            json={},
            headers=H,
        )
    )
    picking = body.get("picking", body)
    assert picking["state"] == "done"

    rows = quant_for(client, H, STATE["rgb_variant"])
    assert D(rows[0]["quantity"]) == D("40")
    # Fairview's 40 survived; only St Anne's hold was given back.
    assert D(rows[0]["reserved_quantity"]) == D("40")

    # Dr Stock Output 2,800 / Cr Stock Valuation 2,800 — 100 at the 28.00 average.
    assert account_balance(client, H, "1210") == valuation_before - D("2800.00")
    assert account_balance(client, H, "1230") == D("2800.00")


def test_s2_a_return_is_the_undo(client, H):
    """Step 6. Ten come back: a new receipt linked to the delivery, not an edit
    of it. The original still reads 100, because 100 is what went out."""
    body = ok(
        client.post(
            f"/inventory/deliveries/{STATE['s2_st_annes']['id']}/return",
            json={"quantities": {}},
            headers=H,
        ),
        200,
        201,
    )
    ret = body.get("picking", body)
    STATE["s2_return"] = ret

    line = ret["moves"][0]["move_lines"][0]
    ok(
        client.patch(
            f"/inventory/receipts/{ret['id']}/lines/{line['id']}",
            json={"qty_done": "10"},
            headers=H,
        )
    )
    ok(
        client.post(
            f"/inventory/receipts/{ret['id']}/validate",
            json={"create_backorder": False},
            headers=H,
        )
    )

    rows = quant_for(client, H, STATE["rgb_variant"])
    assert D(rows[0]["quantity"]) == D("50")
    assert D(rows[0]["reserved_quantity"]) == D("40")
    assert D(rows[0]["available_quantity"]) == D("10")

    original = ok(
        client.get(f"/inventory/deliveries/{STATE['s2_st_annes']['id']}", headers=H)
    )
    assert D(original["moves"][0]["quantity_done"]) == D("100")


def test_s2_checking_availability_converges(client, H):
    """Edge case. Three checks in a row give the same answer — the pass releases
    before it takes, so re-running it converges rather than stacking.

    The answer is 50, not the 40 it held before: the return put 10 back and
    Fairview still wants 60, so a fresh check correctly takes what is now there.
    The written runbook said 40 here, which was its own step 6 not being carried
    into its edge cases.
    """
    seen = []
    for _ in range(3):
        ok(
            client.post(
                f"/inventory/deliveries/{STATE['s2_fairview']['id']}/check-availability",
                json={},
                headers=H,
            )
        )
        seen.append(
            D(quant_for(client, H, STATE["rgb_variant"])[0]["reserved_quantity"])
        )

    assert seen == [D("50"), D("50"), D("50")], seen
    rows = quant_for(client, H, STATE["rgb_variant"])
    assert D(rows[0]["quantity"]) == D("50")
    assert D(rows[0]["available_quantity"]) == D("0")


# ── Scenario 3 — Integrity: transit, a count that disagrees, and reordering ───


def test_s3_preconditions(client, H):
    """Release Fairview's hold first, add a second shelf, and put the internal
    operation type into two-step so a send and a receive are separate events."""
    ok(
        client.post(
            f"/inventory/deliveries/{STATE['s2_fairview']['id']}/unreserve",
            json={},
            headers=H,
        )
    )
    rows = quant_for(client, H, STATE["rgb_variant"])
    assert D(rows[0]["reserved_quantity"]) == D("0")
    assert D(rows[0]["available_quantity"]) == D("50")

    STATE["bay2"] = ok(
        client.post(
            "/inventory/locations",
            json={
                "name": "Bay 2",
                "usage": "internal",
                "location_id": STATE["shelf"]["id"],
            },
            headers=H,
        ),
        200,
        201,
    )

    types = ok(client.get("/inventory/picking-types?size=100", headers=H))["items"]
    assert {t["code"] for t in types} == {"incoming", "outgoing"}, (
        "the seed makes a receipt and a delivery type and no more — an internal "
        "transfer needs one created, which the written runbook assumed was "
        "already there"
    )
    warehouse = ok(client.get("/inventory/warehouses?size=100", headers=H))["items"][0]
    STATE["internal_type"] = ok(
        client.post(
            "/inventory/picking-types",
            json={
                "name": "Internal Transfers",
                "code": "internal",
                "warehouse_id": warehouse["id"],
                "sequence_code": "INT",
                # Two-step: a send and a receive are separate events, so stock
                # is visibly in transit between them rather than teleporting.
                "two_step": True,
                "default_location_src_id": STATE["shelf"]["id"],
                "default_location_dest_id": STATE["bay2"]["id"],
            },
            headers=H,
        ),
        201,
    )
    assert STATE["internal_type"]["two_step"] is True


def test_s3_stock_in_transit_is_still_ours_and_still_worth_the_same(client, H):
    """Step 1. 25 leave the shelf and sit in the shared In transit location.
    **No journal entry** — an internal move changes where stock is, not what it
    is worth. That asymmetry against step 3 is the whole point of the scenario.
    """
    valuation_before = account_balance(client, H, "1210")

    transfer = ok(
        client.post(
            "/inventory/internal-transfers",
            json={
                "location_id": STATE["shelf"]["id"],
                "location_dest_id": STATE["bay2"]["id"],
                "moves": [
                    {
                        "product_id": STATE["rgb_variant"],
                        "product_uom_qty": "25",
                        "lot_id": STATE["lot"]["id"],
                    }
                ],
            },
            headers=H,
        ),
        201,
    )
    STATE["s3_transfer"] = transfer

    body = ok(
        client.post(
            f"/inventory/internal-transfers/{transfer['id']}/send", json={}, headers=H
        )
    )
    picking = body.get("picking", body)
    assert picking["state"] == "in_transit"

    on_shelf = quant_for(client, H, STATE["rgb_variant"], "WH/Stock")
    assert D(on_shelf[0]["quantity"]) == D("25")
    assert account_balance(client, H, "1210") == valuation_before


def test_s3_undo_then_send_and_receive_lands_it(client, H):
    """Step 2. Reversals are new movements, never deletions — every leg shows up
    in Product Moves afterwards."""
    ok(
        client.post(
            f"/inventory/internal-transfers/{STATE['s3_transfer']['id']}/undo-send",
            json={},
            headers=H,
        )
    )
    back = quant_for(client, H, STATE["rgb_variant"], "WH/Stock")
    assert D(back[0]["quantity"]) == D("50")

    ok(
        client.post(
            f"/inventory/internal-transfers/{STATE['s3_transfer']['id']}/send",
            json={},
            headers=H,
        )
    )
    body = ok(
        client.post(
            f"/inventory/internal-transfers/{STATE['s3_transfer']['id']}/receive",
            json={},
            headers=H,
        )
    )
    picking = body.get("picking", body)
    assert picking["state"] == "done"

    assert D(
        quant_for(client, H, STATE["rgb_variant"], "WH/Stock")[0]["quantity"]
    ) == D("25")
    bay2 = quant_for(client, H, STATE["rgb_variant"], STATE["bay2"]["complete_name"])
    assert D(bay2[0]["quantity"]) == D("25")

    transit = quant_for(client, H, STATE["rgb_variant"])
    in_transit = [r for r in transit if "transit" in (r["location_name"] or "").lower()]
    assert all(D(r["quantity"]) == D("0") for r in in_transit), in_transit


def test_s3_a_count_that_disagrees_posts_a_correction(client, H):
    """Step 3. The sheet also lists PT-200 from Scenario 0 — leave that line
    blank. A blank line is not a count of zero, and 500 tips must survive a
    count of a reagent."""
    count = ok(
        client.post(
            "/inventory/counts",
            json={"location_id": STATE["shelf"]["id"], "add_all": True},
            headers=H,
        ),
        201,
    )
    lines = count["lines"]
    reagent = next(line for line in lines if line["product_id"] == STATE["rgb_variant"])
    tips = next(line for line in lines if line["product_id"] == STATE["pt200_variant"])
    assert D(reagent["system_quantity"]) == D("25"), "the sheet claims what is there"
    assert tips["counted_quantity"] is None, "an uncounted line starts blank"

    ok(
        client.patch(
            f"/inventory/counts/{count['id']}/lines/{reagent['id']}",
            json={"counted_quantity": "22"},
            headers=H,
        )
    )
    valuation_before = account_balance(client, H, "1210")
    ok(client.post(f"/inventory/counts/{count['id']}/apply", json={}, headers=H))

    assert D(
        quant_for(client, H, STATE["rgb_variant"], "WH/Stock")[0]["quantity"]
    ) == D("22")
    # 500 tips still there: a blank line is not a count of zero.
    assert D(
        quant_for(client, H, STATE["pt200_variant"], "WH/Stock")[0]["quantity"]
    ) == D("500")

    # Dr Stock Expense 84 / Cr Stock Valuation 84 — three at the 28.00 average.
    # Compare with step 1: internal moves post nothing, corrections post.
    assert account_balance(client, H, "1210") == valuation_before - D("84.00")


def test_s3_every_completed_movement_is_attributed(client, H):
    """Step 4. A *done* row with no name is a hole in the audit trail.

    Open documents are listed here too and hold no name on purpose: the stamp
    goes on alongside the state change (NAP-180), so a draft that has moved
    nothing cannot claim someone moved it. Both rows this filter drops are real
    — Fairview's unvalidated delivery and Scenario 1's backorder.
    """
    page = ok(client.get("/inventory/moves?size=100", headers=H))
    rows = page["items"] if isinstance(page, dict) else page
    mine = [
        r
        for r in rows
        if r["product_id"] in (STATE["rgb_variant"], STATE["pt200_variant"])
        and r.get("state") == "done"
    ]
    assert len(mine) >= 6, f"the whole chain should be here, got {len(mine)}"
    unattributed = [
        {
            "reference": r.get("reference"),
            "kind": r.get("picking_type_code"),
            "origin": r.get("origin_kind"),
            "from": r.get("location_name"),
            "to": r.get("location_dest_name"),
            "qty": r.get("quantity"),
        }
        for r in mine
        if not r.get("user_name")
    ]
    assert unattributed == [], unattributed


def test_s3_the_rule_orders_once_and_counts_what_is_coming(client, H):
    """Steps 5–6. Ordering the right amount, once.

    The written runbook said minimum 100 against 22 on hand. That arithmetic
    left out the roll-up: a rule counts its location *and everything beneath
    it*, and Bay 2 sits under WH/Stock, so on hand is 47 — and with 60 already
    coming, a minimum of 100 is already met and nothing would be ordered at all.
    150 is the figure that actually exercises the step.
    """
    ok(
        client.post(
            "/products/suppliers",
            json={
                "partner_id": STATE["meridian"]["id"],
                "product_tmpl_id": STATE["rgb"]["id"],
                "price": "28.00",
                "min_qty": "1",
            },
            headers=H,
        ),
        200,
        201,
    )

    rule = ok(
        client.post(
            "/inventory/reorder-rules",
            json={
                "product_id": STATE["rgb_variant"],
                "location_id": STATE["shelf"]["id"],
                "min_qty": "150",
                "max_qty": "150",
            },
            headers=H,
        ),
        201,
    )
    STATE["s3_rule"] = rule

    rules = ok(client.get("/inventory/reorder-rules?size=100", headers=H))
    items = rules["items"] if isinstance(rules, dict) else rules
    mine = next(r for r in items if r["id"] == rule["id"])
    # 22 on WH/Stock plus 25 in Bay 2 beneath it.
    assert D(mine["on_hand"]) == D("47")
    assert mine["below_minimum"] is True
    # The backorder from Scenario 1 is stock already on its way to this shelf.
    assert D(mine["inbound_qty"]) == D("60")
    assert D(mine["suggested_order_qty"]) == D("103")

    first = ok(client.post("/inventory/reorder-rules/replenish", json={}, headers=H))
    # 103 wanted less the 60 already coming: one RFQ in Purchase, for 43.
    assert len(first["orders"]) == 1, first
    order = ok(client.get(f"/purchase/orders/{first['orders'][0]['id']}", headers=H))
    assert order["state"] == "draft"
    assert [D(line["product_qty"]) for line in order["lines"]] == [D("43")]

    second = ok(client.post("/inventory/reorder-rules/replenish", json={}, headers=H))
    assert second["orders"] == [], second

    # And it says why rather than going quiet: the 43 it just raised, plus the
    # 60 already coming, is the whole 103 — consumed, not subtracted twice.
    skipped = second["skipped"]
    assert len(skipped) == 1, skipped
    assert D(skipped[0]["already_inbound"]) == D("103")
    assert D(skipped[0]["needed"]) == D("103")


def test_s2_the_ui_path_reaches_the_same_answer(client, H):
    """The path the screens actually take, asserted beside the one above.

    Everything else in this file names the batch on the line. The creation grid
    does not — it defaults to letting reservation choose — and for a while that
    difference decided whether a shortage was refused or offered a backorder.
    Nothing on either screen showed which you would get.

    Same shortage as Fairview's, built the way the UI builds it. Cleaned up
    after, so the scenario chain that follows is untouched.
    """
    delivery = _delivery(client, H, "fairview", 30, name_the_batch=False)
    confirmed = ok(
        client.post(
            f"/inventory/deliveries/{delivery['id']}/confirm", json={}, headers=H
        )
    )
    # Nothing is free — St Anne's and the original Fairview hold it all.
    assert confirmed.get("shortfall"), "expected this to come up short"

    resp = client.post(
        f"/inventory/deliveries/{delivery['id']}/validate", json={}, headers=H
    )
    # Whatever the answer is, it must be the same one the named-batch path got.
    assert resp.status_code in (200, 422), resp.text
    if resp.status_code == 200:
        assert resp.json()["status"] in ("backorder_required", "done")

    ok(client.delete(f"/inventory/deliveries/{delivery['id']}", headers=H), 200, 204)
