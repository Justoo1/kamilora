"""Migration c5e7a9b1d3f6: the PO number staff wrote in Additional Notes.

Before the animal had a PO number field the order was written in the notes.
The migration copies it across; these are the shapes the US data holds
(2,412 animals, 65 orders; Nii, 2026-11-18), run through the migration's own
statement. The Odoo import fills the field the same way for animals it
brings later (`services.po_number_from_notes`), and is held to the same
answers here.
"""

import importlib.util
from pathlib import Path

import pytest

from api.v1.test_management.models import TestSystem
from api.v1.test_management.services import po_number_from_notes

from .test_qa_colony import _animal

_MIGRATION = (
    Path(__file__).resolve().parents[4]
    / "app/alembic/versions/c5e7a9b1d3f6_tms_po_number_from_notes.py"
)


def _upgrade_sql() -> str:
    """The statement the migration runs."""
    spec = importlib.util.spec_from_file_location("po_from_notes", _MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.UPGRADE_SQL


def _backfilled(client, db, headers, species, notes, po_number=None):
    body = {"additional_notes": notes}
    if po_number is not None:
        body["po_number"] = po_number
    animal = _animal(client, headers, species, **body)
    # As the migration sends it: raw, with no parameters read out of it.
    db.connection().exec_driver_sql(_upgrade_sql())
    db.commit()
    db.expire_all()
    return db.query(TestSystem).filter(TestSystem.id == animal["id"]).one()


@pytest.mark.parametrize(
    ("notes", "expected"),
    [
        ("PO AS2508-2388", "AS2508-2388"),
        ("PO: AS2510-2569", "AS2510-2569"),
        ("PO 0527-2026", "0527-2026"),
        ("PO - AS2402-1336", "AS2402-1336"),
        ("PO-AS2402-1336\nAnimal was Adopted", "AS2402-1336"),
        ("PO AS 2508-2388", "AS2508-2388"),
        ("Po AS 2508-2388", "AS2508-2388"),
        ("PO AS2512-26915", "AS2512-26915"),
        ("PO AS25-08-2388", "AS25-08-2388"),
        ("PO AS2512-2691\nTransferred to training", "AS2512-2691"),
        ("Telemetry Surgery\nPO AS2512-2691", "AS2512-2691"),
    ],
)
def test_the_po_number_is_read_out_of_the_notes(
    client, db, admin_headers, species, notes, expected
):
    row = _backfilled(client, db, admin_headers, species, notes)
    assert row.po_number == expected
    # The Odoo import reads the same notes to the same answer.
    assert po_number_from_notes(notes) == expected
    # The notes are left exactly as they were.
    assert row.additional_notes == notes


@pytest.mark.parametrize(
    "notes",
    [
        "Adopted by KC Pet Project",
        "Post-op check 2026-01-04",
        "Polite, easy to handle",
        "PO pending",
    ],
)
def test_notes_with_no_order_number_copy_nothing(
    client, db, admin_headers, species, notes
):
    assert _backfilled(client, db, admin_headers, species, notes).po_number is None
    assert po_number_from_notes(notes) is None


def test_a_po_number_already_recorded_is_never_overwritten(
    client, db, admin_headers, species
):
    row = _backfilled(
        client, db, admin_headers, species, "PO AS2508-2388", po_number="AS9999-0001"
    )
    assert row.po_number == "AS9999-0001"
