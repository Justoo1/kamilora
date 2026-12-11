"""Bulk delete, archive/unarchive, the reference-value permission branch, and
CSV import — the additions that bring the UI in line with the Odoo spec.
"""

from __future__ import annotations

import io


def _ref(client, headers, domain, code):
    rows = client.get(
        f"/substance_tracker/reference-values?domain={domain}", headers=headers
    ).json()
    return next(r for r in rows if r["code"] == code)["id"]


def _create(client, headers, **overrides):
    payload = {
        "kind": "reagent",
        "name": "Sodium chloride",
        "amount_received": "100.0000",
        **overrides,
    }
    response = client.post(
        "/substance_tracker/substances", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _controlled(client, headers, **overrides):
    return _create(
        client,
        headers,
        kind="controlled",
        name=None,
        name_ref_id=_ref(client, headers, "controlled_substance_name", "ketamine"),
        dea_schedule="iii",
        **overrides,
    )


# ── Bulk delete ────────────────────────────────────────────────────────────────


def test_bulk_delete_removes_every_selected_row(
    client, seeded_substance_config, st_manager_headers
):
    a = _create(client, st_manager_headers, kind="reagent")
    b = _create(client, st_manager_headers, kind="test_article")

    response = client.post(
        "/substance_tracker/substances/bulk-delete",
        headers=st_manager_headers,
        json={"ids": [a["id"], b["id"]], "reason": "Entered in error"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": 2}

    assert (
        client.get(
            f"/substance_tracker/substances/{a['id']}", headers=st_manager_headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/substance_tracker/substances/{b['id']}", headers=st_manager_headers
        ).status_code
        == 404
    )


def test_bulk_delete_is_all_or_nothing_on_an_unknown_id(
    client, seeded_substance_config, st_manager_headers
):
    a = _create(client, st_manager_headers, kind="reagent")
    response = client.post(
        "/substance_tracker/substances/bulk-delete",
        headers=st_manager_headers,
        json={"ids": [a["id"], "00000000-0000-0000-0000-000000000000"], "reason": "x"},
    )
    assert response.status_code == 404, response.text
    # Nothing was deleted, including the valid id.
    assert (
        client.get(
            f"/substance_tracker/substances/{a['id']}", headers=st_manager_headers
        ).status_code
        == 200
    )


def test_bulk_delete_is_all_or_nothing_on_custody_history(
    client, seeded_substance_config, st_manager_headers
):
    a = _create(client, st_manager_headers, kind="reagent")
    b = _create(client, st_manager_headers, kind="reagent")
    client.post(
        f"/substance_tracker/substances/{b['id']}/custody",
        headers=st_manager_headers,
        json={
            "datetime_out": "2026-05-04T09:00:00Z",
            "starting_weight": "10.0000",
        },
    )

    response = client.post(
        "/substance_tracker/substances/bulk-delete",
        headers=st_manager_headers,
        json={"ids": [a["id"], b["id"]], "reason": "x"},
    )
    assert response.status_code == 409, response.text
    assert b["number"] in response.json()["message"]
    # The clean row survives too — all-or-nothing.
    assert (
        client.get(
            f"/substance_tracker/substances/{a['id']}", headers=st_manager_headers
        ).status_code
        == 200
    )


def test_bulk_delete_narrows_on_a_controlled_row(
    client, seeded_substance_config, st_manager_headers, st_no_controlled_headers
):
    """A Pharmacy Manager without Controlled Substance Manager cannot bulk-delete
    a selection that includes a controlled substance — same narrowing as every
    other action on that register."""
    ordinary = _create(client, st_manager_headers, kind="reagent")
    controlled = _controlled(client, st_manager_headers)

    response = client.post(
        "/substance_tracker/substances/bulk-delete",
        headers=st_no_controlled_headers,
        json={"ids": [ordinary["id"], controlled["id"]], "reason": "x"},
    )
    assert response.status_code == 403, response.text
    assert (
        client.get(
            f"/substance_tracker/substances/{ordinary['id']}",
            headers=st_manager_headers,
        ).status_code
        == 200
    )


# ── Archive / unarchive ────────────────────────────────────────────────────────


def test_archive_then_unarchive_round_trips(
    client, seeded_substance_config, st_manager_headers
):
    a = _create(client, st_manager_headers, kind="reagent")

    archived = client.post(
        f"/substance_tracker/substances/{a['id']}/archive", headers=st_manager_headers
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["is_active"] is False

    # Idempotent — archiving again is a no-op, not an error.
    again = client.post(
        f"/substance_tracker/substances/{a['id']}/archive", headers=st_manager_headers
    )
    assert again.status_code == 200
    assert again.json()["is_active"] is False

    restored = client.post(
        f"/substance_tracker/substances/{a['id']}/unarchive", headers=st_manager_headers
    )
    assert restored.status_code == 200
    assert restored.json()["is_active"] is True


def test_archive_requires_manage_controlled_for_the_controlled_register(
    client, seeded_substance_config, st_manager_headers, st_readonly_headers
):
    """Pharmacy Archivist alone (read + archive, no manage_controlled) cannot
    archive a controlled substance — narrowed the same way bulk-delete and
    every other controlled-register action is."""
    ordinary = _create(client, st_manager_headers, kind="reagent")
    controlled = _controlled(client, st_manager_headers)

    denied = client.post(
        f"/substance_tracker/substances/{controlled['id']}/archive",
        headers=st_readonly_headers,
    )
    assert denied.status_code == 403, denied.text

    allowed = client.post(
        f"/substance_tracker/substances/{ordinary['id']}/archive",
        headers=st_readonly_headers,
    )
    assert allowed.status_code == 200, allowed.text


# ── Reference-value permission branch ──────────────────────────────────────────


def test_controlled_substance_names_need_manage_controlled_not_configure(
    client, seeded_substance_config, st_manager_headers, st_no_controlled_headers
):
    """A Pharmacy Manager without Controlled Substance Manager can configure
    the five ordinary pick-lists but not Controlled Substance Names — the
    legacy module's own "Super User" restriction, now enforced."""
    ordinary_create = client.post(
        "/substance_tracker/reference-values",
        headers=st_no_controlled_headers,
        json={"domain": "fate", "code": "test-fate", "label": "Test Fate"},
    )
    assert ordinary_create.status_code == 201, ordinary_create.text

    name_create = client.post(
        "/substance_tracker/reference-values",
        headers=st_no_controlled_headers,
        json={
            "domain": "controlled_substance_name",
            "code": "test-name",
            "label": "Test Name",
        },
    )
    assert name_create.status_code == 403, name_create.text

    # A Controlled Substance Manager can.
    allowed = client.post(
        "/substance_tracker/reference-values",
        headers=st_manager_headers,
        json={
            "domain": "controlled_substance_name",
            "code": "test-name-2",
            "label": "Test Name 2",
        },
    )
    assert allowed.status_code == 201, allowed.text

    # And the same branch applies to update/delete, not just create.
    value_id = allowed.json()["id"]
    update_denied = client.patch(
        f"/substance_tracker/reference-values/{value_id}",
        headers=st_no_controlled_headers,
        json={"label": "Renamed"},
    )
    assert update_denied.status_code == 403, update_denied.text


# ── CSV import ──────────────────────────────────────────────────────────────────


def _csv(rows: list[str]) -> io.BytesIO:
    return io.BytesIO(("\n".join(rows)).encode("utf-8"))


def test_import_preview_creates_a_row_per_valid_line(
    client, seeded_substance_config, st_manager_headers
):
    body = _csv(
        [
            "Register,Name,Amount Received,Amount Unit",
            "Reagent,Imported Saline,250,g",
        ]
    )
    response = client.post(
        "/substance_tracker/substances/import/preview",
        headers=st_manager_headers,
        files={"file": ("rows.csv", body, "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["imported"] is False
    assert result["rows"][0]["action"] == "create", result["rows"]
    assert result["to_create"] == 1
    assert result["errors"] == 0


def test_import_leaves_an_unresolved_storage_location_blank_and_reports_it(
    client, seeded_substance_config, st_manager_headers
):
    body = _csv(
        [
            "Register,Name,Storage Location",
            "Reagent,Imported Buffer,Nonexistent Shelf",
        ]
    )
    response = client.post(
        "/substance_tracker/substances/import",
        headers=st_manager_headers,
        files={"file": ("rows.csv", body, "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["imported"] is True
    assert result["to_create"] == 1
    assert "Nonexistent Shelf" in result["unknown_reference_values"]

    substance_id = result["rows"][0]["substance_id"]
    created = client.get(
        f"/substance_tracker/substances/{substance_id}", headers=st_manager_headers
    ).json()
    assert created["storage_location_id"] is None


def test_import_requires_manage_controlled_for_a_controlled_row(
    client, seeded_substance_config, st_no_controlled_headers
):
    body = _csv(
        [
            "Register,Controlled Substance Name,DEA Schedule",
            "Controlled,Ketamine,III",
        ]
    )
    response = client.post(
        "/substance_tracker/substances/import/preview",
        headers=st_no_controlled_headers,
        files={"file": ("rows.csv", body, "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["errors"] == 1
    assert "Controlled Substance Manager" in result["rows"][0]["messages"][0]


def test_import_template_downloads_a_workbook(
    client, seeded_substance_config, st_manager_headers
):
    response = client.get(
        "/substance_tracker/substances/import/template", headers=st_manager_headers
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert len(response.content) > 0


# ── Barcode PDF ─────────────────────────────────────────────────────────────────


def test_label_pdf_renders_for_one_substance(
    client, seeded_substance_config, st_manager_headers
):
    a = _create(client, st_manager_headers, kind="reagent")
    response = client.get(
        f"/substance_tracker/substances/{a['id']}/label/pdf", headers=st_manager_headers
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")


def test_label_pdf_renders_at_any_valid_print_size(
    client, seeded_substance_config, st_manager_headers
):
    """1 and 100 are the extremes of the bound the model enforces — the
    renderer has to survive both, not just the default."""
    for size in (1, 50, 100):
        a = _create(client, st_manager_headers, kind="reagent", barcode_print_size=size)
        response = client.get(
            f"/substance_tracker/substances/{a['id']}/label/pdf",
            headers=st_manager_headers,
        )
        assert response.status_code == 200, (size, response.text)
        assert response.content.startswith(b"%PDF")


def test_label_pdf_renders_a_sheet_for_several_substances(
    client, seeded_substance_config, st_manager_headers
):
    a = _create(client, st_manager_headers, kind="reagent")
    b = _create(client, st_manager_headers, kind="test_article")
    response = client.post(
        "/substance_tracker/substances/labels/pdf",
        headers=st_manager_headers,
        json={"ids": [a["id"], b["id"]], "fmt": "a4"},
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF")
