"""Scenario 4 — Short-dated stock, executed.

This is the v1.0 complaint run for real, in the reporter's words:

    "We will order a supply in… The problem comes when our supply gets low and
    I need to order more. They will 95% of the time come with a different
    expiration date. Currently, only way to get around this is to create
    another product of the exact same thing."

So the scenario is not "does expiry work". It is: **order more of a product you
already stock, with a different date, and end up with one product.** Every
assertion below is either that, or one of the things that only holds because of
it.

Runs on its own tenant rather than chaining onto `test_runbook_e2e`. That file's
Scenario 3 leaves a deliberately messy shelf — a count write-off, an open
backorder, a released delivery — and every figure here is a count of batches and
a count of emails. Sharing would mean asserting around somebody else's mess,
which is how a runbook test starts agreeing with whatever the code does.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core.security import generate_otp
from tests.api.v1.inventory.conftest import with_counterparty

pytestmark = pytest.mark.xdist_group("inventory_runbook_s4")

STATE: dict = {}
D = Decimal


def _days(n: int) -> str:
    return (date.today() + timedelta(days=n)).isoformat()


# ── The tenant ────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def tenant(db):
    from api.v1.accounting.seed import seed_accounting_defaults
    from api.v1.company.models import Company
    from api.v1.inventory.seed import seed_inventory_defaults
    from api.v1.products.seed import seed_products_defaults

    company = Company(id=uuid.uuid4(), company_name=f"S4 {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    seed_accounting_defaults(db)
    seed_products_defaults(db)
    seed_inventory_defaults(db)
    db.commit()
    return company


@pytest.fixture(scope="module")
def H(client, db, tenant):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"s4_{uuid.uuid4().hex[:8]}@test.com"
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


def ok(resp, *allowed):
    assert resp.status_code in (allowed or (200, 201)), (
        f"{resp.request.method} {resp.request.url} → {resp.status_code}\n{resp.text}"
    )
    return resp.json() if resp.content else None


def variant_of(client, H, template_id):
    rows = ok(client.get(f"/products/{template_id}/variants", headers=H))
    items = rows["items"] if isinstance(rows, dict) else rows
    assert len(items) == 1
    return items[0]["id"]


def _receive(client, H, variant, qty, batch, expires=None, cost="25.00"):
    """One receipt, validated, with the batch and its date typed on the line.

    This helper *is* the claim. If the date needed a second request to a second
    endpoint, it would have to appear here, and it does not.
    """
    line = {"product_id": variant, "product_uom_qty": str(qty), "lot_name": batch}
    if expires is not None:
        line["lot_expiration_date"] = expires
    receipt = ok(
        client.post(
            "/inventory/receipts",
            json=with_counterparty(
                {"partner_id": STATE["vendor"]["id"], "moves": [line]}
            ),
            headers=H,
        )
    )
    line_id = receipt["moves"][0]["move_lines"][0]["id"]
    ok(
        client.patch(
            f"/inventory/receipts/{receipt['id']}/lines/{line_id}",
            json={"qty_done": str(qty), "unit_cost": cost},
            headers=H,
        )
    )
    return ok(
        client.post(f"/inventory/receipts/{receipt['id']}/validate", json={}, headers=H)
    )


def _batches(client, H, variant):
    rows = ok(client.get(f"/inventory/lots?product_id={variant}&size=100", headers=H))
    return {r["name"]: r for r in rows["items"]}


def stock_location(client, H, complete_name="WH/Stock"):
    """The tenant's own shelf, by path.

    Not `locations[0]`: the list also carries the company-shared virtual
    locations (Vendors, Customers, In transit), and the first row is whichever
    of those sorted first — which is how this asked for a reorder rule on a
    location the tenant does not own.
    """
    rows = ok(client.get("/inventory/locations?size=100", headers=H))["items"]
    for row in rows:
        if row.get("complete_name") == complete_name:
            return row
    raise AssertionError(
        f"{complete_name} not in {[r.get('complete_name') for r in rows]}"
    )


def _expiring(client, H, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return ok(client.get(f"/inventory/lots/expiring?{query}", headers=H))


# ── 4.0 — The product, made once ─────────────────────────────────────────────


def test_s4_a_product_is_created_once(client, H):
    """Pipette Tips, tracked by batch. Note what is *not* on this payload:
    no expiration date. That is the whole change from v1.0 — the product says
    what the thing is, and says nothing about when any particular delivery of
    it goes off."""
    category = ok(
        client.post(
            "/products/categories",
            json={"name": f"Lab Consumables {uuid.uuid4().hex[:5]}"},
            headers=H,
        )
    )
    STATE["category"] = category

    product = ok(
        client.post(
            "/products",
            json={
                "name": "Pipette Tips 200uL",
                "default_code": f"PT-{uuid.uuid4().hex[:5]}",
                "type": "consu",
                "is_storable": True,
                "tracking": "lot",
                "categ_id": category["id"],
                "cost_method": "average",
                "standard_price": "25.00",
            },
            headers=H,
        )
    )
    STATE["product"] = product
    STATE["variant"] = variant_of(client, H, product["id"])
    STATE["vendor"] = ok(
        client.post(
            "/partners",
            json={"name": f"Kesler {uuid.uuid4().hex[:5]}", "is_vendor": True},
            headers=H,
        )
    )

    assert "expiration_date" not in product


# ── 4.1 — The first order ────────────────────────────────────────────────────


def test_s4_the_first_order_dates_its_batch_on_the_receipt_line(client, H):
    """One request. The batch did not exist a moment ago, and now it does,
    dated — without a visit to the batch register."""
    _receive(client, H, STATE["variant"], 500, "PT-2503", _days(200))

    batches = _batches(client, H, STATE["variant"])

    assert batches["PT-2503"]["expiration_date"] == _days(200)
    assert D(batches["PT-2503"]["on_hand"]) == D("500")


# ── 4.2 — The second order, six months later ─────────────────────────────────


def test_s4_the_next_delivery_is_another_batch_not_another_product(client, H):
    """The complaint, answered. Supplies are low, you order more, the carton
    has a different date on it — and you do not touch the product form."""
    templates_before = ok(client.get("/products?size=100", headers=H))["total"]

    _receive(client, H, STATE["variant"], 300, "PT-2511", _days(12))

    templates_after = ok(client.get("/products?size=100", headers=H))["total"]
    batches = _batches(client, H, STATE["variant"])

    # No second product was created to hold the second date.
    assert templates_after == templates_before
    # Two batches, two dates, one product.
    assert set(batches) == {"PT-2503", "PT-2511"}
    assert batches["PT-2511"]["expiration_date"] == _days(12)
    assert {b["product_id"] for b in batches.values()} == {STATE["variant"]}
    # And one on-hand figure across both, which is what v1.0 split in two.
    assert sum(D(b["on_hand"]) for b in batches.values()) == D("800")


def test_s4_one_reorder_rule_still_covers_the_lot(client, H):
    """The consequence that actually hurt in v1.0. Two products meant two
    reorder rules, each seeing half the stock, each ordering as if the other
    did not exist."""
    rule = ok(
        client.post(
            "/inventory/reorder-rules",
            json={
                "product_id": STATE["variant"],
                "location_id": stock_location(client, H)["id"],
                "min_qty": "100",
                "max_qty": "900",
            },
            headers=H,
        )
    )
    listed = ok(client.get("/inventory/reorder-rules?size=100", headers=H))["items"]
    mine = [r for r in listed if r["id"] == rule["id"]]

    assert len(mine) == 1
    # 800 on hand, counted across both batches rather than one of them.
    assert D(mine[0]["on_hand"]) == D("800")


# ── 4.3 — A date read off the carton later ───────────────────────────────────


def test_s4_a_date_supplied_later_still_lands(client, H):
    """Goods first, paperwork after. The batch is booked in undated at the
    loading bay; the date is typed a minute later on the same row."""
    _receive(client, H, STATE["variant"], 10, "PT-2600")
    assert _batches(client, H, STATE["variant"])["PT-2600"]["expiration_date"] is None

    _receive(client, H, STATE["variant"], 10, "PT-2600", _days(365))

    assert _batches(client, H, STATE["variant"])["PT-2600"]["expiration_date"] == _days(
        365
    )


def test_s4_one_batch_number_cannot_expire_twice(client, H):
    """A typo, or two genuinely different batches wearing one number. Either
    way it is worth stopping at the keyboard rather than finding out from a
    digest six weeks later."""
    resp = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "partner_id": STATE["vendor"]["id"],
                "moves": [
                    {
                        "product_id": STATE["variant"],
                        "product_uom_qty": "5",
                        "lot_name": "PT-2503",
                        "lot_expiration_date": _days(900),
                    }
                ],
            }
        ),
        headers=H,
    )

    assert resp.status_code == 422, resp.text
    assert "cannot also expire" in resp.json()["message"]
    # The original is untouched rather than half-written.
    assert _batches(client, H, STATE["variant"])["PT-2503"]["expiration_date"] == _days(
        200
    )


# ── 4.4 — What gets warned about, and when ───────────────────────────────────


def test_s4_only_the_short_dated_batch_is_flagged(client, H):
    """Default window, 30 days. PT-2511 is 12 days out; the others are not."""
    summary = _expiring(client, H, limit=10)
    flagged = {row["lot_name"] for row in summary["rows"]}

    assert "PT-2511" in flagged
    assert "PT-2503" not in flagged
    assert summary["total"] == 1
    assert summary["expired"] == 0
    assert summary["rows"][0]["horizon_days"] == 30


def test_s4_the_company_window_changes_what_is_reported(client, H):
    """The box on the batch register. Narrow it and the same batch stops being
    worth mentioning; widen it and a comfortable one starts."""
    ok(client.put("/inventory/settings/", json={"expiry_horizon_days": 7}, headers=H))
    assert _expiring(client, H, limit=10)["total"] == 0

    ok(client.put("/inventory/settings/", json={"expiry_horizon_days": 250}, headers=H))
    widened = {row["lot_name"] for row in _expiring(client, H, limit=10)["rows"]}
    assert {"PT-2503", "PT-2511"} <= widened

    # Back to "nobody has decided", which is the built-in 30.
    ok(
        client.put(
            "/inventory/settings/", json={"expiry_horizon_days": None}, headers=H
        )
    )
    assert _expiring(client, H, limit=10)["total"] == 1


def test_s4_a_category_can_disagree_with_the_company(client, H):
    """30 days is late for a reagent and pure noise for a box of gloves. The
    category is where that gets said."""
    ok(
        client.put(
            f"/products/categories/{STATE['category']['id']}",
            json={"expiry_horizon_days": 250},
            headers=H,
        )
    )

    rows = _expiring(client, H, limit=10)["rows"]
    by_name = {row["lot_name"]: row for row in rows}

    assert {"PT-2503", "PT-2511"} <= set(by_name)
    # And each row says which window put it there, so 200 days out does not
    # read as a bug to somebody who remembers the number being 30.
    assert by_name["PT-2503"]["horizon_days"] == 250

    ok(
        client.put(
            f"/products/categories/{STATE['category']['id']}",
            json={"expiry_horizon_days": None},
            headers=H,
        )
    )


def test_s4_an_explicit_window_overrides_everything(client, H):
    """ "Show me everything inside 400 days" has to mean that, whatever the
    categories say, or the query parameter is a lie."""
    flagged = {
        row["lot_name"]
        for row in _expiring(client, H, within_days=400, limit=10)["rows"]
    }

    assert {"PT-2503", "PT-2511", "PT-2600"} <= flagged


# ── 4.5 — The email ──────────────────────────────────────────────────────────


def test_s4_the_digest_finds_somebody_to_tell(client, H, db, monkeypatch, tenant):
    """The card only works on somebody who opens the overview. This is the half
    that goes out and finds them."""
    from api.v1.inventory.expiry import send_expiry_digest

    sent = []
    monkeypatch.setattr(
        "tasks.email.send_email_task.delay",
        lambda to, subject, body, **_kind: sent.append((to, subject, body)),
    )

    result = send_expiry_digest()

    mine = [msg for msg in sent if "PT-2511" in msg[2]]
    assert mine, "a batch is 12 days out and nobody was told"
    assert result["emails"] >= len(mine)
    # The window each row was judged against is named in the body.
    assert "warns at 30" in mine[0][2]


# ── 4.6 — Expiry flags; it never blocks ──────────────────────────────────────


def test_s4_an_expired_batch_still_ships_and_goes_first(client, H):
    """Quarantining, scrapping or shipping under concession is a decision for a
    person with the certificate of analysis in front of them — not for a date
    field. A system that refused would be overruled by somebody typing a new
    date into the batch, and then the date would be worse than useless.

    What it does instead is make the decision visible, and take the oldest
    stock first without being asked.
    """
    batch = _batches(client, H, STATE["variant"])["PT-2511"]
    ok(
        client.patch(
            f"/inventory/lots/{batch['id']}",
            json={"expiration_date": _days(-1)},
            headers=H,
        )
    )

    summary = _expiring(client, H, limit=10)
    assert summary["expired"] == 1
    assert summary["rows"][0]["lot_name"] == "PT-2511"
    assert summary["rows"][0]["expired"] is True

    customer = ok(
        client.post(
            "/partners",
            json={"name": f"Clinic {uuid.uuid4().hex[:5]}", "is_customer": True},
            headers=H,
        )
    )
    delivery = ok(
        client.post(
            "/inventory/deliveries",
            json=with_counterparty(
                {
                    "partner_id": customer["id"],
                    "moves": [{"product_id": STATE["variant"], "product_uom_qty": "5"}],
                }
            ),
            headers=H,
        )
    )
    ok(
        client.post(
            f"/inventory/deliveries/{delivery['id']}/confirm", json={}, headers=H
        )
    )
    done = ok(
        client.post(
            f"/inventory/deliveries/{delivery['id']}/validate", json={}, headers=H
        )
    )

    # It went out. Nothing refused it.
    assert done["picking"]["state"] == "done"
    # And FEFO took the expired one, not the comfortable one.
    shipped = {
        line["lot_name"]
        for move in done["picking"]["moves"]
        for line in move["move_lines"]
    }
    assert shipped == {"PT-2511"}, shipped


def test_s4_where_you_should_end_up(client, H):
    """One product. Three batches. Three dates. Nothing duplicated."""
    products = ok(client.get("/products?size=100", headers=H))["items"]
    mine = [p for p in products if p["name"] == "Pipette Tips 200uL"]
    batches = _batches(client, H, STATE["variant"])

    assert len(mine) == 1
    assert set(batches) == {"PT-2503", "PT-2511", "PT-2600"}
    assert len({b["expiration_date"] for b in batches.values()}) == 3
    assert sum(D(b["on_hand"]) for b in batches.values()) == D("815")
