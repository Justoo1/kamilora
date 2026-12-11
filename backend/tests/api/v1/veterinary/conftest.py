"""Fixtures for Veterinary Care API tests.

One module-scoped tenant (created directly, so it is seeded here the way
`company/services.py::get_or_create` would seed it), one user per role, and a
small colony: a room, two cages in it, and three animals.
"""

from __future__ import annotations

import uuid

import pytest

from core.security import hash_password
from tests.helpers.users import bearer_for_email, create_verified_user

#: Every fixture user's signature PIN.
SIGNATURE_PIN = "2468"

BASE = "/veterinary"


@pytest.fixture(scope="module")
def vet_company(db):
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company
    from api.v1.veterinary.seed import seed_veterinary_for_company

    company = Company(
        id=uuid.uuid4(),
        company_name=f"Vet Test Tenant {uuid.uuid4().hex[:6]}",
        timezone="UTC",
    )
    db.add(company)
    db.commit()
    seed_sequences_for_company(db, company.id)
    seed_veterinary_for_company(db, company.id)
    db.commit()
    db.refresh(company)
    return company


def make_user(db, company, groups: list[str]):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    user = create_verified_user(
        db, email=f"vet_{uuid.uuid4().hex[:10]}@test.com", company_id=company.id
    )
    user.company_id = company.id
    # Signing (exam notes) re-authenticates with the signature PIN.
    user.validation_pin = hash_password(SIGNATURE_PIN)
    for name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "veterinary", SecurityGroup.name == name)
            .first()
        )
        assert group is not None, (
            f"('veterinary', {name!r}) should be synced at startup"
        )
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.commit()
    db.refresh(user)
    return user


def headers_for(user) -> dict[str, str]:
    return bearer_for_email(user.email)


@pytest.fixture(scope="module")
def tech(db, vet_company):
    return make_user(db, vet_company, ["User"])


@pytest.fixture(scope="module")
def tech2(db, vet_company):
    return make_user(db, vet_company, ["User"])


@pytest.fixture(scope="module")
def vet(db, vet_company):
    return make_user(db, vet_company, ["Veterinarian"])


@pytest.fixture(scope="module")
def manager(db, vet_company):
    return make_user(db, vet_company, ["Manager"])


@pytest.fixture(scope="module")
def outsider(db, vet_company):
    """Same tenant, no veterinary group at all."""
    return make_user(db, vet_company, [])


@pytest.fixture(scope="module")
def colony(db, vet_company):
    from api.v1.facility.models import Floor, Room, RoomStatus
    from api.v1.hr.models import Species
    from api.v1.test_management.models import Location, TestSystem

    cid = vet_company.id
    species = Species(company_id=cid, name=f"Beagle {uuid.uuid4().hex[:4]}")
    floor = Floor(company_id=cid, name="Ground")
    db.add_all([species, floor])
    db.flush()
    room = Room(
        company_id=cid,
        name=f"Room A {uuid.uuid4().hex[:4]}",
        floor_id=floor.id,
        capacity=20,
        status=RoomStatus.available,
    )
    db.add(room)
    db.flush()
    cage1 = Location(
        company_id=cid, name=f"Cage 1 {uuid.uuid4().hex[:4]}", room_id=room.id
    )
    cage2 = Location(
        company_id=cid, name=f"Cage 2 {uuid.uuid4().hex[:4]}", room_id=room.id
    )
    db.add_all([cage1, cage2])
    db.flush()
    animals = [
        TestSystem(
            company_id=cid,
            name=f"D{n}-{uuid.uuid4().hex[:4]}",
            species_id=species.id,
            location_id=(cage1 if n < 2 else cage2).id,
            is_active=True,
        )
        for n in range(3)
    ]
    db.add_all(animals)
    db.commit()
    return {
        "room": room,
        "cages": [cage1, cage2],
        "animals": animals,
        "species": species,
    }


@pytest.fixture(scope="module")
def care_types(db, vet_company):
    from api.v1.veterinary.models import VetCareType

    rows = db.query(VetCareType).filter(VetCareType.company_id == vet_company.id).all()
    return {r.code: r for r in rows}


def new_case(client, user, animal_ids, care_type, **extra):
    payload = {
        "care_type_id": str(care_type.id),
        "animal_ids": [str(a) for a in animal_ids],
        "description": "Hunched and not eating since this morning.",
        **extra,
    }
    response = client.post(f"{BASE}/cases", headers=headers_for(user), json=payload)
    assert response.status_code == 201, response.text
    return response.json()
