"""Maintenance & Equipment Register — ORM models.

Six tables (`mt_*`) plus a per-category asset-number counter and a
notification de-dupe log. See `maintenance_port_spec.md` §2 for the field-by-
field rationale; deviations from the Odoo source are called out inline.
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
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


class MaintenanceType(str, enum.Enum):
    corrective = "corrective"
    preventive = "preventive"


class KanbanState(str, enum.Enum):
    normal = "normal"
    blocked = "blocked"
    done = "done"


class MtStage(BaseModel):
    """A column requests move through (New Request / In Progress / Repaired /
    Scrap). `done=True` marks a terminal stage: a request lands `close_date`
    and `kanban_state` resets whenever it enters one."""

    __tablename__ = "mt_stages"

    name = Column(String(120), nullable=False)
    sequence = Column(Integer, nullable=False, default=20)
    fold = Column(Boolean, nullable=False, default=False)
    done = Column(Boolean, nullable=False, default=False)

    requests = relationship("MtRequest", back_populates="stage")


class MtEquipmentCategory(BaseModel):
    """Equipment grouping; also the asset-number namespace (`AS-{code_variable}-NNN`).

    Odoo allows `code_variable` to be empty, producing `AS-False-001` — this
    port makes it required and unique per company instead (spec §2.2).
    """

    __tablename__ = "mt_equipment_categories"

    name = Column(String(200), nullable=False)
    code_variable = Column(String(20), nullable=False)
    # Lets other modules (substance_tracker, chem_inventory, test_management)
    # select a category by role (e.g. "weighing") instead of matching on
    # `name`, which is free text and renameable.
    usage_key = Column(String(50), nullable=True, index=True)
    technician_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    note = Column(Text, nullable=True)
    color = Column(Integer, nullable=False, default=0)

    technician = relationship("User", foreign_keys=[technician_user_id])
    equipment = relationship("MtEquipment", back_populates="category")

    __table_args__ = (
        UniqueConstraint(
            "company_id", "code_variable", name="uq_mt_equipment_categories_code"
        ),
    )


class MtTeam(BaseModel):
    """A maintenance team. Dashboard counts (todo/scheduled/high-priority/
    blocked/unscheduled) are computed on read from open requests, not stored.
    """

    __tablename__ = "mt_teams"

    name = Column(String(200), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    color = Column(Integer, nullable=False, default=0)

    members = relationship(
        "MtTeamMember", back_populates="team", cascade="all, delete-orphan"
    )
    requests = relationship("MtRequest", back_populates="team")


class MtTeamMember(BaseModel):
    """`mt_teams` <-> `users` membership link."""

    __tablename__ = "mt_team_members"

    team_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_teams.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )

    team = relationship("MtTeam", back_populates="members")
    user = relationship("User")

    __table_args__ = (
        UniqueConstraint("team_id", "user_id", name="uq_mt_team_members_team_user"),
    )


class MtCategoryCounter(BaseModel):
    """Per-category asset-number counter, drawn with a row lock (see
    `services/equipment.py::_draw_category_counter`) — never reused, even
    after an equipment row is deleted or archived."""

    __tablename__ = "mt_category_counters"

    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment_categories.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    last_value = Column(Integer, nullable=False, default=0)


class MtEquipment(Chattered, BaseModel):
    """`maintenance.equipment` plus the `maintenance_asset_number` fields.

    `asset_number` is server-generated on create (never client-settable) and
    does not change when `category_id` changes later — only the explicit
    `reassign-asset-number` action issues a new one (spec §3.1).
    """

    __tablename__ = "mt_equipment"
    __chatter_model__ = "maintenance_equipment"
    __chatter_track__ = {
        "category_id": "Category",
        "owner_user_id": "Owner",
        "technician_user_id": "Technician",
        "active": "In Service",
    }

    name = Column(String(200), nullable=False)
    asset_number = Column(String(50), nullable=True)
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment_categories.id", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    technician_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    maintenance_team_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_teams.id", ondelete="SET NULL"),
        nullable=True,
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    partner_ref = Column(String(120), nullable=True)
    location = Column(String(200), nullable=True)
    model = Column(String(120), nullable=True)
    serial_no = Column(String(120), nullable=True)
    effective_date = Column(Date, nullable=False)
    assign_date = Column(Date, nullable=True)
    scrap_date = Column(Date, nullable=True)
    warranty_date = Column(Date, nullable=True)
    cost = Column(Numeric(14, 2), nullable=True)
    period = Column(Integer, nullable=False, default=0)
    maintenance_duration = Column(Numeric(8, 2), nullable=True)
    date_of_calibration = Column(Date, nullable=True)
    use_in_pharmacy = Column(Boolean, nullable=False, default=False)
    note = Column(Text, nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    color = Column(Integer, nullable=False, default=0)
    # Derived by services/equipment.py::recompute_next_action_date whenever an
    # input (calibration date, period, effective date) or a preventive
    # request's dates/stage changes. Stored so list/filter/sort don't need a
    # correlated subquery per row.
    next_action_date = Column(Date, nullable=True)

    category = relationship("MtEquipmentCategory", back_populates="equipment")
    owner = relationship("User", foreign_keys=[owner_user_id])
    technician = relationship("User", foreign_keys=[technician_user_id])
    team = relationship("MtTeam")
    partner = relationship("Partner")
    requests = relationship("MtRequest", back_populates="equipment")

    __table_args__ = (
        Index(
            "uq_mt_equipment_asset_number",
            "company_id",
            "asset_number",
            unique=True,
            postgresql_where=text("asset_number IS NOT NULL"),
        ),
        Index(
            "uq_mt_equipment_serial_no",
            "company_id",
            "serial_no",
            unique=True,
            postgresql_where=text("serial_no IS NOT NULL"),
        ),
    )


register_chatter_model(MtEquipment, app_name="maintenance", title_field="name")


class MtRequest(Chattered, BaseModel):
    """`maintenance.request` — a corrective or preventive ticket against one
    piece of equipment."""

    __tablename__ = "mt_requests"
    __chatter_model__ = "maintenance_request"
    __chatter_track__ = {
        "stage_id": "Stage",
        "user_id": "Technician",
        "archive": "Cancelled",
    }

    name = Column(String(255), nullable=False)
    equipment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Kept in sync with equipment.category_id (spec §2.5) so filtering/grouping
    # by category doesn't need a join to the equipment table.
    category_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    maintenance_type = Column(
        Enum(MaintenanceType, name="mt_maintenance_type_enum", native_enum=True),
        nullable=False,
        default=MaintenanceType.corrective,
    )
    stage_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_stages.id", ondelete="RESTRICT"),
        nullable=False,
    )
    kanban_state = Column(
        Enum(KanbanState, name="mt_kanban_state_enum", native_enum=True),
        nullable=False,
        default=KanbanState.normal,
    )
    priority = Column(Integer, nullable=False, default=2)
    request_date = Column(Date, nullable=False)
    schedule_date = Column(DateTime(timezone=True), nullable=True)
    close_date = Column(Date, nullable=True)
    duration = Column(Numeric(8, 2), nullable=True)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    owner_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    maintenance_team_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_teams.id", ondelete="RESTRICT"),
        nullable=False,
    )
    description = Column(Text, nullable=True)
    archive = Column(Boolean, nullable=False, default=False)
    email_cc = Column(String(255), nullable=True)
    # Reminder for `schedule_date`, attached via calendar's polymorphic
    # res_model/res_id hook (create_event_for_record) — stored here as a
    # convenience pointer, same shape facility uses for its own tasks.
    calendar_event_id = Column(
        UUID(as_uuid=True),
        ForeignKey("calendar_events.id", ondelete="SET NULL"),
        nullable=True,
    )

    equipment = relationship("MtEquipment", back_populates="requests")
    category = relationship("MtEquipmentCategory")
    stage = relationship("MtStage", back_populates="requests")
    team = relationship("MtTeam", back_populates="requests")
    technician = relationship("User", foreign_keys=[user_id])
    owner = relationship("User", foreign_keys=[owner_user_id])

    __table_args__ = (
        CheckConstraint(
            "priority >= 0 AND priority <= 3", name="ck_mt_requests_priority"
        ),
    )


register_chatter_model(MtRequest, app_name="maintenance", title_field="name")


class MtNotificationLog(BaseModel):
    """De-dupes due-date / overdue notices so a retry of the daily job never
    sends the same notice twice (spec §3.3)."""

    __tablename__ = "mt_notification_log"

    equipment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("mt_equipment.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind = Column(String(20), nullable=False)  # "due" | "overdue"
    threshold_days = Column(
        Integer, nullable=True
    )  # null for the weekly overdue notice
    due_date = Column(Date, nullable=False)
    sent_on = Column(Date, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "equipment_id",
            "kind",
            "threshold_days",
            "due_date",
            name="uq_mt_notification_log_dedupe",
        ),
    )


class MtSettings(BaseModel):
    """One row per company: due-date notification thresholds. Optional — a
    company with no row gets `DEFAULT_NOTIFICATION_THRESHOLDS` (spec §3.3)."""

    __tablename__ = "mt_settings"

    notification_thresholds = Column(String(100), nullable=True)

    __table_args__ = (UniqueConstraint("company_id", name="uq_mt_settings_company"),)
