"""`Substance.balance_used_equipment_id` and
`SubstanceUsage.balance_used_equipment_id` -- FK into `maintenance`'s
equipment register instead of a typed asset number, same as
`chem_inventory.Chemical.balance_used_equipment_id`.
"""

from __future__ import annotations

import uuid
from datetime import date

from api.v1.maintenance.models import MtEquipment, MtEquipmentCategory

from .test_substances import BACK, _checkout, _create


def _make_equipment(db, company_id, *, usage_key: str | None = "weighing") -> str:
    category = MtEquipmentCategory(
        company_id=company_id,
        name=f"Category-{uuid.uuid4().hex[:8]}",
        code_variable=uuid.uuid4().hex[:8].upper(),
        usage_key=usage_key,
    )
    db.add(category)
    db.flush()

    equipment = MtEquipment(
        company_id=company_id,
        name=f"Balance-{uuid.uuid4().hex[:8]}",
        category_id=category.id,
        effective_date=date.today(),
    )
    db.add(equipment)
    db.commit()
    db.refresh(equipment)
    return str(equipment.id)


# ── Substance.balance_used_equipment_id ───────────────────────────────────────


def test_create_with_an_unknown_equipment_id_is_refused(
    client, seeded_substance_config, st_manager_headers
):
    response = client.post(
        "/substance_tracker/substances",
        headers=st_manager_headers,
        json={
            "kind": "reagent",
            "name": "Sodium chloride",
            "balance_used_equipment_id": str(uuid.uuid4()),
        },
    )
    assert response.status_code == 404, response.text


def test_update_can_set_and_clear_balance_used_equipment(
    client, db, seeded_substance_config, st_manager_headers
):
    equipment_id = _make_equipment(db, seeded_substance_config.id)
    substance = _create(client, st_manager_headers)
    assert substance["balance_used_equipment_id"] is None

    response = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"balance_used_equipment_id": equipment_id},
    )
    assert response.status_code == 200, response.text
    assert response.json()["balance_used_equipment_id"] == equipment_id

    cleared = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"balance_used_equipment_id": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["balance_used_equipment_id"] is None


def test_equipment_from_another_company_is_not_a_valid_balance_used(
    client, db, seeded_substance_config, st_manager_headers
):
    from api.v1.company.models import Company

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other-{uuid.uuid4().hex[:8]}"
    )
    db.add(other_company)
    db.commit()
    other_equipment_id = _make_equipment(db, other_company.id)

    substance = _create(client, st_manager_headers)
    response = client.patch(
        f"/substance_tracker/substances/{substance['id']}",
        headers=st_manager_headers,
        json={"balance_used_equipment_id": other_equipment_id},
    )
    assert response.status_code == 404, response.text


# ── SubstanceUsage.balance_used_equipment_id ──────────────────────────────────


def test_a_withdrawal_can_record_which_balance_it_was_weighed_on(
    client, db, seeded_substance_config, st_manager_headers
):
    equipment_id = _make_equipment(db, seeded_substance_config.id)
    substance = _create(client, st_manager_headers)

    response = _checkout(
        client,
        st_manager_headers,
        substance["id"],
        ending_weight="45.0000",
        datetime_in=BACK,
        balance_used_equipment_id=equipment_id,
    )
    assert response.status_code == 201, response.text
    assert response.json()["balance_used_equipment_id"] == equipment_id


def test_a_withdrawal_with_an_unknown_balance_is_refused(
    client, seeded_substance_config, st_manager_headers
):
    substance = _create(client, st_manager_headers)
    response = _checkout(
        client,
        st_manager_headers,
        substance["id"],
        balance_used_equipment_id=str(uuid.uuid4()),
    )
    assert response.status_code == 404, response.text


def test_correcting_a_withdrawal_can_set_the_balance_afterward(
    client, db, seeded_substance_config, st_manager_headers
):
    equipment_id = _make_equipment(db, seeded_substance_config.id)
    substance = _create(client, st_manager_headers)
    usage = _checkout(client, st_manager_headers, substance["id"]).json()
    assert usage["balance_used_equipment_id"] is None

    corrected = client.patch(
        f"/substance_tracker/substances/{substance['id']}/custody/{usage['id']}",
        headers=st_manager_headers,
        json={"balance_used_equipment_id": equipment_id},
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["balance_used_equipment_id"] == equipment_id
