"""`Chemical.balance_used_equipment_id` — FKs into `maintenance`'s equipment
register instead of a typed asset number.
"""

from __future__ import annotations

import uuid
from datetime import date

from api.v1.maintenance.models import MtEquipment, MtEquipmentCategory

from .test_chemicals import _create, _pick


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


def test_create_with_an_unknown_equipment_id_is_refused(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    response = client.post(
        "/chem_inventory/chemicals",
        headers=chem_manager_headers,
        json={
            "name": "Acetone",
            "storage_condition_id": _pick(
                client, chem_manager_headers, "storage-conditions"
            ),
            "storage_location_id": chem_storage_location_id,
            "storage_option_ids": [
                _pick(client, chem_manager_headers, "storage-options")
            ],
            "balance_used_equipment_id": str(uuid.uuid4()),
        },
    )
    assert response.status_code == 404, response.text


def test_update_can_set_and_clear_balance_used_equipment(
    client,
    db,
    seeded_chem_inventory_config,
    chem_manager_headers,
    chem_storage_location_id,
):
    equipment_id = _make_equipment(db, seeded_chem_inventory_config.id)

    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    assert chemical["balance_used_equipment_id"] is None

    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"balance_used_equipment_id": equipment_id},
    )
    assert response.status_code == 200, response.text
    assert response.json()["balance_used_equipment_id"] == equipment_id

    cleared = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"balance_used_equipment_id": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["balance_used_equipment_id"] is None


def test_update_with_an_unknown_equipment_id_is_404(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"balance_used_equipment_id": str(uuid.uuid4())},
    )
    assert response.status_code == 404, response.text


def test_equipment_from_another_company_is_not_a_valid_balance_used(
    client,
    db,
    seeded_chem_inventory_config,
    chem_manager_headers,
    chem_storage_location_id,
):
    from api.v1.company.models import Company

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other-{uuid.uuid4().hex[:8]}"
    )
    db.add(other_company)
    db.commit()
    other_equipment_id = _make_equipment(db, other_company.id)

    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    response = client.patch(
        f"/chem_inventory/chemicals/{chemical['id']}",
        headers=chem_manager_headers,
        json={"balance_used_equipment_id": other_equipment_id},
    )
    assert response.status_code == 404, response.text
