"""Spec 8: deny by default, and configuration is separated from reading it.

The split that matters on these endpoints is ``read`` vs ``configure``. Every
study form consumes the reference lists, so reading them can only need ``read``;
editing them is an administrator's job. A test per role would be noise, so the
matrix below drives it.
"""

import pytest

CONFIG_LIST_PATHS = [
    "/study_radar/reference-values",
    "/study_radar/species-strains",
    "/study_radar/statuses",
    "/study_radar/activities",
    "/study_radar/milestone-templates",
]

#: (fixture name, may read, may configure)
ROLE_MATRIX = [
    ("sr_guest_headers", True, False),
    ("sr_technician_headers", True, False),
    ("sr_coordinator_headers", True, False),
    ("sr_director_headers", True, False),
    ("sr_costing_headers", True, False),
    ("sr_invoice_manager_headers", True, False),
    ("sr_qa_headers", True, False),
    ("sr_document_headers", True, False),
    ("sr_milestone_manager_headers", True, False),
    ("sr_archivist_headers", True, False),
    ("sr_schedule_reviewer_headers", True, False),
    ("sr_accounting_reviewer_headers", True, False),
    ("sr_admin_headers", True, True),
]


@pytest.mark.parametrize("path", CONFIG_LIST_PATHS)
def test_anonymous_callers_are_rejected(client, path):
    assert client.get(path).status_code in (401, 403)


@pytest.mark.parametrize("path", CONFIG_LIST_PATHS)
def test_a_user_with_no_study_radar_group_is_denied(
    client, seeded_config, sr_outsider_headers, path
):
    """Deny by default: holding no group is not the same as holding a weak one."""
    assert client.get(path, headers=sr_outsider_headers).status_code == 403


@pytest.mark.parametrize(("fixture_name", "may_read", "_c"), ROLE_MATRIX)
def test_read_access_matches_the_registry(
    client, seeded_config, request, fixture_name, may_read, _c
):
    headers = request.getfixturevalue(fixture_name)
    response = client.get("/study_radar/statuses", headers=headers)
    assert (response.status_code == 200) is may_read, response.text


@pytest.mark.parametrize(("fixture_name", "_r", "may_configure"), ROLE_MATRIX)
def test_configure_access_matches_the_registry(
    client, seeded_config, request, fixture_name, _r, may_configure
):
    headers = request.getfixturevalue(fixture_name)
    response = client.post(
        "/study_radar/reference-values",
        headers=headers,
        json={
            "domain": "nature",
            "code": f"probe_{fixture_name}",
            "label": "Permission probe",
        },
    )
    if may_configure:
        assert response.status_code == 201, response.text
    else:
        assert response.status_code == 403, response.text


def test_reading_configuration_does_not_require_configuring_it(
    client, seeded_config, sr_technician_headers
):
    """A bench technician must be able to open a study form, which reads every
    one of these lists. Gating them behind `configure` is what made the earlier
    sub-app split unusable in sop_tracker."""
    for path in CONFIG_LIST_PATHS:
        assert client.get(path, headers=sr_technician_headers).status_code == 200


def test_verbs_union_across_a_users_groups(
    client, seeded_config, sr_costing_and_milestones_headers
):
    """One app means a user in two groups holds the union of their verbs.

    Study Costing brings `view_financials`, Milestone Manager brings
    `manage_milestones`; neither brings `configure`, so the combination must
    still be refused there.
    """
    headers = sr_costing_and_milestones_headers
    assert client.get("/study_radar/statuses", headers=headers).status_code == 200
    assert (
        client.post(
            "/study_radar/reference-values",
            headers=headers,
            json={"domain": "nature", "code": "union_probe", "label": "Probe"},
        ).status_code
        == 403
    )


def test_every_seeded_role_exists_as_a_security_group(db):
    """The registry and the database agree.

    A group named in APP_PERMISSIONS but missing here would mean the startup
    sync silently skipped it, and every fixture for that role would then be
    testing an unassigned user.
    """
    from api.v1.security_groups.models import SecurityGroup
    from api.v1.study_radar.permissions import APP_PERMISSIONS

    expected = set(APP_PERMISSIONS["study_radar"])
    found = {
        name
        for (name,) in db.query(SecurityGroup.name).filter(
            SecurityGroup.app_name == "study_radar"
        )
    }
    assert expected <= found, f"not synced: {sorted(expected - found)}"


def test_every_bound_guard_uses_a_declared_verb():
    """dependencies.py refuses to bind a guard on a verb no group grants.

    Without this, a typo would 403 every caller with an error no group could
    ever satisfy — indistinguishable from a legitimately withheld permission.
    """
    from api.v1.study_radar import dependencies

    with pytest.raises(RuntimeError, match="unknown permission verb"):
        dependencies._guard("not_a_real_verb")
