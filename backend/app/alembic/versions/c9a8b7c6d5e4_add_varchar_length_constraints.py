"""add varchar length constraints to company and user_profiles

Revision ID: c9a8b7c6d5e4
Revises: b98835d09f94
Create Date: 2026-04-14 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9a8b7c6d5e4"
down_revision: Union[str, Sequence[str], None] = "b98835d09f94"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add VARCHAR(N) length constraints to prevent oversized string inputs."""
    # ── companies ────────────────────────────────────────────────────────────
    op.alter_column("companies", "company_name", type_=sa.String(200), existing_nullable=False)
    op.alter_column("companies", "tagline", type_=sa.String(500), existing_nullable=True)
    op.alter_column("companies", "website", type_=sa.String(2048), existing_nullable=True)
    op.alter_column("companies", "email", type_=sa.String(254), existing_nullable=True)
    op.alter_column("companies", "phone", type_=sa.String(32), existing_nullable=True)
    op.alter_column("companies", "fax", type_=sa.String(32), existing_nullable=True)
    op.alter_column("companies", "address_line1", type_=sa.String(255), existing_nullable=True)
    op.alter_column("companies", "city", type_=sa.String(100), existing_nullable=True)
    op.alter_column("companies", "state", type_=sa.String(100), existing_nullable=True)
    op.alter_column("companies", "postal_code", type_=sa.String(20), existing_nullable=True)
    op.alter_column("companies", "country", type_=sa.String(100), existing_nullable=True)
    op.alter_column("companies", "default_currency", type_=sa.String(3), existing_nullable=True)
    op.alter_column("companies", "fiscal_year_end", type_=sa.String(20), existing_nullable=True)
    op.alter_column("companies", "tax_id", type_=sa.String(64), existing_nullable=True)
    op.alter_column("companies", "registration_number", type_=sa.String(64), existing_nullable=True)
    op.alter_column("companies", "logo", type_=sa.String(2048), existing_nullable=True)
    op.alter_column("companies", "favicon", type_=sa.String(2048), existing_nullable=True)
    op.alter_column("companies", "primary_color", type_=sa.String(20), existing_nullable=True)
    op.alter_column("companies", "secondary_color", type_=sa.String(20), existing_nullable=True)
    op.alter_column("companies", "accent_color", type_=sa.String(20), existing_nullable=True)

    # ── user_profiles ────────────────────────────────────────────────────────
    op.alter_column("user_profiles", "full_name", type_=sa.String(200), existing_nullable=True)
    op.alter_column("user_profiles", "picture", type_=sa.String(2048), existing_nullable=True)


def downgrade() -> None:
    """Remove VARCHAR(N) constraints (revert to unbounded VARCHAR)."""
    # ── user_profiles ────────────────────────────────────────────────────────
    op.alter_column("user_profiles", "picture", type_=sa.String(), existing_nullable=True)
    op.alter_column("user_profiles", "full_name", type_=sa.String(), existing_nullable=True)

    # ── companies ────────────────────────────────────────────────────────────
    op.alter_column("companies", "accent_color", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "secondary_color", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "primary_color", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "favicon", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "logo", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "registration_number", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "tax_id", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "fiscal_year_end", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "default_currency", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "country", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "postal_code", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "state", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "city", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "address_line1", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "fax", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "phone", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "email", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "website", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "tagline", type_=sa.String(), existing_nullable=True)
    op.alter_column("companies", "company_name", type_=sa.String(), existing_nullable=False)
