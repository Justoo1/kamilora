"""Which role can do which job. Every fixture is a real user in a real
security group; none is an admin. The negative assertions are the point."""

from api.v1.supply_ordering.permissions import APP_PERMISSIONS

from .conftest import BASE, create_request


def test_the_roles_are_odoos_four_groups_by_name():
    """Odoo 14 listed Supply Ordering Animal Orderer, Approver, Manager and
    User. The original port drifted to Admin/Manager/Approver/Buyer/User; this keeps the
    list from drifting again."""
    assert set(APP_PERMISSIONS["supply_ordering"]) == {
        "Supply Ordering User",
        "Supply Ordering Approver",
        "Supply Ordering Manager",
        "Supply Ordering Animal Orderer",
    }


def test_user_can_raise_and_read_a_request(client, requester, gloves):
    body = create_request(client, requester["headers"], gloves)
    response = client.get(f"{BASE}/item-requests", headers=requester["headers"])
    assert response.status_code == 200, response.text
    assert body["id"] in [r["id"] for r in response.json()["items"]]


def test_user_cannot_approve_or_order(client, requester, item_request):
    for action in ("approve", "create-rfq"):
        response = client.post(
            f"{BASE}/item-requests/{item_request['id']}/{action}",
            headers=requester["headers"],
        )
        assert response.status_code == 403, f"{action}: {response.text}"


def test_approver_can_approve_reject_and_order(client, approver, requester, gloves):
    """Odoo drew Approve, Reject and "Create PO" for the Approver group."""
    first = create_request(client, requester["headers"], gloves)
    second = create_request(client, requester["headers"], gloves)
    approve = client.post(
        f"{BASE}/item-requests/{first['id']}/approve", headers=approver["headers"]
    )
    assert approve.status_code == 200, approve.text
    reject = client.post(
        f"{BASE}/item-requests/{second['id']}/reject", headers=approver["headers"]
    )
    assert reject.status_code == 200, reject.text
    order = client.post(
        f"{BASE}/item-requests/{first['id']}/create-rfq", headers=approver["headers"]
    )
    assert order.status_code == 200, order.text
    assert order.json()["orders"], order.text


def test_manager_cannot_approve_or_order(client, manager, item_request):
    """A Manager in Odoo saw the auto-PO switch, not Approve or Create PO."""
    for action in ("approve", "reject", "create-rfq"):
        response = client.post(
            f"{BASE}/item-requests/{item_request['id']}/{action}",
            headers=manager["headers"],
        )
        assert response.status_code == 403, f"{action}: {response.text}"


def test_user_cannot_archive(client, requester, item_request):
    response = client.post(
        f"{BASE}/item-requests/{item_request['id']}/archive",
        headers=requester["headers"],
    )
    assert response.status_code == 403, response.text


def test_approver_cannot_archive_but_manager_can(
    client, approver, manager, item_request
):
    url = f"{BASE}/item-requests/{item_request['id']}/archive"
    assert client.post(url, headers=approver["headers"]).status_code == 403
    assert client.post(url, headers=manager["headers"]).status_code == 200


def test_only_a_manager_deletes(client, requester, approver, manager, item_request):
    """A request is part of the purchasing record: of the four groups only the
    Manager deletes, and only before it reaches an order."""
    url = f"{BASE}/item-requests/{item_request['id']}"
    assert client.delete(url, headers=requester["headers"]).status_code == 403
    assert client.delete(url, headers=approver["headers"]).status_code == 403
    assert client.delete(url, headers=manager["headers"]).status_code == 204


def test_animal_orderer_holds_the_managers_rights(
    client, animal_orderer, gloves, item_request
):
    """Odoo's Animal Orderer implied Manager; its own extra, raising an
    animal order's item request, is tested in test_animal_orders.py."""
    raised = create_request(
        client, animal_orderer["headers"], gloves, auto_create_po=True
    )
    assert raised["auto_create_po"] is True
    url = f"{BASE}/item-requests/{item_request['id']}"
    approve = client.post(f"{url}/approve", headers=animal_orderer["headers"])
    assert approve.status_code == 403, approve.text
    archive = client.post(f"{url}/archive", headers=animal_orderer["headers"])
    assert archive.status_code == 200, archive.text
    history = client.get(f"{BASE}/animal-orders", headers=animal_orderer["headers"])
    assert history.status_code == 200, history.text


def test_bulk_actions_carry_the_same_verbs(
    client, requester, approver, manager, item_request
):
    ids = {"ids": [item_request["id"]]}
    bulk = f"{BASE}/item-requests/bulk"
    assert (
        client.post(f"{bulk}/approve", headers=requester["headers"], json=ids)
    ).status_code == 403
    assert (
        client.post(f"{bulk}/approve", headers=manager["headers"], json=ids)
    ).status_code == 403
    assert (
        client.post(f"{bulk}/archive", headers=approver["headers"], json=ids)
    ).status_code == 403
    assert (
        client.post(f"{bulk}/delete", headers=approver["headers"], json=ids)
    ).status_code == 403
