"""Chemical Inventory — a single-model, simplified sibling of Substance
Tracker's four registers.

Ported from the Odoo module `chem_inventory` (depends on `substance_tracker`
for storage location). The usage/study/amount-remaining logic the Odoo source
declares is entirely commented out there; none of it is ported.

Two legacy defects are closed by the schema itself, the same way Substance
Tracker's were:

* **The barcode is genuinely unique.** The Odoo constraint was declared as
  ``_sql_contraints`` (typo'd), so it was silently never created.
* **The chemical number is a real per-day sequence**, not a same-day row
  count compared against ``datetime.now()`` (see ``services.py`` for why the
  generic ``sequences`` module — year-scoped only — doesn't fit this and
  ``ChemNumberCounter`` below exists instead).

Reuses, one-way: `substance_tracker`'s shared `st_reference_value` table for
storage location (domain `storage_location`) — the same table that module's
own `storage_location_id` points at. Its two unit fields FK into
`products.uoms` instead, same as `substance_tracker`'s own plain
amount/weight fields now do -- a real convertible unit of mass/volume
belongs in the one table every module keeps those in, not a pick-list.
Nothing in `substance_tracker` or `products` imports from here.

Also depends on `maintenance`, one-way: `Chemical.balance_used_equipment_id`
FKs into its `MtEquipment` register, the cross-module contract
`maintenance/__init__.py` documents for exactly this field. Nothing in
`maintenance` imports from here.
"""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel

# ── Lookups ──────────────────────────────────────────────────────────────────
#
# Five separate tables, matching the Odoo source (which keeps its own
# `chemical.fate` etc. distinct from Substance Tracker's same-named lists,
# sharing only storage location). Each is just `name`, unique per company —
# CSV import resolves rows by name, and nothing else reads them structurally,
# so there is no `code`/`sequence`/`is_active` to maintain.


class ChemFate(BaseModel):
    __tablename__ = "chem_fate"
    name = Column(String(255), nullable=False)
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_chem_fate_name"),)


class ChemStorageCondition(BaseModel):
    __tablename__ = "chem_storage_condition"
    name = Column(String(255), nullable=False)
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_chem_storage_condition_name"),
    )


class ChemStorageOption(BaseModel):
    __tablename__ = "chem_storage_option"
    name = Column(String(255), nullable=False)
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_chem_storage_option_name"),
    )


class ChemReceiptCondition(BaseModel):
    __tablename__ = "chem_receipt_condition"
    name = Column(String(255), nullable=False)
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_chem_receipt_condition_name"),
    )


class ChemContainer(BaseModel):
    """A container type's own tare weight, read against a chemical's combined
    chemical-and-container figure (`Chemical.chemical_and_container_weight`).

    Both fields were free text at first (`String(64)`) -- nothing stopped a
    non-numeric weight or an invented unit from being typed, which is exactly
    what happened in practice. `container_weight` is a real `Numeric` now,
    and `container_weight_unit_id` FKs into `products.uoms`, the same real
    Unit-of-Measure table `Chemical`'s own weight fields point at (CLAUDE.md's
    `chem_inventory` dependency notes).
    """

    __tablename__ = "chem_container"
    name = Column(String(255), nullable=False)
    description = Column(String(255), nullable=True)
    container_weight = Column(Numeric(16, 4), nullable=True)
    container_weight_unit_id = Column(
        UUID(as_uuid=True), ForeignKey("uoms.id", ondelete="SET NULL"), nullable=True
    )
    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_chem_container_name"),
    )


class ChemicalStorageOptionLink(BaseModel):
    """`chemical_id` x `chem_storage_option` — a set, not exclusive: light
    protection, desiccation and a nitrogen purge can all apply at once."""

    __tablename__ = "chem_chemical_storage_option"

    chemical_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chem_chemical.id", ondelete="CASCADE"),
        nullable=False,
    )
    option_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chem_storage_option.id", ondelete="CASCADE"),
        nullable=False,
    )

    chemical = relationship("Chemical", back_populates="storage_options")

    __table_args__ = (
        UniqueConstraint(
            "chemical_id", "option_id", name="uq_chem_chemical_storage_option"
        ),
    )


# ── The chemical ─────────────────────────────────────────────────────────────


class Chemical(Chattered, BaseModel):
    __tablename__ = "chem_chemical"
    __chatter_model__ = "chem_chemical"
    #: Every editable column (everything on `ChemicalUpdate`) so the platform's
    #: own before/after-flush listener (`chatter/tracking.py`) posts a tracking
    #: entry for each field a PATCH actually changes, FK values resolved to
    #: their referenced row's name. `storage_option_ids` is the one editable
    #: thing left out — it's a many-to-many collection, which the listener
    #: explicitly can't see (`include_collections=False`); `services.py`'s
    #: `update_chemical` logs that one explicitly instead, through
    #: `chatter_log.py`, alongside a chemical's creation and deletion notes
    #: (also not flush-time attribute changes).
    __chatter_track__ = {
        "name": "Name",
        "barcode": "Barcode",
        "barcode_print_size": "Barcode Print Size",
        "user_id": "Assigned User",
        "department": "Department",
        "manufacturer_id": "Manufacturer",
        "client_id": "Client",
        "batch_lot_number": "Batch/Lot Number",
        "date_open_start": "Date Opened",
        "date_received": "Date Received",
        "expiration_date": "Expiration Date",
        "expiration_based_on": "Expiration Based On",
        "amount_received": "Amount Received",
        "amount_received_unit_id": "Amount Received Unit",
        "chemical_and_container_weight": "Chemical and Container Weight",
        "chemical_and_container_weight_unit_id": "Chemical and Container Weight Unit",
        "chemical_concentration": "Chemical Concentration",
        "test_article_concentration": "Test Article Concentration",
        "balance_used_equipment_id": "Balance Used",
        "physical_characterization": "Physical Characterization",
        "final_disposition": "Final Disposition",
        "fate_id": "Fate",
        "storage_condition_id": "Storage Condition",
        "storage_location_id": "Storage Location",
        "receipt_condition_id": "Receipt Condition",
        "container_id": "Container",
        "container_description": "Container Description",
        "comments": "Comments",
        "is_exclude_from_mss": "Excluded from MSS",
        "active": "Active",
        "hazardous_to_health": "Hazardous to Health",
        "seriously_harmful": "Seriously Harmful",
        "environmentally_hazardous": "Environmentally Hazardous",
        "corrosive": "Corrosive",
        "flammable": "Flammable",
        "gas_under_pressure": "Gas Under Pressure",
        "explosive": "Explosive",
        "oxidizing": "Oxidizing",
        "toxic": "Toxic",
        "radioactive": "Radioactive",
        "drug": "Drug",
        "drug_precursor": "Drug Precursor",
        "controlled_substance": "Controlled Substance",
    }

    name = Column(String(255), nullable=False, index=True)
    chemical_number = Column(String(32), nullable=False)
    #: Always assigned at creation — auto-generated if none is supplied, same
    #: guarantee Substance Tracker's own `barcode` column makes.
    barcode = Column(String(32), nullable=False)
    barcode_print_size = Column(
        Integer, nullable=False, default=100, server_default="100"
    )

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    department = Column(String(255), nullable=True)
    manufacturer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: In the model, commented out of the Odoo form. Column kept nullable for
    #: data parity; no UI reads or writes it (§6.4 of the port spec).
    client_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )

    batch_lot_number = Column(String(128), nullable=True)
    date_open_start = Column(Date, nullable=True)
    date_received = Column(Date, nullable=True)
    expiration_date = Column(Date, nullable=True)
    expiration_based_on = Column(String(128), nullable=True)

    amount_received = Column(Numeric(16, 4), nullable=True)
    amount_received_unit_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="SET NULL"),
        nullable=True,
    )
    chemical_and_container_weight = Column(Numeric(16, 4), nullable=True)
    chemical_and_container_weight_unit_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="SET NULL"),
        nullable=True,
    )
    chemical_concentration = Column(String(128), nullable=True)
    #: In the model, not on the Odoo form. Kept for data parity; no UI.
    test_article_concentration = Column(String(128), nullable=True)

    #: The balance the weighing was done on. FKs into the real equipment
    #: register in `maintenance` (`MtEquipment`) rather than a typed asset
    #: number — picked from equipment whose category's `usage_key ==
    #: "weighing"` (`GET /maintenance/equipment/options?usage=weighing`), the
    #: cross-module contract `maintenance/__init__.py` documents for exactly
    #: this field. `substance_tracker` now has the same field, on both its
    #: `Substance` and `SubstanceUsage` models.
    balance_used_equipment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment.id", ondelete="SET NULL"),
        nullable=True,
    )

    physical_characterization = Column(Text, nullable=True)
    final_disposition = Column(Date, nullable=True)

    fate_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chem_fate.id", ondelete="RESTRICT"),
        nullable=True,
    )
    storage_condition_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chem_storage_condition.id", ondelete="RESTRICT"),
        nullable=True,
    )
    #: Reuses Substance Tracker's shared reference-value table (domain
    #: `storage_location`) rather than duplicating it — the one lookup Odoo
    #: itself shares between the two modules.
    storage_location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_reference_value.id", ondelete="RESTRICT"),
        nullable=True,
    )
    receipt_condition_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chem_receipt_condition.id", ondelete="SET NULL"),
        nullable=True,
    )
    container_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chem_container.id", ondelete="SET NULL"),
        nullable=True,
    )
    container_description = Column(String(255), nullable=True)

    comments = Column(Text, nullable=True)

    #: On the Odoo form but `invisible="1"` there; kept for data parity.
    is_exclude_from_mss = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    version = Column(Integer, nullable=False, default=1, server_default="1")

    # Safety information — 13 flags, all default false, §2.2 of the port spec.
    hazardous_to_health = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    seriously_harmful = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    environmentally_hazardous = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    corrosive = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    flammable = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    gas_under_pressure = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    explosive = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    oxidizing = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    toxic = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    radioactive = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    drug = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    drug_precursor = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    controlled_substance = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    storage_options = relationship(
        "ChemicalStorageOptionLink",
        back_populates="chemical",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "chemical_number", name="uq_chem_chemical_number"
        ),
        UniqueConstraint("company_id", "barcode", name="uq_chem_chemical_barcode"),
        CheckConstraint(
            "amount_received IS NULL OR amount_received >= 0",
            name="ck_chem_chemical_amount_received_non_negative",
        ),
        CheckConstraint(
            "barcode_print_size BETWEEN 1 AND 100",
            name="ck_chem_chemical_print_size_range",
        ),
        CheckConstraint(
            "expiration_date IS NULL OR date_received IS NULL "
            "OR date_received <= expiration_date",
            name="ck_chem_chemical_received_before_expiry",
        ),
    )


register_chatter_model(Chemical, app_name="chem_inventory", title_field="name")


# ── Chemical number sequence ────────────────────────────────────────────────


class ChemNumberCounter(BaseModel):
    """A true per-company, per-day counter for `chemical_number`.

    Not the generic `sequences` module: that module's date-range reset is
    year-scoped only (`sequences/services.py::_find_or_create_date_range`
    always spans a full calendar year), and the Odoo format this ports
    (`C{YYMMDD} - {NN}`) needs the counter itself to restart at 01 every day,
    not every year. `services.py::_next_daily_counter` draws from this with
    `SELECT … FOR UPDATE`, the same row-lock idiom `sequences` uses for its
    own no-gap counters.
    """

    __tablename__ = "chem_number_counters"

    day = Column(Date, nullable=False)
    last_number = Column(Integer, nullable=False, default=0, server_default="0")

    __table_args__ = (
        UniqueConstraint("company_id", "day", name="uq_chem_number_counter_day"),
    )
