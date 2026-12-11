"""The shared `st_reference_value` config CRUD behind Fate/Storage
Condition/Storage Option/Storage Location/Container/Receipt Condition/
Controlled Substance Names.

Container is the one domain whose `description` the UI exposes today -- a
free-text note maintained once on the container type and copied onto a
substance's own `container_description` when that container is picked
(frontend only; nothing here tests that copy, since it never reaches the API).
"""


def _create_value(client, headers, **overrides):
    payload = {
        "domain": "container",
        "code": "test-container",
        "label": "Test Container",
        **overrides,
    }
    response = client.post(
        "/substance_tracker/reference-values", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_a_container_can_be_created_with_a_description(
    client, seeded_substance_config, st_manager_headers
):
    value = _create_value(client, st_manager_headers, description="A clear glass vial.")
    assert value["description"] == "A clear glass vial."


def test_description_is_optional(client, seeded_substance_config, st_manager_headers):
    value = _create_value(client, st_manager_headers, code="no-desc")
    assert value["description"] is None


def test_a_description_can_be_edited(
    client, seeded_substance_config, st_manager_headers
):
    value = _create_value(client, st_manager_headers, code="editable")
    response = client.patch(
        f"/substance_tracker/reference-values/{value['id']}",
        headers=st_manager_headers,
        json={"description": "Updated description."},
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"] == "Updated description."


def test_a_description_can_be_cleared(
    client, seeded_substance_config, st_manager_headers
):
    value = _create_value(
        client, st_manager_headers, code="clearable", description="Will be cleared."
    )
    response = client.patch(
        f"/substance_tracker/reference-values/{value['id']}",
        headers=st_manager_headers,
        json={"description": None},
    )
    assert response.status_code == 200, response.text
    assert response.json()["description"] is None


def test_description_is_also_available_on_other_domains(
    client, seeded_substance_config, st_manager_headers
):
    """The column lives on the shared table, not a container-only one -- only
    the UI scopes the field to Container."""
    value = _create_value(
        client,
        st_manager_headers,
        domain="fate",
        code="desc-check-fate",
        label="Desc Check Fate",
        description="Some notes.",
    )
    assert value["description"] == "Some notes."


def test_description_has_a_max_length(
    client, seeded_substance_config, st_manager_headers
):
    response = client.post(
        "/substance_tracker/reference-values",
        headers=st_manager_headers,
        json={
            "domain": "container",
            "code": "too-long",
            "label": "Too Long",
            "description": "x" * 256,
        },
    )
    assert response.status_code == 422
