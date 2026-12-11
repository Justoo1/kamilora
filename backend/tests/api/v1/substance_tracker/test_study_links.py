"""A substance's studies, set from Substance Tracker (2026-10-11).

Odoo kept `study_ids` on the substance form. Kamilora stored the links but no screen
could set them: the substance page pointed at the study's Test Substances tab,
which is read-only. The forms now pick studies through this module's own
lookup, so a Pharmacy user needs no Study Radar right, and save them through
the ordinary create and update calls.
"""

from __future__ import annotations

import uuid

import pytest

from api.v1.company.models import Company
from api.v1.study_radar.models import Study

LOOKUP = "/substance_tracker/lookups/studies"


def _study(db, company_id, *, number, title, active=True):
    study = Study(
        id=uuid.uuid4(),
        company_id=company_id,
        study_number=number,
        title=title,
        is_active=active,
    )
    db.add(study)
    db.commit()
    return study


@pytest.fixture
def studies(db, seeded_company):
    tag = uuid.uuid4().hex[:6]
    return {
        "rat": _study(
            db,
            seeded_company.id,
            number=f"LK-{tag}-1",
            title=f"Rat oral toxicity {tag}",
        ),
        "dog": _study(
            db,
            seeded_company.id,
            number=f"LK-{tag}-2",
            title=f"Dog cardiac safety {tag}",
        ),
        "old": _study(
            db,
            seeded_company.id,
            number=f"LK-{tag}-3",
            title=f"Archived pilot {tag}",
            active=False,
        ),
        "tag": tag,
    }


def _create(client, headers, **overrides):
    payload = {"kind": "test_article", "name": "HT-201", **overrides}
    response = client.post(
        "/substance_tracker/substances", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


def _history(client, headers, substance_id) -> str:
    response = client.get(
        f"/chatter/st_substance/{substance_id}/messages?limit=200", headers=headers
    )
    assert response.status_code == 200, response.text
    parts: list[str] = []
    for message in response.json():
        if message.get("body"):
            parts.append(message["body"])
    return "\n".join(parts)


def test_lookup_finds_studies_by_number_or_title(client, studies, st_manager_headers):
    tag = studies["tag"]
    by_title = client.get(
        LOOKUP, params={"q": f"cardiac safety {tag}"}, headers=st_manager_headers
    )
    assert by_title.status_code == 200, by_title.text
    assert [s["study_number"] for s in by_title.json()] == [studies["dog"].study_number]

    by_number = client.get(
        LOOKUP, params={"q": f"LK-{tag}"}, headers=st_manager_headers
    ).json()
    numbers = [s["study_number"] for s in by_number]
    # Newest number first; archived studies are not offered for new links.
    assert numbers == [studies["dog"].study_number, studies["rat"].study_number]


def test_lookup_names_the_studies_asked_for_archived_included(
    client, studies, st_manager_headers
):
    ids = [str(studies["rat"].id), str(studies["old"].id)]
    named = client.get(LOOKUP, params={"ids": ids}, headers=st_manager_headers).json()
    assert {s["id"] for s in named} == set(ids)
    assert {s["title"] for s in named} == {studies["rat"].title, studies["old"].title}


def test_a_pharmacy_user_without_study_radar_can_search(
    client, studies, st_user_headers
):
    response = client.get(LOOKUP, params={"q": studies["tag"]}, headers=st_user_headers)
    assert response.status_code == 200, response.text
    assert len(response.json()) == 2


def test_someone_outside_pharmacy_cannot_search(client, studies, st_outsider_headers):
    assert client.get(LOOKUP, headers=st_outsider_headers).status_code == 403


def test_another_companys_studies_are_never_offered(
    client, db, studies, seeded_substance_config, st_manager_headers
):
    other = Company(id=uuid.uuid4(), company_name=f"Other tenant {studies['tag']}")
    db.add(other)
    db.commit()
    foreign = _study(
        db, other.id, number=f"LK-{studies['tag']}-X", title="Foreign study"
    )
    found = client.get(
        LOOKUP, params={"q": f"LK-{studies['tag']}"}, headers=st_manager_headers
    ).json()
    assert str(foreign.id) not in {s["id"] for s in found}
    named = client.get(
        LOOKUP, params={"ids": [str(foreign.id)]}, headers=st_manager_headers
    ).json()
    assert named == []

    substance = _create(client, st_manager_headers)
    refused = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"study_ids": [str(foreign.id)]},
    )
    assert refused.status_code == 404, refused.text


def test_a_substance_is_linked_on_create_and_relinked_on_edit(
    client, studies, seeded_substance_config, st_manager_headers
):
    rat, dog = str(studies["rat"].id), str(studies["dog"].id)
    substance = _create(client, st_manager_headers, study_ids=[rat])
    assert substance["study_ids"] == [rat]

    edited = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"study_ids": [rat, dog], "expected_version": substance["version"]},
    )
    assert edited.status_code == 200, edited.text
    assert set(edited.json()["study_ids"]) == {rat, dog}

    on_dog = client.get(
        "/substance_tracker/substances",
        params={"study_id": dog},
        headers=st_manager_headers,
    ).json()["items"]
    assert substance["id"] in {s["id"] for s in on_dog}

    unlinked = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"study_ids": []},
    )
    assert unlinked.json()["study_ids"] == []


def test_relinking_studies_is_recorded_by_name(
    client, studies, seeded_substance_config, st_manager_headers
):
    """Study links are a link table, not a plain column — the generic
    field-by-field diff in ``update_substance`` can't see them on its own, so
    they need their own entry in the audit trail. Named, not by id: which
    study drew on a substance is exactly what a chain-of-custody audit asks."""
    rat, dog = str(studies["rat"].id), str(studies["dog"].id)
    substance = _create(client, st_manager_headers, study_ids=[rat])

    client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"study_ids": [dog], "expected_version": substance["version"]},
    )

    text = _history(client, st_manager_headers, substance["id"])
    assert "study_links" in text
    assert studies["rat"].study_number in text
    assert studies["dog"].study_number in text
