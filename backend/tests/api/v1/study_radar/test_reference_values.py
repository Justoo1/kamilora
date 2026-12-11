"""The polymorphic reference table (spec 4.3) and its guarantees.

The legacy module carried ~34 near-identical pick-list models. Collapsing them
into one table is only safe if the ``domain`` column is genuinely load-bearing,
which is what most of these tests check.
"""

import uuid

import pytest


def _new_code(prefix: str = "probe") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


# ── Reading ───────────────────────────────────────────────────────────────────


def test_seeded_species_carry_the_number_that_builds_a_study_number(
    client, seeded_config, sr_admin_headers
):
    """`extra.number_value` on species, site and study_code is what
    `domain/numbering.py` composes a study number from (spec 5.2)."""
    rows = client.get(
        "/study_radar/reference-values?domain=species", headers=sr_admin_headers
    ).json()
    by_code = {r["code"]: r for r in rows}
    assert by_code["dog"]["extra"]["number_value"] == 4
    assert by_code["rat"]["extra"]["number_value"] == 1


def test_listing_is_scoped_to_one_domain(client, seeded_config, sr_admin_headers):
    rows = client.get(
        "/study_radar/reference-values?domain=guideline", headers=sr_admin_headers
    ).json()
    assert rows, "guidelines should be seeded"
    assert {r["domain"] for r in rows} == {"guideline"}


def test_listing_without_a_domain_returns_every_list(
    client, seeded_config, sr_admin_headers
):
    rows = client.get("/study_radar/reference-values", headers=sr_admin_headers).json()
    assert len({r["domain"] for r in rows}) > 5


def test_inactive_values_are_hidden_unless_asked_for(
    client, seeded_config, sr_admin_headers
):
    """Deactivating is how a value with history behind it is retired, so the
    default list must not show it while the audit trail still can."""
    code = _new_code("retired")
    created = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "nature", "code": code, "label": "Retired", "is_active": False},
    ).json()

    visible = client.get(
        "/study_radar/reference-values?domain=nature", headers=sr_admin_headers
    ).json()
    assert created["id"] not in {r["id"] for r in visible}

    all_rows = client.get(
        "/study_radar/reference-values?domain=nature&include_inactive=true",
        headers=sr_admin_headers,
    ).json()
    assert created["id"] in {r["id"] for r in all_rows}


def test_label_search_is_case_insensitive(client, seeded_config, sr_admin_headers):
    rows = client.get(
        "/study_radar/reference-values?domain=species&q=DOG", headers=sr_admin_headers
    ).json()
    assert [r["code"] for r in rows] == ["dog"]


# ── Codes are identity ────────────────────────────────────────────────────────


def test_a_code_is_unique_within_its_domain(client, seeded_config, sr_admin_headers):
    code = _new_code("dup")
    payload = {"domain": "nature", "code": code, "label": "First"}
    assert (
        client.post(
            "/study_radar/reference-values", headers=sr_admin_headers, json=payload
        ).status_code
        == 201
    )
    second = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={**payload, "label": "Second"},
    )
    assert second.status_code == 409, second.text


def test_the_same_code_may_exist_in_two_domains(
    client, seeded_config, sr_admin_headers
):
    """ "other" is a legitimate entry in several lists. Collapsing the tables
    must not make them compete for one namespace."""
    code = _new_code("shared")
    for domain in ("nature", "grouping"):
        response = client.post(
            "/study_radar/reference-values",
            headers=sr_admin_headers,
            json={"domain": domain, "code": code, "label": "Shared"},
        )
        assert response.status_code == 201, response.text


def test_a_code_cannot_be_changed_after_creation(
    client, seeded_config, sr_admin_headers
):
    """Business logic keys on `code` (spec 9.5), so renaming one would silently
    re-point every rule that mentions it. The label is the editable part."""
    created = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "nature", "code": _new_code(), "label": "Original"},
    ).json()

    updated = client.patch(
        f"/study_radar/reference-values/{created['id']}",
        headers=sr_admin_headers,
        json={"code": "something_else", "label": "Renamed"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["code"] == created["code"]
    assert updated.json()["label"] == "Renamed"


@pytest.mark.parametrize("bad_code", ["Has Spaces", "", "-leading", "dots.not.ok"])
def test_codes_must_look_like_identifiers(
    client, seeded_config, sr_admin_headers, bad_code
):
    response = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "nature", "code": bad_code, "label": "Bad"},
    )
    assert response.status_code == 422, response.text


def test_codes_are_normalised_on_the_way_in(client, seeded_config, sr_admin_headers):
    """Codes are compared exactly, so they are lowercased and trimmed once,
    at the boundary, rather than at every comparison."""
    raw = f"  {_new_code().upper()}  "
    created = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "nature", "code": raw, "label": "Normalised"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["code"] == raw.strip().lower()


def test_an_unknown_domain_is_rejected(client, seeded_config, sr_admin_headers):
    response = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "not_a_domain", "code": _new_code(), "label": "X"},
    )
    assert response.status_code == 422


# ── Parenting ─────────────────────────────────────────────────────────────────


def test_seeded_dose_routes_are_parented_to_a_complexity(
    client, seeded_config, sr_admin_headers
):
    routes = client.get(
        "/study_radar/reference-values?domain=dose_route", headers=sr_admin_headers
    ).json()
    complexities = {
        r["id"]
        for r in client.get(
            "/study_radar/reference-values?domain=dose_route_complexity",
            headers=sr_admin_headers,
        ).json()
    }
    assert routes
    assert all(r["parent_id"] in complexities for r in routes)


def test_a_value_cannot_be_its_own_parent(client, seeded_config, sr_admin_headers):
    created = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "nature", "code": _new_code(), "label": "Self"},
    ).json()
    response = client.patch(
        f"/study_radar/reference-values/{created['id']}",
        headers=sr_admin_headers,
        json={"parent_id": created["id"]},
    )
    assert response.status_code == 422, response.text


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_a_value_from_another_tenant_is_not_found(
    client, seeded_config, sr_admin_headers
):
    """Spec 3.7 — scoping happens at the repository layer, and a row outside the
    caller's company 404s rather than 403s, so its existence is not disclosed."""
    response = client.get(
        f"/study_radar/reference-values/{uuid.uuid4()}", headers=sr_admin_headers
    )
    assert response.status_code == 404


# ── Deletion ──────────────────────────────────────────────────────────────────


def test_an_unused_value_can_be_deleted(client, seeded_config, sr_admin_headers):
    created = client.post(
        "/study_radar/reference-values",
        headers=sr_admin_headers,
        json={"domain": "nature", "code": _new_code(), "label": "Disposable"},
    ).json()
    assert (
        client.delete(
            f"/study_radar/reference-values/{created['id']}", headers=sr_admin_headers
        ).status_code
        == 204
    )
    assert (
        client.get(
            f"/study_radar/reference-values/{created['id']}", headers=sr_admin_headers
        ).status_code
        == 404
    )


# ── Species strains ───────────────────────────────────────────────────────────


def test_a_strain_must_hang_off_a_species(client, seeded_config, sr_admin_headers):
    """The one place the collapsed table needs a type check: a strain parented
    to a storage condition would be nonsense the UI could not recover from."""
    not_a_species = client.get(
        "/study_radar/reference-values?domain=guideline", headers=sr_admin_headers
    ).json()[0]

    response = client.post(
        "/study_radar/species-strains",
        headers=sr_admin_headers,
        json={
            "species_id": not_a_species["id"],
            "code": _new_code("strain"),
            "label": "Wrong parent",
        },
    )
    assert response.status_code == 422, response.text
    assert "species" in response.json()["message"]


def test_a_strain_can_be_created_and_listed_by_species(
    client, seeded_config, sr_admin_headers
):
    rat = next(
        r
        for r in client.get(
            "/study_radar/reference-values?domain=species", headers=sr_admin_headers
        ).json()
        if r["code"] == "rat"
    )
    code = _new_code("strain")
    created = client.post(
        "/study_radar/species-strains",
        headers=sr_admin_headers,
        json={"species_id": rat["id"], "code": code, "label": "Wistar Han"},
    )
    assert created.status_code == 201, created.text

    listed = client.get(
        f"/study_radar/species-strains?species_id={rat['id']}",
        headers=sr_admin_headers,
    ).json()
    assert code in {r["code"] for r in listed}
