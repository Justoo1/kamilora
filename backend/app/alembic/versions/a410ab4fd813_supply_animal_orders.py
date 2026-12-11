"""supply: animal orders raised in Kamilora; the Odoo import's tables dropped (2026-10-11)

Nii, 2026-10-11: "i would want animal orders to be creatable in Kamilora, the way
Odoo did it" and "we are not going to import requests and animal orders from
odoo". So:

* ``so_animal_orders`` is the live table: study, director, species, strain
  (Study Radar's lists), counts and characteristics, dates, the Animal
  Orderer's request number / room (a Facility room) / scheduled arrival, and
  the item request behind it. Its status is read from that request, never
  stored.
* ``so_animal_order_history`` (Odoo's orders as read-only text) and
  ``so_odoo_import_map`` were written only by the import, which is removed.
  Neither was ever filled outside a dry run.

Revision ID: a410ab4fd813
Revises: 80fc2bbd55e4
Create Date: 2026-10-11
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a410ab4fd813"
down_revision = "80fc2bbd55e4"
branch_labels = None
depends_on = None


def _uuid_fk(name, target, ondelete, nullable=True):
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
    )


def _timestamps():
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "so_animal_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _uuid_fk("company_id", "companies.id", "SET NULL"),
        _uuid_fk("study_id", "sr_study.id", "RESTRICT", nullable=False),
        _uuid_fk("study_director_id", "users.id", "SET NULL"),
        _uuid_fk("species_id", "sr_reference_value.id", "RESTRICT", nullable=False),
        _uuid_fk("strain_id", "sr_species_strain.id", "RESTRICT", nullable=False),
        sa.Column("male_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("female_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "male_characteristics",
            postgresql.ARRAY(sa.String(100)),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "female_characteristics",
            postgresql.ARRAY(sa.String(100)),
            nullable=False,
            server_default="{}",
        ),
        _uuid_fk("duration_id", "sr_reference_value.id", "SET NULL"),
        sa.Column("date_needed", sa.Date(), nullable=False),
        sa.Column("date_release", sa.Date(), nullable=True),
        sa.Column("date_study_start", sa.Date(), nullable=True),
        sa.Column("request_number", sa.String(64), nullable=True),
        _uuid_fk("room_id", "facility_rooms.id", "SET NULL"),
        sa.Column("date_scheduled_arrival", sa.Date(), nullable=True),
        _uuid_fk("item_request_id", "so_item_requests.id", "SET NULL"),
        _uuid_fk("created_by_id", "users.id", "SET NULL"),
        *_timestamps(),
        sa.CheckConstraint(
            "male_count >= 0 AND female_count >= 0", name="ck_so_animal_orders_counts"
        ),
        sa.CheckConstraint(
            "male_count + female_count > 0", name="ck_so_animal_orders_some_animals"
        ),
    )
    op.create_index("ix_so_animal_orders_id", "so_animal_orders", ["id"])
    op.create_index("ix_so_animal_orders_company_id", "so_animal_orders", ["company_id"])
    op.create_index(
        "ix_so_animal_orders_company_needed",
        "so_animal_orders",
        ["company_id", "date_needed"],
    )
    op.create_index("ix_so_animal_orders_study_id", "so_animal_orders", ["study_id"])
    op.create_index("ix_so_animal_orders_strain_id", "so_animal_orders", ["strain_id"])
    op.create_index(
        "uq_so_animal_orders_item_request",
        "so_animal_orders",
        ["item_request_id"],
        unique=True,
    )

    op.drop_table("so_animal_order_history")
    op.drop_table("so_odoo_import_map")


def downgrade() -> None:
    """Recreates the import's two tables empty, as they were before any import."""
    op.create_table(
        "so_odoo_import_map",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _uuid_fk("company_id", "companies.id", "CASCADE", nullable=False),
        sa.Column("odoo_model", sa.String(64), nullable=False),
        sa.Column("odoo_id", sa.String(32), nullable=False),
        sa.Column("local_table", sa.String(64), nullable=False),
        sa.Column("local_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        *_timestamps(),
        sa.UniqueConstraint(
            "company_id", "odoo_model", "odoo_id", name="uq_so_odoo_import_map_source"
        ),
    )
    op.create_index("ix_so_odoo_import_map_id", "so_odoo_import_map", ["id"])
    op.create_index(
        "ix_so_odoo_import_map_company_id", "so_odoo_import_map", ["company_id"]
    )
    op.create_index("ix_so_odoo_import_map_local_id", "so_odoo_import_map", ["local_id"])
    op.create_index(
        "ix_so_odoo_import_map_target", "so_odoo_import_map", ["local_table", "local_id"]
    )

    op.create_table(
        "so_animal_order_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _uuid_fk("company_id", "companies.id", "SET NULL"),
        sa.Column("odoo_name", sa.String(64), nullable=True),
        _uuid_fk("study_id", "sr_study.id", "SET NULL"),
        sa.Column("study_number", sa.String(32), nullable=True),
        sa.Column("study_director_name", sa.String(255), nullable=True),
        sa.Column("species", sa.String(100), nullable=True),
        sa.Column("strain", sa.String(100), nullable=True),
        sa.Column(
            "is_glp", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("male_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("female_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("male_characteristics", sa.Text(), nullable=True),
        sa.Column("female_characteristics", sa.Text(), nullable=True),
        sa.Column("duration", sa.String(100), nullable=True),
        sa.Column("date_needed", sa.Date(), nullable=True),
        sa.Column("date_release", sa.Date(), nullable=True),
        sa.Column("date_study_start", sa.Date(), nullable=True),
        sa.Column("request_number", sa.String(64), nullable=True),
        sa.Column("room", sa.String(100), nullable=True),
        sa.Column("date_scheduled_arrival", sa.Date(), nullable=True),
        sa.Column("state", sa.String(32), nullable=True),
        sa.Column("status_label", sa.String(64), nullable=True),
        _uuid_fk("item_request_id", "so_item_requests.id", "SET NULL"),
        sa.Column("ordered_by_name", sa.String(255), nullable=True),
        sa.Column("odoo_created_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_so_animal_order_history_id", "so_animal_order_history", ["id"])
    op.create_index(
        "ix_so_animal_order_history_company_id",
        "so_animal_order_history",
        ["company_id"],
    )
    op.create_index(
        "ix_so_animal_order_history_company",
        "so_animal_order_history",
        ["company_id", "date_needed"],
    )
    op.create_index(
        "ix_so_animal_order_history_study_id", "so_animal_order_history", ["study_id"]
    )

    op.drop_table("so_animal_orders")
