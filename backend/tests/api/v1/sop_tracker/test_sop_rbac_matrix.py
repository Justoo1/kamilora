"""The SOP permission matrix, checked against every route.

Three jobs:

1. **The ladder never inverts.** Document User gained `create`/`update`/`submit`
   in the collapse, which is exactly what made the old Document Manager tier
   (read/create/update) *weaker than the base role* and sent it to the bin. A
   future edit that reintroduces that shape fails here.
2. **Nothing is ungated.** The route list is read off the live app rather than
   hand-written, so an endpoint added later without a permission dependency
   fails this file instead of shipping open.
3. **Add-ons stay add-ons.** Document Admin must carry `configure` and
   `manage_readings` itself, so an SOP administrator sees the Configuration
   menu and reading groups without anyone remembering to grant the add-on
   groups too. That was the original bug.

    | verb              | User | Admin | Archivist | Rdr Int | Rdr Ext | RdgAdm | CfgAdm |
    |-------------------|------|-------|-----------|---------|---------|--------|--------|
    | read              |  ✓   |   ✓   |     ✓     |         |         |        |        |
    | create/update     |  ✓   |   ✓   |           |         |         |        |        |
    | submit            |  ✓   |   ✓   |           |    ✓    |         |        |        |
    | archive           |      |   ✓   |     ✓     |         |         |        |        |
    | delete            |      |   ✓   |           |         |         |        |        |
    | configure         |      |   ✓   |           |         |         |        |   ✓    |
    | manage_readings   |      |   ✓   |           |         |         |   ✓    |        |
    | read_internal_only|      |       |           |    ✓    |         |        |        |
    | read_external     |      |       |           |         |    ✓    |        |        |

`approve` (SOP Approver) and `review` (SOP Reviewer) are add-ons of their own,
not columns in the base ladder above — see test_add_ons_are_usable_on_their_own.
`review` only does anything where FEATURE_SOP_REVIEWER is on for the region;
see api/v1/sop_tracker/services/versions.py::review_version.
"""

import pytest

from api.v1.sop_tracker.dependencies import require_sop_read_report_access
from api.v1.sop_tracker.permissions import APP_PERMISSIONS

GROUPS = APP_PERMISSIONS["sop_tracker"]

KNOWN_PERMISSIONS = {
    "approve",
    "review",
    "read",
    "create",
    "update",
    "delete",
    "archive",
    "submit",
    "configure",
    "manage_readings",
    "manage_index_snapshots",
    "read_external",
    "read_internal_only",
}

BASE_LADDER = {
    "Document User",
    "Document Admin",
    "Document Archivist",
    "Document Reader Internal",
    "Document Reader External",
}
ADD_ONS = {
    "Reading Admin",
    "SOP Configuration Admin",
    "SOP Approver",
    "SOP Reviewer",
}

# The add-ons whose whole point is unlocking a MENU an SOP administrator should
# already see. `SOP Approver` is not one of them: see
# test_document_admin_does_not_inherit_approval below.
MENU_ADD_ONS = {"Reading Admin", "SOP Configuration Admin"}


# ── The declared matrix ───────────────────────────────────────────────────────


def test_single_app_no_sub_app_split():
    """The four sub-apps produced cross-app 403s for things one role obviously
    should do. One app is what lets verbs union across a caller's groups."""
    assert list(APP_PERMISSIONS.keys()) == ["sop_tracker"]


def test_groups_are_the_five_base_tiers_plus_the_add_ons():
    assert set(GROUPS) == BASE_LADDER | ADD_ONS


def test_only_known_permissions_are_granted():
    for group, perms in GROUPS.items():
        unknown = set(perms) - KNOWN_PERMISSIONS
        assert not unknown, f"{group} grants unrecognised permission(s): {unknown}"


def test_document_user_can_run_the_everyday_job():
    """Read the corpus, create documents and revisions, edit them, submit for
    approval. The point of the collapse: no add-on needed for any of it."""
    user = set(GROUPS["Document User"])
    assert {"read", "create", "update", "submit"} <= user


def test_document_user_cannot_delete_or_administer():
    user = set(GROUPS["Document User"])
    for forbidden in ("delete", "archive", "configure", "manage_readings"):
        assert forbidden not in user, f"Document User must not hold {forbidden}"


def test_admin_is_a_strict_superset_of_the_base_user():
    """No tier may be able to do something the tier above it cannot — the
    inversion that retired Document Manager."""
    user = set(GROUPS["Document User"])
    admin = set(GROUPS["Document Admin"])
    assert user < admin, f"{user} ⊄ {admin}"


def test_admin_holds_every_menu_add_on_right_directly():
    """An SOP administrator must see the Configuration menu and reading groups
    without also being granted the add-on groups."""
    admin = set(GROUPS["Document Admin"])
    for group in MENU_ADD_ONS:
        assert set(GROUPS[group]) <= admin, (
            f"Document Admin is missing rights held by the {group} add-on"
        )


def test_document_admin_does_not_inherit_approval():
    """Segregation of duties: configuring the SOP corpus is not the same job as
    signing off changes to it. Approval stays with the document owner and the
    named SOP Approver. Reverse this deliberately if the business wants it."""
    assert "approve" not in set(GROUPS["Document Admin"])


def test_document_admin_does_not_inherit_review():
    """Same segregation of duties as approval: reviewing a change is not the
    same job as administering the corpus. Stays with the named SOP Reviewer
    add-on (and, unlike approval, is not owner-based — see
    services/versions.py::review_version)."""
    assert "review" not in set(GROUPS["Document Admin"])


def test_add_ons_are_usable_on_their_own():
    """An add-on carries what its duty actually needs, and nothing more.

    Reading Admin needs `read`: a reading group is a set of DOCUMENTS, and the
    picker on that screen reads /documents/, which returns nothing without it —
    the holder could open the screen and attach nothing. Configuration touches
    no documents, so it stays duty-only.
    """
    assert set(GROUPS["Reading Admin"]) == {"read", "manage_readings"}
    assert set(GROUPS["SOP Configuration Admin"]) == {"configure"}
    assert set(GROUPS["SOP Approver"]) == {"read", "approve"}
    assert set(GROUPS["SOP Reviewer"]) == {"read", "review"}


def test_add_ons_never_carry_write_or_destructive_rights():
    """An add-on grants one duty. It must not smuggle in authoring or deletion —
    that is what the base ladder is for."""
    for group in ADD_ONS:
        perms = set(GROUPS[group])
        for forbidden in ("create", "update", "delete", "archive", "submit"):
            assert forbidden not in perms, f"{group} must not grant {forbidden}"


def test_archivist_can_retire_but_not_destroy():
    archivist = set(GROUPS["Document Archivist"])
    assert archivist == {"read", "archive"}
    assert "delete" not in archivist


@pytest.mark.parametrize(
    "group,rights",
    [
        ("Document Reader Internal", {"read_internal_only", "submit"}),
        ("Document Reader External", {"read_external"}),
    ],
)
def test_scoped_readers_never_hold_broad_read(group, rights):
    """`read` is what makes a caller a broad reader in the row rule. Handing it
    to a scoped reader would silently give them the whole corpus.

    The internal reader does hold `submit`, so they can propose a revision to
    an SOP they can see — row-scoped on creation and owner-scoped thereafter,
    and emphatically not `read`. The external reader holds nothing but their
    scoped read: read-only (2026-11-24).
    """
    perms = set(GROUPS[group])
    assert perms == rights
    assert "read" not in perms


# ── Nothing is ungated ────────────────────────────────────────────────────────


# Access rules that are deliberately not an SOP group check.
#   require_sop_read_report_access — the "SOPs Read" PDF on the Employees
#     kanban card follows the card's rule (staff linked to an employee record,
#     or an External User), so it must work with no SOP group at all.
CUSTOM_GUARDS = {require_sop_read_report_access}


def _sop_routes(app):
    """Every /sop_tracker route: (method, path, guarded, required verbs).

    `guarded` and `required` are different questions. Endpoints the service
    itself row-scopes — document reads, version reads, a caller's own readings —
    are guarded by `require_sop_any`, which demands membership but names no
    verb, so `required` is legitimately empty there.

    A route may instead take one of `CUSTOM_GUARDS` — a named access rule that
    is not an SOP group check. Each is listed here on purpose, so a new one is a
    reviewed decision rather than a route that quietly ships open.
    """
    found = []
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/sop_tracker"):
            continue
        methods = {
            m
            for m in (getattr(route, "methods", None) or set())
            if m not in ("HEAD", "OPTIONS")
        }
        if not methods:
            continue

        guarded = False
        required: set[str] = set()
        stack = list(getattr(route.dependant, "dependencies", []))
        while stack:
            dep = stack.pop()
            call = getattr(dep, "call", None)
            if call in CUSTOM_GUARDS:
                guarded = True
            if getattr(call, "__name__", "") == "check_permission":
                guarded = True
                for cell in getattr(call, "__closure__", None) or ():
                    value = cell.cell_contents
                    if isinstance(value, list):
                        required.update(value)
            stack.extend(getattr(dep, "dependencies", []))

        for method in sorted(methods):
            found.append((method, path, guarded, required))
    return found


@pytest.fixture(scope="module")
def sop_routes(app):
    routes = _sop_routes(app)
    assert routes, "no /sop_tracker routes found — the audit would pass vacuously"
    return routes


def test_every_sop_route_declares_a_permission(sop_routes):
    """An endpoint with no permission dependency is open to any logged-in user
    of any tenant's choosing. Catch it here, not in production."""
    ungated = [
        f"{method} {path}" for method, path, guarded, _ in sop_routes if not guarded
    ]
    assert not ungated, "ungated SOP endpoints:\n  " + "\n  ".join(ungated)


def test_read_only_verbs_never_demand_write_rights(sop_routes):
    """A GET that quietly required `update` would lock users out of screens
    they're supposed to see."""
    allowed = {"read", "configure", "manage_readings"}
    offenders = [
        f"{method} {path} requires {sorted(required)}"
        for method, path, _guarded, required in sop_routes
        if method == "GET" and required - allowed
    ]
    assert not offenders, "GETs demanding write rights:\n  " + "\n  ".join(offenders)


def test_deleting_a_document_requires_the_delete_verb(sop_routes):
    """Archiving is the Archivist's path and takes `archive`; destroying the
    record is admin-only. Only Document Admin holds `delete`."""
    matches = [
        required
        for method, path, _guarded, required in sop_routes
        if method == "DELETE" and path == "/sop_tracker/documents/{document_id}"
    ]
    assert matches, "DELETE /documents/{document_id} not found"
    assert matches[0] == {"delete"}


def test_configuration_routes_all_demand_configure(sop_routes):
    """Document types and word exceptions are one surface behind one verb, so
    granting an SOP admin no longer means remembering a second group."""
    offenders = [
        f"{method} {path} requires {sorted(required)}"
        for method, path, _guarded, required in sop_routes
        if (
            path.startswith("/sop_tracker/document_types")
            or path.startswith("/sop_tracker/word_exceptions")
        )
        and method != "GET"
        and required != {"configure"}
    ]
    assert not offenders, "misgated configuration routes:\n  " + "\n  ".join(offenders)


def test_reading_group_routes_all_demand_manage_readings(sop_routes):
    offenders = [
        f"{method} {path} requires {sorted(required)}"
        for method, path, _guarded, required in sop_routes
        if path.startswith("/sop_tracker/reading_groups")
        and required != {"manage_readings"}
    ]
    assert not offenders, "misgated reading-group routes:\n  " + "\n  ".join(offenders)
