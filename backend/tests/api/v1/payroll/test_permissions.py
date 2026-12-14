"""Who may do what in Payroll (app ``hr_payroll``).

Payroll User: read. Payroll Manager: + create, update, compute. Payroll
Admin: + delete, configure, post, pay, reopen. Nobody else sees anything.
"""

from api.v1.payroll.permissions import APP_PERMISSIONS
from tests.api.v1.payroll.conftest import (
    P,
    new_profile,
    new_run,
    profile_body,
    run_action,
    setup_accounts,
)


def _verbs(group):
    return set(APP_PERMISSIONS["hr_payroll"][group])


def test_group_names_and_verbs():
    assert _verbs("Payroll User") == {"read"}
    assert _verbs("Payroll Manager") == {"read", "create", "update", "compute"}
    assert _verbs("Payroll Admin") == {
        "read",
        "create",
        "update",
        "compute",
        "delete",
        "configure",
        "post",
        "pay",
        "reopen",
    }


def test_outsider_sees_nothing(client, outsider):
    h = outsider["headers"]
    for path in ("/settings", "/runs", "/profiles", "/tax-bands", "/options"):
        assert client.get(f"{P}{path}", headers=h).status_code == 403, path


def test_user_reads_only(client, pay_admin, pay_user, employee):
    admin = pay_admin["headers"]
    p = new_profile(client, admin, employee().id)
    run = new_run(client, admin)
    h = pay_user["headers"]
    assert client.get(f"{P}/runs/{run['id']}", headers=h).status_code == 200
    assert client.get(f"{P}/profiles/{p['id']}", headers=h).status_code == 200
    assert client.get(f"{P}/settings", headers=h).status_code == 200
    assert client.post(f"{P}/runs/{run['id']}/compute", headers=h).status_code == 403
    r = client.post(f"{P}/profiles", headers=h, json=profile_body(employee().id))
    assert r.status_code == 403
    r = client.post(
        f"{P}/runs", headers=h, json={"period": "2026-03-01", "pay_date": "2026-03-27"}
    )
    assert r.status_code == 403


def test_manager_computes_but_does_not_post_configure_or_delete(
    client, pay_admin, pay_manager, employee
):
    admin = pay_admin["headers"]
    setup_accounts(client, admin)
    h = pay_manager["headers"]
    p = new_profile(client, h, employee().id)
    run = new_run(client, h)
    run = run_action(client, h, run["id"], "compute")
    assert run["post_problems"] == []

    assert client.post(f"{P}/runs/{run['id']}/post", headers=h).status_code == 403
    assert client.delete(f"{P}/runs/{run['id']}", headers=h).status_code == 403
    assert (
        client.post(
            f"{P}/runs/{run['id']}/cancel", headers=h, json={"reason": "x"}
        ).status_code
        == 403
    )
    assert client.delete(f"{P}/profiles/{p['id']}", headers=h).status_code == 403
    assert client.post(f"{P}/settings/setup-accounts", headers=h).status_code == 403
    r = client.post(
        f"{P}/tax-bands",
        headers=h,
        json={
            "name": "x",
            "effective_from": "2027-01-01",
            "bands": [{"width": None, "rate": "10"}],
        },
    )
    assert r.status_code == 403

    run_action(client, admin, run["id"], "post")
    for action, body in (
        ("mark-paid", {"paid_on": "2026-02-27", "journal_id": run["id"]}),
        ("reopen", {"reason": "x"}),
        ("email", None),
    ):
        r = client.post(f"{P}/runs/{run['id']}/{action}", headers=h, json=body)
        assert r.status_code == 403, action


def test_payroll_users_can_read_employees(client, db, pay_user):
    """Payroll opens the employee list it needs (companion group)."""
    r = client.get("/hr/employees", headers=pay_user["headers"])
    assert r.status_code == 200, r.text
