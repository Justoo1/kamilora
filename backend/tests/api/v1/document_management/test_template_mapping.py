"""A template's record and variable mapping (Nii, 2026-10-16).

After the model, the form picks an actual record; a file whose variables do
not match is mapped field by field before it is saved, and the export fills
each variable from the field it was mapped to. The file stays as uploaded.
"""

import uuid

from .conftest import BASE, DOCX_MIME, edit, make_docx, make_study, paragraphs, upload

FOREIGN_CO = make_docx(
    [
        "For {{Client_Name}} on {{MSA Date}}: {{Study_number}}",
        "{% for c in orders %}{{c.name}};{% endfor %}",
        "Note {{junk}}.",
    ]
)

FOREIGN_CO_MAP = {
    "Client_Name": "partner_id_name",
    "MSA Date": "date_of_msa",
    "Study_number": "study_number",
    "orders": "change_orders",
    "junk": "",
}


def _check(client, headers, data, discriminator="change_order", entity="study"):
    response = client.post(
        f"{BASE}/templates/check",
        headers=headers,
        data={"entity": entity, "discriminator": discriminator},
        files={"file": ("t.docx", data, DOCX_MIME)},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_the_check_suggests_the_field_each_variable_means(client, manager):
    body = _check(client, manager["headers"], FOREIGN_CO)
    assert body["unknown"] == ["orders", "Client_Name", "Study_number", "junk"]
    assert body["invalid"] == ["MSA Date"]
    assert body["loop_sources"] == ["orders"]
    # Same letters, or the same words in another order; nothing is guessed
    # for a name no field resembles.
    assert body["suggestions"] == {
        "Study_number": "study_number",
        "MSA Date": "date_of_msa",
    }
    # The sentence each one sits in, for whoever maps it.
    assert body["snippets"]["Client_Name"] == (
        "For {{Client_Name}} on {{MSA Date}}: {{Study_number}}"
    )
    assert body["snippets"]["orders"] == "{% for c in orders %}{{c.name}};{% endfor %}"
    assert body["snippets"]["junk"] == "Note {{junk}}."
    assert set(body["snippets"]) == {
        "orders",
        "Client_Name",
        "Study_number",
        "junk",
        "MSA Date",
    }


def test_the_contract_lists_what_a_variable_can_be_mapped_to(client, reader):
    kinds = {
        d["code"]: {f["key"]: f for f in d["fields"]}
        for d in client.get(
            f"{BASE}/templates/contract", headers=reader["headers"]
        ).json()["discriminators"]
    }
    co = kinds["change_order"]
    assert co["partner_id_name"] == {
        "key": "partner_id_name",
        "label": "Sponsor name",
        "kind": "text",
    }
    assert co["change_orders"]["kind"] == "list"
    assert co["change_order_line_text12"]["label"] == (
        "Change order 1, line 2 – description"
    )
    assert co["change_order_line_text12"]["kind"] == "numbered"
    sop = kinds["deviation_study_sop"]
    assert sop["Impact_Assessment"]["kind"] == "rich"
    assert sop["Author_Signature"]["kind"] == "image"
    assert sop["Study_Days"]["label"] == "Study day(s)"


def test_a_mapped_template_prints_the_mapped_fields(client, manager, study):
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=FOREIGN_CO,
        tag_map=FOREIGN_CO_MAP,
    )
    assert created.status_code == 201, created.text
    assert created.json()["unresolved_tags"] == []

    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order",
        headers=manager["headers"],
        params={"msa_date": "2025-03-01"},
    )
    assert response.status_code == 200, response.text
    text = paragraphs(response.content)
    assert text[0] == "For Deciphera Pharmaceuticals on 01-Mar-2025: S00042"
    assert text[1].count(";") == 3  # the study has three change orders
    assert text[2] == "Note ."

    # The stored file is the one uploaded, tags and all.
    download = client.get(
        f"{BASE}/templates/{created.json()['id']}/download",
        headers=manager["headers"],
    )
    assert download.content == FOREIGN_CO


def test_a_mapping_must_fit_the_document(client, manager):
    for wrong in (
        {"Client_Name": "Vehicle"},  # a Formulation Sheet field
        {"Client_Name": "change_orders"},  # a list printed as text
        {"orders": "study_number"},  # a loop over text
    ):
        response = upload(
            client,
            manager["headers"],
            entity="study",
            discriminator="change_order",
            data=FOREIGN_CO,
            tag_map={**FOREIGN_CO_MAP, **wrong},
        )
        assert response.status_code == 422, (wrong, response.text)
        assert response.json()["code"] == "template.bad_mapping"


def test_replacing_the_file_keeps_the_mappings_still_used(client, manager):
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["{{Client_Name}} {{junk}}"]),
        tag_map={"Client_Name": "partner_id_name", "junk": ""},
    ).json()

    replaced = edit(
        client,
        manager["headers"],
        created["id"],
        file=make_docx(["Dear {{Client_Name}}"]),
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["tag_map"] == {"Client_Name": "partner_id_name"}

    # A file with a variable the kept map does not answer waits for one.
    refused = edit(
        client,
        manager["headers"],
        created["id"],
        file=make_docx(["Dear {{Client_Name}} {{new_thing}}"]),
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "template.unmapped_tags"
    assert "new_thing" in refused.json()["message"]

    remapped = edit(
        client,
        manager["headers"],
        created["id"],
        file=make_docx(["Dear {{Client_Name}} {{new_thing}}"]),
        tag_map={"Client_Name": "partner_id_name", "new_thing": "study_title"},
    )
    assert remapped.status_code == 200, remapped.text
    assert remapped.json()["tag_map"] == {
        "Client_Name": "partner_id_name",
        "new_thing": "study_title",
    }


def test_the_record_is_kept_and_shows_what_each_field_prints(
    client, db, manager, verifier, reader, study, other_company
):
    created = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["{{study_number}}"]),
        record=study.id,
    )
    assert created.status_code == 201, created.text
    template_id = created.json()["id"]
    assert created.json()["sample_record"] == {
        "id": str(study.id),
        "label": "S00042",
        "detail": "Rat toxicology, 28 day",
    }
    fetched = client.get(f"{BASE}/templates/{template_id}", headers=reader["headers"])
    assert fetched.json()["sample_record"]["label"] == "S00042"

    params = {"discriminator": "change_order", "record_id": str(study.id)}
    sample = client.get(
        f"{BASE}/templates/sample", headers=manager["headers"], params=params
    )
    assert sample.status_code == 200, sample.text
    values = sample.json()["values"]
    assert values["partner_id_name"] == "Deciphera Pharmaceuticals"
    assert values["study_number"] == "S00042"
    assert values["change_orders"] == "3 rows"
    assert values["change_order_line_text11"] == "Extra histology"
    assert values["date_of_msa"].startswith("____")

    # A Change Order shows money: not for a group that cannot export one.
    for other in (verifier, reader):
        assert (
            client.get(
                f"{BASE}/templates/sample", headers=other["headers"], params=params
            ).status_code
            == 403
        )

    # Cleared with an empty value; a study of another company is refused.
    cleared = edit(
        client, manager["headers"], template_id, data={"sample_record_id": ""}
    )
    assert cleared.json()["sample_record"] is None
    foreign = make_study(db, other_company, number="X1", title="Theirs")
    refused = edit(
        client,
        manager["headers"],
        template_id,
        data={"sample_record_id": str(foreign.id)},
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "template.record_unknown"
    missing = client.get(
        f"{BASE}/templates/sample",
        headers=manager["headers"],
        params={"discriminator": "change_order", "record_id": str(uuid.uuid4())},
    )
    assert missing.status_code == 422
