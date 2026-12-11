"""Sprint 7 hardening (ERP-621): a permission-matrix regression suite for
Deviation Tracker, mirroring ``qadm/test_permission_matrix.py``'s two-part
pattern — a structural sweep proving every declared verb is enforced
*somewhere*, and a dynamic sweep proving a user holding none of this
module's groups is refused every creation/transition endpoint.
"""

from __future__ import annotations

import inspect
import re
import uuid

from api.v1.deviation_tracker import controllers as dvt_controllers
from api.v1.deviation_tracker import dependencies as dvt_dependencies
from api.v1.deviation_tracker.domain import state_machine as dvt_state_machine
from api.v1.deviation_tracker.permissions import APP_PERMISSIONS
from api.v1.deviation_tracker.services import capa as capa_service
from core.security import generate_otp

from .conftest import auth_only, user_id

#: Verbs intentionally granted on the base ladder but with no endpoint to
#: enforce them against yet — listed here, not silently excluded, so this
#: stays a deliberate decision instead of a gap nobody chose. Remove an
#: entry the moment its endpoint ships; a verb sitting in both this list
#: and the real enforcement set would be a bug in the opposite direction
#: (the exception never resolving).
KNOWN_UNENFORCED_VERBS: set[str] = set()


def _all_declared_verbs() -> set[str]:
    verbs: set[str] = set()
    for group_verbs in APP_PERMISSIONS["deviation_tracker"].values():
        verbs.update(group_verbs)
    return verbs


def _guard_verbs(guard) -> set[str]:
    """``_guard("a", "b")`` closes over its verb args — recover them from
    the compiled closure the same way ``dependencies.py``'s own tests would,
    without needing a parallel hand-maintained verb table that could drift
    from the real one."""
    func = getattr(guard, "__wrapped__", guard)
    if not hasattr(func, "__closure__") or not func.__closure__:
        return set()
    for cell in func.__closure__:
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return set(value)
    return set()


def _verbs_wired_to_a_route() -> set[str]:
    """Every verb whose ``require_dvt_*`` guard is actually attached to a
    route in controllers.py — a guard merely *defined* in dependencies.py
    but never passed to a ``Depends(...)`` anywhere would not count, which
    is the point: an unused guard protects nothing."""
    guard_to_verbs: dict[str, set[str]] = {}
    for name, value in vars(dvt_dependencies).items():
        if not name.startswith("require_dvt_") or not callable(value):
            continue
        closure_verbs = _guard_verbs(value)
        if closure_verbs:
            guard_to_verbs[name] = closure_verbs

    controllers_src = inspect.getsource(dvt_controllers)
    wired: set[str] = set()
    for guard_name, verbs in guard_to_verbs.items():
        if re.search(rf"Depends\({guard_name}\)", controllers_src):
            wired.update(verbs)
    return wired


#: Both entities' "build one transition tuple" helpers — each wraps its
#: ``*Transition(*args, **kwargs)`` dataclass constructor, verb always the
#: third positional arg (after source, target) or a ``required_permission=``
#: keyword. Parsed via ``ast``, not regex-over-formatting, specifically so
#: this check survives a future ``ruff format`` reflowing single- vs.
#: multi-line calls.
_TRANSITION_HELPER_NAMES = {"_dt", "_ct"}


def _verbs_used_as_required_permission() -> set[str]:
    """Every verb named in a ``required_permission`` transition field,
    across both the Deviation and Capa transition tables — found by parsing
    the module's AST rather than scanning text, so it's independent of
    formatting."""
    import ast

    tree = ast.parse(inspect.getsource(dvt_state_machine))
    verbs: set[str] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id not in _TRANSITION_HELPER_NAMES:
            continue
        if (
            len(node.args) >= 3
            and isinstance(node.args[2], ast.Constant)
            and isinstance(node.args[2].value, str)
        ):
            verbs.add(node.args[2].value)
        for kw in node.keywords:
            if (
                kw.arg == "required_permission"
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            ):
                verbs.add(kw.value.value)
    return verbs


def _verbs_checked_explicitly_in_services() -> set[str]:
    """Verbs consulted directly in Python rather than via a route-level
    ``Depends`` or a transition table — ``deviation_edit_severity`` (the
    severity-edit check in ``controllers.py``'s ``PATCH /deviations/{id}``)
    and ``capa_action_update``/``capa_manage`` (the CapaAction row-scoping
    check in ``services/capa.py``'s ``update_capa_action``)."""
    verbs: set[str] = set()

    controllers_src = inspect.getsource(dvt_controllers)
    verbs.update(re.findall(r'"([a-z_]+)"\s+(?:not )?in held_verbs\(', controllers_src))

    capa_src = inspect.getsource(capa_service)
    verbs.update(re.findall(r'"([a-z_]+)"\s+(?:not )?in held_permissions', capa_src))

    return verbs


def test_every_declared_verb_is_enforced_somewhere():
    """The structural check: no verb in ``APP_PERMISSIONS['deviation_tracker']``
    is decorative. Everything not explicitly documented in
    ``KNOWN_UNENFORCED_VERBS`` (because its endpoint doesn't exist yet) must
    show up as a route-level guard, a transition precondition, or an
    explicit in-code check."""
    declared = _all_declared_verbs()
    enforced = (
        _verbs_wired_to_a_route()
        | _verbs_used_as_required_permission()
        | _verbs_checked_explicitly_in_services()
    )

    unenforced = declared - enforced - KNOWN_UNENFORCED_VERBS
    assert not unenforced, (
        f"verb(s) {sorted(unenforced)} are declared in APP_PERMISSIONS but never "
        "enforced by any guard, transition precondition, or explicit check — "
        "either wire them in or add them to KNOWN_UNENFORCED_VERBS with a reason."
    )

    # The inverse check matters too: an entry sitting in KNOWN_UNENFORCED_VERBS
    # that actually *is* enforced now means the exception list just hasn't
    # been cleaned up after the real work shipped.
    stale_exceptions = KNOWN_UNENFORCED_VERBS & enforced
    assert not stale_exceptions, (
        f"verb(s) {sorted(stale_exceptions)} are listed in KNOWN_UNENFORCED_VERBS but "
        "are now actually enforced — remove them from the exception list."
    )


# ── Dynamic sweep: a user holding zero deviation_tracker groups gets 403 ───
# everywhere ─────────────────────────────────────────────────────────────


def test_a_user_with_no_dvt_group_is_refused_every_creation_route(
    client, db, seeded_config
):
    """The cheapest, highest-signal dynamic check: spin up a user who holds
    no deviation_tracker group at all (not even the weakest base-ladder
    role) and prove every route-level-guarded creation/transition endpoint
    actually refuses them."""
    from api.v1.users.models import User

    email = f"dvt_noperm_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = seeded_config.id
    db.commit()

    response = client.post(
        "/auth/token", data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    fake_id = str(uuid.uuid4())
    creation_attempts = [
        ("/deviation_tracker/categories", {"code": "X1", "name": "x"}),
        ("/deviation_tracker/glp-subsections", {"code": "X1", "name": "x"}),
        (
            "/deviation_tracker/deviations",
            {
                "record_type": "deviation",
                "description": "x",
                "date_of_occurrence": "2026-01-01",
            },
        ),
        (
            f"/deviation_tracker/deviations/{fake_id}/transition",
            {"target": "in_progress"},
        ),
        (f"/deviation_tracker/deviations/{fake_id}/convert-to-capa", None),
        (f"/deviation_tracker/capas/{fake_id}/transition", {"target": "approved"}),
        (f"/deviation_tracker/capas/{fake_id}/actions", {"description": "x"}),
    ]
    for path, payload in creation_attempts:
        resp = client.post(path, headers=auth_only(headers), json=payload)
        assert resp.status_code == 403, (
            f"POST {path} should refuse a user with no deviation_tracker group "
            f"at all, got {resp.status_code}: {resp.text}"
        )

    # PATCH endpoints guarded the same way.
    patch_attempts = [
        (f"/deviation_tracker/categories/{fake_id}", {"name": "y"}),
        (f"/deviation_tracker/glp-subsections/{fake_id}", {"name": "y"}),
        (f"/deviation_tracker/deviations/{fake_id}", {"description": "y"}),
        (f"/deviation_tracker/capas/{fake_id}/actions/{fake_id}", {"description": "y"}),
    ]
    for path, payload in patch_attempts:
        resp = client.patch(path, headers=auth_only(headers), json=payload)
        assert resp.status_code == 403, (
            f"PATCH {path} should refuse a user with no deviation_tracker group "
            f"at all, got {resp.status_code}: {resp.text}"
        )

    # Even plain reads are refused — the ladder's floor is "read".
    read_attempts = [
        "/deviation_tracker/categories",
        "/deviation_tracker/glp-subsections",
        "/deviation_tracker/deviations",
        "/deviation_tracker/capas",
        "/deviation_tracker/dashboard",
        f"/deviation_tracker/deviations/{fake_id}/responsible",
    ]
    for path in read_attempts:
        resp = client.get(path, headers=auth_only(headers))
        assert resp.status_code == 403, (
            f"GET {path} should refuse a user with no deviation_tracker group "
            f"at all, got {resp.status_code}: {resp.text}"
        )

    # PUT endpoints guarded the same way.
    resp = client.put(
        f"/deviation_tracker/deviations/{fake_id}/responsible",
        headers=auth_only(headers),
        json={"user_ids": []},
    )
    assert resp.status_code == 403, (
        f"PUT .../responsible should refuse a user with no deviation_tracker "
        f"group at all, got {resp.status_code}: {resp.text}"
    )


# ── Legacy-parity gap closures: individuals_responsible + archive ─────────


def _create_deviation(client, headers):
    resp = client.post(
        "/deviation_tracker/deviations",
        headers=auth_only(headers),
        json={
            "record_type": "deviation",
            "description": "Permission-matrix fixture deviation.",
            "date_of_occurrence": "2026-01-01",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["id"]


def test_set_and_get_responsible_users_round_trips(
    client, seeded_config, dvt_reporter_headers, dvt_investigator_headers
):
    """``individuals_responsible`` (legacy's many2many) is a full-set
    replace, gated by ``deviation_investigate`` — proves the previously
    dead ``DeviationResponsible`` table/schema is actually wired now."""
    deviation_id = _create_deviation(client, dvt_reporter_headers)
    wanted = sorted([user_id(dvt_reporter_headers), user_id(dvt_investigator_headers)])

    resp = client.put(
        f"/deviation_tracker/deviations/{deviation_id}/responsible",
        headers=auth_only(dvt_investigator_headers),
        json={"user_ids": wanted},
    )
    assert resp.status_code == 200, resp.text
    assert sorted(resp.json()) == wanted

    resp = client.get(
        f"/deviation_tracker/deviations/{deviation_id}/responsible",
        headers=auth_only(dvt_reporter_headers),
    )
    assert resp.status_code == 200, resp.text
    assert sorted(resp.json()) == wanted

    # Replacing with a smaller set actually drops the removed member.
    resp = client.put(
        f"/deviation_tracker/deviations/{deviation_id}/responsible",
        headers=auth_only(dvt_investigator_headers),
        json={"user_ids": [user_id(dvt_reporter_headers)]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == [user_id(dvt_reporter_headers)]


def test_archive_requires_the_archive_verb(
    client,
    seeded_config,
    dvt_reporter_headers,
    dvt_investigator_headers,
    dvt_admin_headers,
):
    """``is_active`` (archive/unarchive) is gated by ``archive`` — the direct
    regression test for the fix: ``archive`` used to have no endpoint at all
    (see this file's now-empty ``KNOWN_UNENFORCED_VERBS``)."""
    deviation_id = _create_deviation(client, dvt_reporter_headers)

    # Investigator holds deviation_investigate but not archive.
    resp = client.patch(
        f"/deviation_tracker/deviations/{deviation_id}",
        headers=auth_only(dvt_investigator_headers),
        json={"is_active": False},
    )
    assert resp.status_code == 403, resp.text

    # Admin holds archive.
    resp = client.patch(
        f"/deviation_tracker/deviations/{deviation_id}",
        headers=auth_only(dvt_admin_headers),
        json={"is_active": False},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_active"] is False

    # Archived rows drop out of the default list but reappear with
    # include_inactive=true.
    resp = client.get(
        "/deviation_tracker/deviations", headers=auth_only(dvt_admin_headers)
    )
    assert resp.status_code == 200, resp.text
    assert deviation_id not in {item["id"] for item in resp.json()["items"]}

    resp = client.get(
        "/deviation_tracker/deviations?include_inactive=true",
        headers=auth_only(dvt_admin_headers),
    )
    assert resp.status_code == 200, resp.text
    assert deviation_id in {item["id"] for item in resp.json()["items"]}
