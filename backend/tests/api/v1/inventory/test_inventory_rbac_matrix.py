"""The inventory permission matrix, checked against every route (NAP-136 / S7).

Two jobs:

1. **Nothing is ungated.** The route list is read off the live app rather than
   hand-written, so an endpoint added later without a permission dependency
   fails this file instead of shipping open.
2. **Each tier gets exactly its rights.** Operators run the warehouse day to
   day; managers reshape it; only admins destroy.

    | action                          | User | Manager | Admin |
    |---------------------------------|------|---------|-------|
    | read anything                   |  ✓   |    ✓    |   ✓   |
    | receive / ship / adjust / move  |  ✓   |    ✓    |   ✓   |
    | edit locations & settings       |      |    ✓    |   ✓   |
    | delete                          |      |         |   ✓   |

Odoo's Stock groups map straight on: Stock User → Inventory User, Stock
Manager → Inventory Manager, Stock Administrator → Inventory Admin.
"""

import uuid

import pytest

from api.v1.inventory.dependencies import (
    require_inventory_configure,
    require_inventory_create,
    require_inventory_delete,
    require_inventory_read,
    require_inventory_update,
)
from api.v1.inventory.permissions import APP_PERMISSIONS
from tests.api.v1.inventory.conftest import with_counterparty

# Every permission the module actually uses, so a typo'd new one is visible.
KNOWN_PERMISSIONS = {"read", "create", "update", "delete", "configure"}


# ── The declared matrix ───────────────────────────────────────────────────────


def test_single_app_no_sub_app_split():
    """Products merged its sub-apps to kill cross-app 403s; inventory was built
    that way from the start and must stay that way."""
    assert list(APP_PERMISSIONS.keys()) == ["inventory"]


def test_tiers_are_exactly_the_three_odoo_stock_groups():
    """Three operator tiers, plus one read-only Viewer that is not a tier:
    it exists for other modules' companion grants (Purchase and Supply
    Ordering read stock and transfers — see COMPANION_GROUPS there) and
    nobody works in it. A fourth tier someone operates from would be the
    thing this test refuses."""
    assert set(APP_PERMISSIONS["inventory"]) == {
        "Inventory Admin",
        "Inventory Manager",
        "Inventory User",
        "Inventory Viewer",
    }
    assert APP_PERMISSIONS["inventory"]["Inventory Viewer"] == ["read"]


def test_permissions_are_strictly_nested():
    """Each tier is a superset of the one below — no tier can do something the
    tier above it cannot."""
    tiers = APP_PERMISSIONS["inventory"]
    user = set(tiers["Inventory User"])
    manager = set(tiers["Inventory Manager"])
    admin = set(tiers["Inventory Admin"])

    assert user < manager < admin, f"{user} ⊄ {manager} ⊄ {admin}"


def test_only_known_permissions_are_granted():
    for tier, perms in APP_PERMISSIONS["inventory"].items():
        unknown = set(perms) - KNOWN_PERMISSIONS
        assert not unknown, f"{tier} grants unrecognised permission(s): {unknown}"


def test_destructive_and_config_rights_sit_above_the_operator_tier():
    """The whole point of three tiers: an operator moves stock but cannot
    reshape or destroy the warehouse."""
    user = set(APP_PERMISSIONS["inventory"]["Inventory User"])
    manager = set(APP_PERMISSIONS["inventory"]["Inventory Manager"])

    assert "delete" not in user
    assert "configure" not in user
    assert "delete" not in manager, "delete is admin-only"
    assert "configure" in manager


def test_operators_can_run_the_warehouse():
    user = set(APP_PERMISSIONS["inventory"]["Inventory User"])
    assert {"read", "create", "update"} <= user


# ── Nothing is ungated ────────────────────────────────────────────────────────


def _inventory_routes(app):
    """Every /inventory route, with the permissions its dependencies require."""
    found = []
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/inventory"):
            continue
        methods = {
            m
            for m in (getattr(route, "methods", None) or set())
            if m not in ("HEAD", "OPTIONS")
        }
        if not methods:
            continue

        required: set[str] = set()
        stack = list(getattr(route.dependant, "dependencies", []))
        while stack:
            dep = stack.pop()
            call = getattr(dep, "call", None)
            if getattr(call, "__name__", "") == "check_permission":
                for cell in getattr(call, "__closure__", None) or ():
                    value = cell.cell_contents
                    if isinstance(value, list):
                        required.update(value)
            stack.extend(getattr(dep, "dependencies", []))

        for method in sorted(methods):
            found.append((method, path, required))
    return found


@pytest.fixture(scope="module")
def inventory_routes(app):
    routes = _inventory_routes(app)
    assert routes, "no /inventory routes found — the audit would pass vacuously"
    return routes


def test_every_inventory_route_declares_a_permission(inventory_routes):
    """An endpoint with no permission dependency is open to any logged-in user
    of any tenant's choosing. Catch it here, not in production."""
    ungated = [
        f"{method} {path}"
        for method, path, required in inventory_routes
        if not required
    ]
    assert not ungated, "ungated inventory endpoints:\n  " + "\n  ".join(ungated)


def test_read_only_verbs_never_demand_write_rights(inventory_routes):
    """A GET that quietly required `update` would lock operators out of screens
    they're supposed to see."""
    offenders = [
        f"{method} {path} requires {sorted(required)}"
        for method, path, required in inventory_routes
        if method == "GET" and required - {"read"}
    ]
    assert not offenders, "GETs demanding write rights:\n  " + "\n  ".join(offenders)


# A POST that writes nothing, and why it is a POST at all. Named one by one
# rather than inferred, so the rule below stays deny-by-default: adding an
# endpoint here is a decision somebody has to make on purpose. Empty since the
# label-photo reader was removed.
READ_ONLY_POSTS: set[str] = set()


def test_mutating_verbs_never_settle_for_read(inventory_routes):
    """The mirror error: a write gated only on `read` is no gate at all.

    The verb is a good enough signal for this one, with a short list of
    exceptions — a lookup that has to POST because its input is a file. Those
    have to prove separately that they write nothing; being on the list is not
    the proof, it is the claim.
    """
    offenders = [
        f"{method} {path} requires {sorted(required)}"
        for method, path, required in inventory_routes
        if method in {"POST", "PATCH", "PUT", "DELETE"}
        and required == {"read"}
        and path not in READ_ONLY_POSTS
    ]
    assert not offenders, "writes gated only on read:\n  " + "\n  ".join(offenders)


def test_the_read_only_exceptions_are_all_real_routes(inventory_routes):
    """A stale name on that list would silently excuse nothing at all.

    Worse, it would sit there looking like considered policy while the endpoint
    it once described had been renamed and re-gated somewhere else.
    """
    paths = {path for _, path, _ in inventory_routes}

    assert paths >= READ_ONLY_POSTS, sorted(READ_ONLY_POSTS - paths)


def test_destroying_a_document_requires_the_delete_permission(inventory_routes):
    """Only whole-record deletes are destructive.

    The HTTP verb alone is the wrong signal here. `DELETE /receipts/{id}` throws
    away a business record and is admin-only. `DELETE /receipts/{id}/moves/{id}`
    removes a line from a *draft* the operator is still building — that's
    editing, and gating it on `delete` would leave them unable to undo a line
    they just added. So the rule is about what's destroyed, not the verb.

    "Anything after the record's own id" is what says which of the two it is.
    Counting braces stood in for that and read a part with no id of its own —
    `DELETE /receipts/{id}/origin-document`, which clears a field — as a
    whole-record delete, and would have demanded admin rights to correct an
    attachment.
    """
    offenders = []
    for method, path, required in inventory_routes:
        if method != "DELETE":
            continue
        _, _, after_id = path.partition("}")
        is_sub_resource = after_id.strip("/") != ""
        needed = "update" if is_sub_resource else "delete"
        if needed not in required:
            offenders.append(f"{method} {path} requires {sorted(required)}")
    assert not offenders, "wrongly gated DELETEs:\n  " + "\n  ".join(offenders)


def test_deleting_a_whole_transfer_is_admin_only(
    client, inventory_user_headers, inventory_manager_headers, seeded_inventory
):
    """The document-level delete, exercised rather than introspected."""
    created = client.post(
        "/inventory/receipts",
        json=with_counterparty({"moves": []}),
        headers=inventory_manager_headers,
    ).json()

    for headers in (inventory_user_headers, inventory_manager_headers):
        resp = client.delete(f"/inventory/receipts/{created['id']}", headers=headers)
        assert resp.status_code == 403, resp.text


def test_an_operator_can_tidy_their_own_draft(
    client, db, inventory_user_headers, seeded_company, seeded_inventory, uom
):
    """The flip side: removing a line you just added is ordinary editing."""
    from api.v1.products.models import (
        ProductTemplate,
        ProductTracking,
        ProductType,
        ProductVariant,
    )

    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"RBAC Product {uuid.uuid4().hex[:5]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)

    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {"moves": [{"product_id": str(variant.id), "product_uom_qty": "3"}]}
        ),
        headers=inventory_user_headers,
    ).json()
    move_id = receipt["moves"][0]["id"]

    resp = client.delete(
        f"/inventory/receipts/{receipt['id']}/moves/{move_id}",
        headers=inventory_user_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["moves"] == []


def test_location_and_settings_writes_require_configure(inventory_routes):
    """Reshaping the warehouse is above the operator tier (Odoo's read-only
    locations for Stock User)."""
    offenders = []
    for method, path, required in inventory_routes:
        if method not in {"POST", "PATCH", "PUT"}:
            continue
        if "/locations" not in path and "/settings" not in path:
            continue
        if "configure" not in required:
            offenders.append(f"{method} {path} requires {sorted(required)}")
    assert not offenders, "warehouse config not gated on configure:\n  " + "\n  ".join(
        offenders
    )


def test_every_route_uses_the_shared_dependencies():
    """All five gates resolve to the single `inventory` app — a stray app name
    would reintroduce the cross-app 403 problem."""
    for dep in (
        require_inventory_read,
        require_inventory_create,
        require_inventory_update,
        require_inventory_delete,
        require_inventory_configure,
    ):
        apps = [
            cell.cell_contents
            for cell in (dep.__closure__ or ())
            if isinstance(cell.cell_contents, str)
        ]
        assert apps == ["inventory"], f"unexpected app binding: {apps}"


# ── The matrix, exercised over HTTP ───────────────────────────────────────────


@pytest.fixture
def uom(db, seeded_company):
    from api.v1.products.models import UoM, UoMCategory

    row = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if row is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        row = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(row)
        db.commit()
    return row


@pytest.fixture
def stock_location(db, seeded_company, seeded_inventory):
    from api.v1.inventory.models import StockLocation

    return (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )


def _new_location_payload():
    return {"name": f"RBAC Bay {uuid.uuid4().hex[:6]}", "usage": "internal"}


@pytest.mark.parametrize(
    "tier,expected",
    [("inventory_user_headers", 403), ("inventory_manager_headers", 201)],
)
def test_creating_a_location_needs_configure(
    client, request, tier, expected, seeded_inventory
):
    headers = request.getfixturevalue(tier)
    resp = client.post(
        "/inventory/locations", json=_new_location_payload(), headers=headers
    )
    assert resp.status_code == expected, resp.text


@pytest.mark.parametrize(
    "tier,expected",
    [("inventory_user_headers", 403), ("inventory_manager_headers", 200)],
)
def test_changing_settings_needs_configure(
    client, request, tier, expected, seeded_inventory
):
    headers = request.getfixturevalue(tier)
    resp = client.put(
        "/inventory/settings/", json={"storage_locations": True}, headers=headers
    )
    assert resp.status_code == expected, resp.text


@pytest.mark.parametrize(
    "tier,expected",
    [
        ("inventory_user_headers", 403),
        ("inventory_manager_headers", 403),
        ("inventory_admin_headers", 204),
    ],
)
def test_deleting_a_location_is_admin_only(
    client, request, inventory_admin_headers, tier, expected, seeded_inventory
):
    created = client.post(
        "/inventory/locations",
        json=_new_location_payload(),
        headers=inventory_admin_headers,
    ).json()

    headers = request.getfixturevalue(tier)
    resp = client.delete(f"/inventory/locations/{created['id']}", headers=headers)
    assert resp.status_code == expected, resp.text


@pytest.mark.parametrize(
    "path",
    [
        "/inventory/locations",
        "/inventory/quants",
        "/inventory/moves",
        "/inventory/receipts",
        "/inventory/deliveries",
        "/inventory/warehouses",
        "/inventory/picking-types",
        "/inventory/settings/",
    ],
)
def test_every_read_screen_opens_for_the_operator_tier(
    client, inventory_user_headers, path, seeded_inventory
):
    """An Inventory User must be able to see the whole module — that's what
    makes the single-app design worth having."""
    resp = client.get(path, headers=inventory_user_headers)
    assert resp.status_code == 200, f"{path}: {resp.text}"


@pytest.mark.parametrize(
    "path",
    [
        "/inventory/locations",
        "/inventory/quants",
        "/inventory/moves",
        "/inventory/receipts",
        "/inventory/deliveries",
        "/inventory/warehouses",
        "/inventory/picking-types",
        "/inventory/settings/",
    ],
)
def test_no_read_screen_is_open_to_anonymous_callers(client, path, seeded_inventory):
    """A direct API call bypassing the UI is still rejected server-side."""
    resp = client.get(path)
    assert resp.status_code in (401, 403), f"{path} answered {resp.status_code}"


def test_a_user_with_no_inventory_group_is_refused(
    client, db, seeded_company, seeded_inventory
):
    """Holding a different module's rights grants nothing here."""
    from .conftest import _login, _make_role_user

    # Contact Admin, not Product Admin (NAP-217): products has no groups of
    # its own any more, and the point of this test needs an app that genuinely
    # has nothing to do with inventory. Products would be the wrong choice now
    # even if it still had them — `require_products_*` deliberately accepts an
    # inventory grant, so the two are no longer strangers.
    creds = _make_role_user(
        client, db, seeded_company, groups=[("partners", "Contact Admin")]
    )
    headers = _login(client, creds)

    resp = client.get("/inventory/locations", headers=headers)
    assert resp.status_code == 403, resp.text


def test_inventory_only_user_never_hits_a_cross_app_403(
    client, db, seeded_company, seeded_inventory
):
    """The single-app design in one test: someone provisioned ONLY for
    inventory can open every inventory screen without product rights."""
    from .conftest import _login, _make_role_user

    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory User")]
    )
    headers = _login(client, creds)

    for path in (
        "/inventory/locations",
        "/inventory/quants",
        "/inventory/moves",
        "/inventory/receipts",
        "/inventory/deliveries",
        "/inventory/settings/",
    ):
        resp = client.get(path, headers=headers)
        assert resp.status_code == 200, f"{path}: {resp.text}"
