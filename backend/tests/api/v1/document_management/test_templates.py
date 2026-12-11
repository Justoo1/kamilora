"""Templates: who may upload, what an upload is checked for, replace-on-upload,
download, delete, and that one tenant's templates are invisible to another."""

from .conftest import BASE, DOCX_MIME, edit, make_docx, upload

CO_LINES = ["Study {{study_number}}", "{{study_title}}", "{{unknown_thing}}"]


def test_a_manager_uploads_lists_and_replaces(client, manager, reader):
    first = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(CO_LINES),
        name="Change Order v1",
        tag_map={"unknown_thing": ""},
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["discriminator_label"] == "Change Order"
    assert body["name"] == "Change Order v1"
    assert "study_number" in body["tags"]
    assert body["unknown_tags"] == ["unknown_thing"]
    assert body["invalid_tags"] == []
    assert body["tag_map"] == {"unknown_thing": ""}
    assert body["unresolved_tags"] == []
    assert body["uploaded_by_name"] == "Mia Manager"

    listed = client.get(f"{BASE}/templates", headers=reader["headers"])
    assert listed.status_code == 200, listed.text
    assert [t["id"] for t in listed.json()["items"]] == [body["id"]]

    # Creating a second Change Order template is refused, naming the first:
    # replacing a file is an edit of the existing record, as in Odoo.
    second = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["Only {{study_number}} now"]),
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "template.kind_taken"
    assert "Change Order v1" in second.json()["message"]

    replaced = edit(
        client,
        manager["headers"],
        body["id"],
        data={"name": ""},
        file=make_docx(["Only {{study_number}} now"]),
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["id"] == body["id"]
    assert replaced.json()["sha256"] != body["sha256"]
    assert replaced.json()["unknown_tags"] == []
    # The new file has no {{unknown_thing}}: its mapping goes with the old one.
    assert replaced.json()["tag_map"] == {}
    assert replaced.json()["name"] == "Change Order"  # blank name: the kind's label
    assert (
        client.get(f"{BASE}/templates", headers=reader["headers"]).json()["total"] == 1
    )


def test_editing_renames_rebinds_and_rechecks_the_tags(client, manager):
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["{{study_number}} {{Vehicle}}"]),
        name="Mixed",
        tag_map={"Vehicle": ""},
    ).json()
    assert created["unknown_tags"] == ["Vehicle"]

    renamed = edit(client, manager["headers"], created["id"], data={"name": "Renamed"})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Renamed"
    assert renamed.json()["sha256"] == created["sha256"]  # no file sent: file kept

    # Ticking Pharmacy instead of Change Order: the same file, checked again
    # against the Formulation Sheet's keys.
    rebound = edit(
        client,
        manager["headers"],
        created["id"],
        data={"entity": "study", "discriminator": "formulation_sheet"},
    )
    assert rebound.status_code == 200, rebound.text
    assert rebound.json()["discriminator"] == "formulation_sheet"
    assert rebound.json()["unknown_tags"] == []
    assert rebound.json()["tag_map"] == {}  # Vehicle is a Formulation Sheet field

    # Moving onto a kind another template holds is refused.
    upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["{{study_number}}"]),
        name="The real CO",
    )
    clash = edit(
        client,
        manager["headers"],
        created["id"],
        data={"discriminator": "change_order"},
    )
    assert clash.status_code == 409, clash.text
    assert "The real CO" in clash.json()["message"]


def test_a_manager_edits_a_user_cannot_and_only_in_its_own_company(
    client, manager, reader, other_tenant_manager
):
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["{{study_number}}"]),
    ).json()
    assert (
        edit(client, reader["headers"], created["id"], data={"name": "x"}).status_code
        == 403
    )
    assert (
        edit(client, manager["headers"], created["id"], data={"name": "x"}).status_code
        == 200
    )
    assert (
        edit(
            client, other_tenant_manager["headers"], created["id"], data={"name": "x"}
        ).status_code
        == 404
    )


def test_only_a_manager_uploads_templates(client, manager, verifier, reader):
    """Nii, SPEC q2: "one manager" uploads the templates today. Odoo's
    Document Management menu was the Manager group's alone."""
    data = make_docx(CO_LINES)
    for other in (reader, verifier):
        refused = upload(
            client,
            other["headers"],
            entity="study",
            discriminator="change_order",
            data=data,
        )
        assert refused.status_code == 403, refused.text
    allowed = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=data,
        tag_map={"unknown_thing": ""},
    )
    assert allowed.status_code == 201, allowed.text


def test_a_file_that_is_not_a_docx_is_refused(client, manager):
    response = client.post(
        f"{BASE}/templates",
        headers=manager["headers"],
        data={"entity": "study", "discriminator": "change_order"},
        files={"file": ("co.docx", b"%PDF-1.4 not a word file", DOCX_MIME)},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "template.not_docx"


def test_unmapped_variables_are_refused_with_each_one_named(client, manager):
    """Tags docxtpl cannot fill (two from the shipped deviation templates)
    and a name the export does not know: saving waits until each is mapped
    (Nii, 2026-10-16)."""
    data = make_docx(["{{Study_Day(s)}} and {{Study_Director_(SD)}} {{mystery}}"])
    response = upload(
        client,
        manager["headers"],
        entity="deviation",
        discriminator="deviation_study_sop",
        data=data,
        tag_map={"Study_Day(s)": "Study_Days"},
    )
    assert response.status_code == 422, response.text
    detail = response.json()
    assert detail["code"] == "template.unmapped_tags"
    assert "Study_Day(s)" not in detail["message"]
    assert "Study_Director_(SD)" in detail["message"]
    assert "mystery" in detail["message"]
    assert (
        client.get(f"{BASE}/templates", headers=manager["headers"]).json()["total"] == 0
    )


def test_an_unknown_binding_is_refused(client, manager):
    data = make_docx(["x"])
    assert (
        upload(
            client,
            manager["headers"],
            entity="study",
            discriminator="invoice",
            data=data,
        ).status_code
        == 422
    )
    assert (
        upload(
            client,
            manager["headers"],
            entity="deviation",
            discriminator="change_order",
            data=data,
        ).status_code
        == 422
    )
    assert (
        upload(
            client,
            manager["headers"],
            entity="animal",
            discriminator="change_order",
            data=data,
        ).status_code
        == 422
    )


def test_check_reports_the_tags_without_saving(client, manager):
    data = make_docx(
        [
            "{{study_number}} {{date_of_msa}} {{change_order_price11}}",
            "{{change_order_line_text45}}",
            "{% for co in change_orders %}{{co.name}}{% endfor %}",
            "{{Study_Day(s)}} {{nope}}",
        ]
    )
    response = client.post(
        f"{BASE}/templates/check",
        headers=manager["headers"],
        data={"entity": "study", "discriminator": "change_order"},
        files={"file": ("co.docx", data, DOCX_MIME)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is False
    assert body["invalid"] == ["Study_Day(s)"]
    assert body["unknown"] == ["nope"]
    assert {"study_number", "date_of_msa", "change_order_price11", "co.name"} <= set(
        body["known"]
    )
    assert "change_orders" in body["tags"]
    # The field each matching variable shows, numbered ones beyond the first
    # few included; a word the list fills for each item is not a field.
    assert body["known_fields"]["change_order_line_text45"] == {
        "key": "change_order_line_text45",
        "label": "Change order 4, line 5 – description",
    }
    assert body["known_fields"]["study_number"]["label"] == "Study number"
    assert "co.name" not in body["known_fields"]
    assert (
        client.get(f"{BASE}/templates", headers=manager["headers"]).json()["total"] == 0
    )


def test_a_saved_template_carries_the_field_of_each_matching_variable(client, manager):
    # Reopened with every variable matching, the form does not read the file
    # again: the template itself says which field each variable shows, so the
    # panel counts it as it counted the upload (it said 30 of 54, 2026-10-17).
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(
            [
                "{{study_number}} {{change_order_line_text45}}",
                "{% for co in change_orders %}{{co.name}}{% endfor %}",
            ]
        ),
    )
    assert created.status_code == 201, created.text
    fetched = client.get(
        f"{BASE}/templates/{created.json()['id']}", headers=manager["headers"]
    ).json()
    assert fetched["known_fields"] == {
        "study_number": {"key": "study_number", "label": "Study number"},
        "change_order_line_text45": {
            "key": "change_order_line_text45",
            "label": "Change order 4, line 5 – description",
        },
        "change_orders": {"key": "change_orders", "label": "Change orders (list)"},
    }


def test_download_returns_the_file_and_delete_removes_it(
    client, manager, verifier, reader
):
    data = make_docx(["{{Vehicle}}"])
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="formulation_sheet",
        data=data,
    ).json()
    url = f"{BASE}/templates/{created['id']}"

    downloaded = client.get(f"{url}/download", headers=reader["headers"])
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.headers["content-type"].startswith(DOCX_MIME)
    assert downloaded.content == data

    # Deleting stops a document from being exported at all: the Manager's,
    # as in Odoo (unlink on export.to.word for docx_manager only).
    assert client.delete(url, headers=reader["headers"]).status_code == 403
    assert client.delete(url, headers=verifier["headers"]).status_code == 403
    assert client.delete(url, headers=manager["headers"]).status_code == 204
    assert client.get(url, headers=manager["headers"]).status_code == 404


def test_bulk_delete_reports_what_it_skipped(client, manager):
    a = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["a"]),
    ).json()
    b = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="formulation_sheet",
        data=make_docx(["b"]),
    ).json()
    response = client.post(
        f"{BASE}/templates/bulk/delete",
        headers=manager["headers"],
        json={"ids": [a["id"], b["id"], "00000000-0000-0000-0000-000000000001"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["done"] == 2
    assert [s["reason"] for s in response.json()["skipped"]] == ["not found"]
    assert (
        client.get(f"{BASE}/templates", headers=manager["headers"]).json()["total"] == 0
    )


def test_the_contract_lists_every_document_kind(client, reader):
    response = client.get(f"{BASE}/templates/contract", headers=reader["headers"])
    assert response.status_code == 200, response.text
    kinds = {d["code"]: d for d in response.json()["discriminators"]}
    assert len(kinds) == 10
    assert {d["entity"] for d in kinds.values()} == {"study", "deviation"}
    assert "date_of_msa" in kinds["change_order"]["keys"]
    assert kinds["change_order"]["list_keys"] == ["change_orders"]
    assert "Impact_Assessment" in kinds["deviation_facility_glp"]["html_keys"]
    assert "Facility_Director" in kinds["deviation_facility_glp"]["keys"]
    assert "Study_Director_SD" in kinds["deviation_study_method"]["keys"]
    assert kinds["deviation_study_protocol"]["label"] == "Study – Protocol deviation"


def test_other_tenant_cannot_see_download_or_delete(
    client, manager, other_tenant_manager
):
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["x"]),
    ).json()
    other = other_tenant_manager["headers"]
    url = f"{BASE}/templates/{created['id']}"
    assert client.get(f"{BASE}/templates", headers=other).json()["total"] == 0
    assert client.get(url, headers=other).status_code == 404
    assert client.get(f"{url}/download", headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    bulk = client.post(
        f"{BASE}/templates/bulk/delete", headers=other, json={"ids": [created["id"]]}
    )
    assert bulk.json()["done"] == 0
    # Still there for its owner.
    assert client.get(url, headers=manager["headers"]).status_code == 200
    # And the other tenant may bind its own template to the same kind.
    assert (
        upload(
            client,
            other,
            entity="study",
            discriminator="change_order",
            data=make_docx(["y"]),
        ).status_code
        == 201
    )
