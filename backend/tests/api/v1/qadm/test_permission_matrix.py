"""Phase 7 hardening: a permission-matrix regression suite targeting the
exact bug class the legacy module's abandoned ``security copy.xml`` and
commented-out transition guards represent — a permission that is declared
(and granted to a role) but never actually enforced anywhere, so holding or
lacking it changes nothing.

This caught a real instance during Phase 7: ``capa_action_update`` was
granted to the standalone "CAPA Action Owner" role, but
``services/capa.py::update_capa_action`` only ever checked ``capa_manage``
or raw row ownership — the verb itself was never consulted, so *any* qadm
user who happened to be a CAPA action's ``owner_id`` could update it, with
no CAPA-specific permission at all. Fixed in the same phase (see
``services/capa.py::update_capa_action``); ``test_capa.py::
test_owning_a_capa_action_is_not_enough_without_the_verb`` is the
behavioral regression test for that specific fix. This file is the
*structural* counterpart: it scans the actual source so a future verb
added to ``permissions.py`` without being wired to an enforcement point
fails CI immediately, rather than waiting to be noticed the way
``capa_action_update`` was.
"""

from __future__ import annotations

import inspect
import re

from api.v1.qadm import controllers as qadm_controllers
from api.v1.qadm import dependencies as qadm_dependencies
from api.v1.qadm.domain import state_machine as qadm_state_machine
from api.v1.qadm.permissions import APP_PERMISSIONS
from api.v1.qadm.services import capa as capa_service
from api.v1.qadm.services import document_format as document_format_service

from .conftest import auth_only

#: Verbs intentionally granted on the base ladder but with no endpoint to
#: enforce them against yet (no PATCH/DELETE on /audits exists at all) —
#: listed here, not silently excluded, so this stays a deliberate decision
#: instead of a gap nobody chose. Remove an entry the moment its endpoint
#: ships; a verb sitting in both this list and the real enforcement set
#: would be a bug in the opposite direction (the exception never resolving).
KNOWN_UNENFORCED_VERBS = {
    "delete_audit",  # no DELETE /audits/{id} endpoint exists yet
    "archive",  # no archive/admin endpoint exists yet
}


def _all_declared_verbs() -> set[str]:
    verbs: set[str] = set()
    for group_verbs in APP_PERMISSIONS["qadm"].values():
        verbs.update(group_verbs)
    return verbs


def _verbs_wired_to_a_route() -> set[str]:
    """Every verb whose ``require_qadm_*`` guard is actually attached to a
    route in controllers.py — a guard merely *defined* in dependencies.py
    but never passed to a ``Depends(...)`` anywhere would not count, which
    is the point: an unused guard protects nothing."""
    guard_to_verb: dict[str, str] = {}
    for name, value in vars(qadm_dependencies).items():
        if not name.startswith("require_qadm_") or not callable(value):
            continue
        closure_verbs = _guard_verbs(value)
        if closure_verbs:
            guard_to_verb[name] = closure_verbs

    controllers_src = inspect.getsource(qadm_controllers)
    wired: set[str] = set()
    for guard_name, verbs in guard_to_verb.items():
        if re.search(rf"Depends\({guard_name}\)", controllers_src):
            wired.update(verbs)
    return wired


def _guard_verbs(guard) -> set[str]:
    """``_guard("a", "b")`` closes over its verb args — recover them from
    the compiled closure the same way ``dependencies.py``'s own tests would,
    without needing a parallel hand-maintained verb table that could drift
    from the real one."""
    # `_guard` returns `require_permission(APP_NAME, list(verbs))`, a closure
    # over `access_rights`. Walk the FastAPI dependency wrapper to find it.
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


#: Every entity's "build one transition tuple" helper — each wraps its
#: `*Transition(*args, **kwargs)` dataclass constructor, verb always the
#: third positional arg (after source, target) or a `required_permission=`
#: keyword. Parsed via `ast`, not regex-over-formatting, specifically so
#: this check survives a future `ruff format` reflowing single- vs.
#: multi-line calls — a verb string's presence should never depend on which
#: line it happens to sit on.
_TRANSITION_HELPER_NAMES = {"_at", "_ft", "_rpt", "_ftt", "_ct", "_dt"}


def _verbs_used_as_required_permission() -> set[str]:
    """Every verb named in a ``required_permission`` transition field,
    across every entity's transition table — found by parsing the module's
    AST rather than scanning text, so it's independent of formatting."""
    import ast

    tree = ast.parse(inspect.getsource(qadm_state_machine))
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
    """Verbs consulted directly in service-layer Python (row-scoping like
    CapaAction's, or set-membership gates like Document Format Action's) —
    these never appear in the state machine or as a route dependency at
    all, so they need their own scan."""
    verbs: set[str] = set()
    for module in (capa_service, document_format_service):
        src = inspect.getsource(module)
        verbs.update(re.findall(r'"([a-z_]+)"\s+(?:not )?in held_permissions', src))
        for group in re.findall(r"frozenset\(\s*\{([^}]+)\}\s*\)", src):
            verbs.update(re.findall(r'"([a-z_]+)"', group))
    return verbs


def test_every_declared_verb_is_enforced_somewhere():
    """The structural check: no verb in ``APP_PERMISSIONS['qadm']`` is
    decorative. Everything not explicitly documented in
    ``KNOWN_UNENFORCED_VERBS`` (because its endpoint doesn't exist yet) must
    show up as a route-level guard, a transition precondition, or an
    explicit service-layer check."""
    declared = _all_declared_verbs()
    enforced = (
        _verbs_wired_to_a_route()
        | _verbs_used_as_required_permission()
        | _verbs_checked_explicitly_in_services()
    )

    unenforced = declared - enforced - KNOWN_UNENFORCED_VERBS
    assert not unenforced, (
        f"verb(s) {sorted(unenforced)} are declared in APP_PERMISSIONS but never "
        "enforced by any guard, transition precondition, or service-layer check — "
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


# ── Dynamic sweep: a user holding zero qadm groups gets 403 everywhere ─────


def test_a_user_with_no_qadm_group_is_refused_every_creation_route(
    client, db, seeded_config
):
    """The cheapest, highest-signal dynamic check: spin up a user who holds
    no qadm group at all (not even the weakest base-ladder role) and prove
    every route-level-guarded creation endpoint actually refuses them — this
    is precisely the failure mode of the legacy's commented-out guards: an
    endpoint that exists but silently lets an unauthorized caller through."""
    import uuid

    from api.v1.users.models import User
    from core.security import generate_otp

    email = f"qadm_noperm_{uuid.uuid4().hex[:8]}@test.com"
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

    creation_attempts = [
        ("/qadm/audits", {"audit_type": "protocol"}),
        (
            "/qadm/capas",
            {"source_type": "management_review", "problem_description": "x"},
        ),
        ("/qadm/deviations", {"record_type": "deviation", "description": "x"}),
        ("/qadm/document-format-types", {"name": "x", "standard_time_frame_days": 1}),
        ("/qadm/document-formats", {"format_type_id": str(uuid.uuid4())}),
    ]
    for path, payload in creation_attempts:
        resp = client.post(path, headers=auth_only(headers), json=payload)
        assert resp.status_code == 403, (
            f"POST {path} should refuse a user with no qadm group at all, "
            f"got {resp.status_code}: {resp.text}"
        )
