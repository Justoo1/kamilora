"""Study number generation end to end (spec 5.2).

The pure formatting is covered in ``domain/test_numbering.py``, including the
999 rollover. What is tested here is everything that touches the database: the
counter comes from a locked sequence, the number is unique, and a study that
already has one keeps it.
"""

import pytest

from .conftest import history


def _parts(client, headers):
    def pick(domain, code):
        rows = client.get(
            f"/study_radar/reference-values?domain={domain}", headers=headers
        ).json()
        return next(r for r in rows if r["code"] == code)["id"]

    return {
        "study_code_id": pick("study_code", "glp"),
        "site_id": pick("site", "kansas"),
        "species_id": pick("species", "dog"),
    }


def _create(client, headers, **overrides):
    payload = {"title": "Numbered study", **overrides}
    response = client.post("/study_radar/studies", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_a_number_is_composed_from_code_site_year_counter_and_species(
    client, seeded_config, sr_admin_headers
):
    """SCYY-NNNS. GLP is 2, Kansas is 1, Dog is 4."""
    study = _create(client, sr_admin_headers, design=_parts(client, sr_admin_headers))
    numbered = client.post(
        f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
    )
    assert numbered.status_code == 200, numbered.text

    number = numbered.json()["study_number"]
    assert number.startswith("21"), number
    assert number[4] == "-", number
    assert number.endswith("4"), number


def test_generating_a_number_twice_keeps_the_first(
    client, seeded_config, sr_admin_headers
):
    """Re-issuing would orphan every document, sample and invoice quoting the
    old number."""
    study = _create(client, sr_admin_headers, design=_parts(client, sr_admin_headers))
    first = client.post(
        f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
    ).json()["study_number"]
    second = client.post(
        f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
    ).json()["study_number"]
    assert first == second


def test_numbers_are_unique_across_studies(client, seeded_config, sr_admin_headers):
    """The property the legacy generator lost past 999, and which no constraint
    was there to catch."""
    parts = _parts(client, sr_admin_headers)
    numbers = []
    for _ in range(5):
        study = _create(client, sr_admin_headers, design=parts)
        numbers.append(
            client.post(
                f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
            ).json()["study_number"]
        )
    assert len(set(numbers)) == len(numbers), numbers


def test_the_counter_advances_monotonically(client, seeded_config, sr_admin_headers):
    """Drawn from a no_gap sequence under a row lock, not by counting rows —
    which is how the legacy substance numbering produced collisions."""
    parts = _parts(client, sr_admin_headers)
    counters = []
    for _ in range(3):
        study = _create(client, sr_admin_headers, design=parts)
        number = client.post(
            f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
        ).json()["study_number"]
        counters.append(int(number.split("-")[1][:-1]))
    assert counters == sorted(counters)
    assert len(set(counters)) == 3


@pytest.mark.parametrize(
    ("omit", "expected"),
    [
        ("study_code_id", "study code"),
        ("site_id", "site"),
        ("species_id", "species"),
    ],
)
def test_a_missing_part_names_itself(
    client, seeded_config, sr_admin_headers, omit, expected
):
    """The legacy system had a whole computed field building this message by
    string concatenation; here the caller gets the list as data."""
    design = _parts(client, sr_admin_headers)
    design.pop(omit)
    study = _create(client, sr_admin_headers, design=design)

    response = client.post(
        f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "study_number.incomplete"
    assert expected in response.json()["details"]["missing"]


def test_the_preview_says_what_is_missing_without_generating(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers)
    preview = client.get(
        f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
    ).json()
    assert preview["study_number"] is None
    assert preview["can_generate"] is False
    assert sorted(preview["missing"]) == ["site", "species", "study code"]


def test_the_preview_reports_ready_once_the_parts_are_set(
    client, seeded_config, sr_admin_headers
):
    study = _create(client, sr_admin_headers, design=_parts(client, sr_admin_headers))
    preview = client.get(
        f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers
    ).json()
    assert preview["can_generate"] is True
    assert preview["missing"] == []


def test_generating_a_number_records_its_reason(
    client, seeded_config, sr_admin_headers
):
    """The study number is a regulated field (spec 9.1)."""
    study = _create(client, sr_admin_headers, design=_parts(client, sr_admin_headers))
    client.post(f"/study_radar/studies/{study['id']}/number", headers=sr_admin_headers)
    # Posted explicitly rather than left to the tracking listener, which would
    # carry the number but not the reason beside it.
    text = history(client, sr_admin_headers, study["id"])
    assert "Study number assigned" in text
    assert "Reason:" in text


def test_numbering_requires_the_update_verb(
    client, seeded_config, sr_technician_headers, sr_admin_headers
):
    study = _create(client, sr_admin_headers, design=_parts(client, sr_admin_headers))
    response = client.post(
        f"/study_radar/studies/{study['id']}/number", headers=sr_technician_headers
    )
    assert response.status_code == 403
