"""Folders and folder access: who sees what, inheritance down the tree, and
the folder rules (unique names, no cycles, only empty folders deleted)."""

from .conftest import BASE, upload


def _tree_ids(client, user):
    response = client.get(f"{BASE}/folders/tree", headers=user["headers"])
    assert response.status_code == 200, response.text
    return {node["id"]: node["level"] for node in response.json()}


def test_only_a_document_manager_creates_a_top_level_folder(client, make_user):
    reader = make_user()
    response = client.post(
        f"{BASE}/folders", json={"name": "Not Mine"}, headers=reader["headers"]
    )
    assert response.status_code == 403


def test_no_library_role_means_no_library(client, make_user):
    outsider = make_user(role=None)
    response = client.get(f"{BASE}/folders/tree", headers=outsider["headers"])
    assert response.status_code == 403


def test_a_new_top_level_folder_is_seen_only_by_managers_until_granted(
    client, make_folder, make_user, make_team, manager
):
    team = make_team()
    member = make_user(teams=[team])
    folder = make_folder()

    assert folder["level"] == "manage"
    assert folder["inherit_access"] is False
    assert folder["id"] not in _tree_ids(client, member)
    assert (
        client.get(
            f"{BASE}/folders/{folder['id']}", headers=member["headers"]
        ).status_code
        == 404
    )


def test_access_is_inherited_down_the_tree_until_a_folder_sets_its_own(
    client, make_folder, make_user, make_team, manager
):
    auditors, leads = make_team("Auditors"), make_team("Leads")
    auditor = make_user(teams=[auditors])
    lead = make_user(teams=[leads])
    root = make_folder(grants=[(auditors, "write"), (leads, "manage")])

    child = client.post(
        f"{BASE}/folders",
        json={"parent_id": root["id"], "name": "Audits"},
        headers=lead["headers"],
    ).json()
    private = client.post(
        f"{BASE}/folders",
        json={"parent_id": root["id"], "name": "Leads only"},
        headers=lead["headers"],
    ).json()
    response = client.put(
        f"{BASE}/folders/{private['id']}/access",
        json={
            "inherit_access": False,
            "entries": [{"group_id": str(leads.id), "level": "manage"}],
        },
        headers=lead["headers"],
    )
    assert response.status_code == 200, response.text

    auditor_tree = _tree_ids(client, auditor)
    assert auditor_tree[root["id"]] == "write"
    assert auditor_tree[child["id"]] == "write"  # inherited
    assert private["id"] not in auditor_tree  # sets its own, without auditors

    access = client.get(
        f"{BASE}/folders/{child['id']}/access", headers=lead["headers"]
    ).json()
    assert access["inherit_access"] is True
    assert access["inherited_from"]["id"] == root["id"]
    assert {e["level"] for e in access["entries"]} == {"write", "manage"}

    # An auditor (write) can upload into the inherited folder, but can't
    # create a sub-folder (manage) or change access.
    assert upload(client, auditor["headers"], child["id"]).status_code == 201
    assert (
        client.post(
            f"{BASE}/folders",
            json={"parent_id": child["id"], "name": "Mine"},
            headers=auditor["headers"],
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"{BASE}/folders/{child['id']}/access", headers=auditor["headers"]
        ).status_code
        == 403
    )


def test_tree_shows_the_path_to_a_readable_folder_without_granting_it(
    client, make_folder, make_user, make_team, manager
):
    team = make_team()
    member = make_user(teams=[team])
    root = make_folder()
    child = client.post(
        f"{BASE}/folders",
        json={"parent_id": root["id"], "name": "Shared"},
        headers=manager["headers"],
    ).json()
    client.put(
        f"{BASE}/folders/{child['id']}/access",
        json={
            "inherit_access": False,
            "entries": [{"group_id": str(team.id), "level": "read"}],
        },
        headers=manager["headers"],
    )

    tree = _tree_ids(client, member)
    assert tree[child["id"]] == "read"
    assert tree[root["id"]] is None  # shown for the path only
    assert (
        client.get(
            f"{BASE}/folders/{root['id']}", headers=member["headers"]
        ).status_code
        == 404
    )


def test_access_changes_are_written_to_the_folder_history(
    client, make_folder, make_team, manager
):
    team = make_team("Reviewers")
    folder = make_folder(grants=[(team, "read")])
    client.put(
        f"{BASE}/folders/{folder['id']}/access",
        json={
            "inherit_access": False,
            "entries": [{"group_id": str(team.id), "level": "write"}],
        },
        headers=manager["headers"],
    )
    messages = client.get(
        f"/chatter/dl_folder/{folder['id']}/messages", headers=manager["headers"]
    ).json()
    bodies = [m["body"] or "" for m in messages]
    assert any(f"{team.name} (dl_test_team): — → Read" in b for b in bodies)
    assert any(f"{team.name} (dl_test_team): Read → Write" in b for b in bodies)


def test_a_top_level_folder_cannot_inherit(client, make_folder, manager):
    folder = make_folder()
    response = client.put(
        f"{BASE}/folders/{folder['id']}/access",
        json={"inherit_access": True, "entries": []},
        headers=manager["headers"],
    )
    assert response.status_code == 422
    assert "inherit_access" in response.json()["details"]["fields"]


def test_sibling_names_are_unique_ignoring_case_and_spaces(
    client, make_folder, manager
):
    root = make_folder()
    first = client.post(
        f"{BASE}/folders",
        json={"parent_id": root["id"], "name": "Final  Reports"},
        headers=manager["headers"],
    )
    assert first.status_code == 201
    assert first.json()["name"] == "Final Reports"
    clash = client.post(
        f"{BASE}/folders",
        json={"parent_id": root["id"], "name": " final reports "},
        headers=manager["headers"],
    )
    assert clash.status_code == 409
    assert "already exists" in clash.json()["details"]["fields"]["name"]


def test_a_folder_cannot_move_into_its_own_sub_folder(client, make_folder, manager):
    root = make_folder()
    child = client.post(
        f"{BASE}/folders",
        json={"parent_id": root["id"], "name": "Child"},
        headers=manager["headers"],
    ).json()
    grandchild = client.post(
        f"{BASE}/folders",
        json={"parent_id": child["id"], "name": "Grandchild"},
        headers=manager["headers"],
    ).json()
    response = client.patch(
        f"{BASE}/folders/{child['id']}",
        json={"parent_id": grandchild["id"]},
        headers=manager["headers"],
    )
    assert response.status_code == 422


def test_only_an_empty_folder_can_be_deleted(client, make_folder, manager):
    root = make_folder()
    assert upload(client, manager["headers"], root["id"]).status_code == 201
    refused = client.delete(f"{BASE}/folders/{root['id']}", headers=manager["headers"])
    assert refused.status_code == 409
    assert "1 document" in refused.json()["message"]

    empty = make_folder()
    assert (
        client.delete(
            f"{BASE}/folders/{empty['id']}", headers=manager["headers"]
        ).status_code
        == 204
    )


def test_a_system_folder_cannot_be_renamed_moved_or_deleted(
    client, db, make_folder, manager
):
    from api.v1.document_library.models import DlFolder

    folder = make_folder()
    row = db.get(DlFolder, folder["id"])
    row.is_system = True
    db.commit()

    assert (
        client.patch(
            f"{BASE}/folders/{folder['id']}",
            json={"name": "Renamed"},
            headers=manager["headers"],
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"{BASE}/folders/{folder['id']}", headers=manager["headers"]
        ).status_code
        == 409
    )
