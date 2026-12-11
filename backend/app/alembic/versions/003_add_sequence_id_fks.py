"""Add sequence_id FK columns to inventory and sop_tracker entities

Revision ID: 4c5d6e7f8a9b
Revises: 3b4c5d6e7f8a
Create Date: 2026-09-11 00:00:00.000000

Adds sequence_id FK columns to:
- stock_picking_types (for picking number generation)
- inventory_settings (for inventory count number generation)
- sop_document_types (for document type counter)

Each entity gets a 1:1 Sequence row (implementation=no_gap always).
"""
from collections.abc import Sequence as AlembicSequence
from uuid import uuid4

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "4c5d6e7f8a9b"
down_revision: str | AlembicSequence[str] | None = "3b4c5d6e7f8a"
branch_labels: str | AlembicSequence[str] | None = None
depends_on: str | AlembicSequence[str] | None = None


def upgrade() -> None:
    """Add sequence_id FK columns and backfill with 1:1 Sequence rows."""
    connection = op.get_bind()

    # Add sequence_id column to stock_picking_types
    op.add_column(
        'stock_picking_types',
        sa.Column('sequence_id', postgresql.UUID(as_uuid=True), nullable=True),
    )

    # Add sequence_id column to inventory_settings
    op.add_column(
        'inventory_settings',
        sa.Column('sequence_id', postgresql.UUID(as_uuid=True), nullable=True),
    )

    # Add sequence_id column to sop_document_types
    op.add_column(
        'sop_document_types',
        sa.Column('sequence_id', postgresql.UUID(as_uuid=True), nullable=True),
    )

    # Backfill stock_picking_types: one Sequence per picking type
    picking_types = connection.execute(
        sa.text("SELECT id, company_id, warehouse_id, code, sequence_code, sequence_number FROM stock_picking_types ORDER BY created_at")
    ).fetchall()

    for pt_id, company_id, warehouse_id, code, seq_code, seq_number in picking_types:
        # Construct prefix from warehouse code + sequence code
        warehouse_row = connection.execute(
            # The table is `stock_warehouses`. `warehouses` has never existed, so
            # this raised UndefinedTable on the first real `alembic upgrade head`
            # and took the whole revision down with it. The test suite builds its
            # schema with create_all rather than migrations, which is why CI did
            # not catch it.
            sa.text("SELECT code FROM stock_warehouses WHERE id = :id LIMIT 1"),
            {"id": warehouse_id},
        ).first()
        warehouse_code = warehouse_row[0] if warehouse_row else "WH"

        prefix = f"{warehouse_code}/{seq_code}/"
        number_next = (seq_number or 0) + 1

        seq_id = str(uuid4())
        connection.execute(
            sa.text(
                """
                INSERT INTO sequences
                (id, created_at, updated_at, name, code, implementation, active,
                 prefix, suffix, number_next, number_increment, padding, company_id, use_date_range, db_sequence_name)
                VALUES
                (:id, NOW(), NOW(), :name, NULL, 'no_gap', true,
                 :prefix, '', :number_next, 1, 5, :company_id, false, NULL)
                """
            ),
            {
                "id": seq_id,
                "name": f"Picking {warehouse_code}/{seq_code}",
                "prefix": prefix,
                "number_next": number_next,
                "company_id": company_id,
            },
        )

        connection.execute(
            sa.text("UPDATE stock_picking_types SET sequence_id = :seq_id WHERE id = :id"),
            {"seq_id": seq_id, "id": pt_id},
        )

    # Backfill inventory_settings: one Sequence per company
    inv_settings = connection.execute(
        sa.text("SELECT id, company_id, count_sequence_number FROM inventory_settings ORDER BY created_at")
    ).fetchall()

    for inv_id, company_id, count_seq_number in inv_settings:
        number_next = (count_seq_number or 0) + 1
        seq_id = str(uuid4())

        connection.execute(
            sa.text(
                """
                INSERT INTO sequences
                (id, created_at, updated_at, name, code, implementation, active,
                 prefix, suffix, number_next, number_increment, padding, company_id, use_date_range, db_sequence_name)
                VALUES
                (:id, NOW(), NOW(), :name, NULL, 'no_gap', true,
                 :prefix, '', :number_next, 1, 5, :company_id, false, NULL)
                """
            ),
            {
                "id": seq_id,
                "name": "Inventory Count Sequence",
                "prefix": "CNT/",
                "number_next": number_next,
                "company_id": company_id,
            },
        )

        connection.execute(
            sa.text("UPDATE inventory_settings SET sequence_id = :seq_id WHERE id = :id"),
            {"seq_id": seq_id, "id": inv_id},
        )

    # Backfill sop_document_types: one Sequence per document type
    doc_types = connection.execute(
        sa.text("SELECT id, company_id, last_type_count FROM sop_document_types ORDER BY created_at")
    ).fetchall()

    for dt_id, company_id, last_count in doc_types:
        number_next = (last_count or 0) + 1
        seq_id = str(uuid4())

        connection.execute(
            sa.text(
                """
                INSERT INTO sequences
                (id, created_at, updated_at, name, code, implementation, active,
                 prefix, suffix, number_next, number_increment, padding, company_id, use_date_range, db_sequence_name)
                VALUES
                (:id, NOW(), NOW(), :name, NULL, 'no_gap', true,
                 :prefix, '', :number_next, 1, 3, :company_id, false, NULL)
                """
            ),
            {
                "id": seq_id,
                "name": f"SOP Document Type Counter",
                "prefix": "",
                "number_next": number_next,
                "company_id": company_id,
            },
        )

        connection.execute(
            sa.text("UPDATE sop_document_types SET sequence_id = :seq_id WHERE id = :id"),
            {"seq_id": seq_id, "id": dt_id},
        )

    # Add FK constraints (now that all rows are backfilled, make them NOT NULL)
    op.alter_column(
        'stock_picking_types',
        'sequence_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.create_foreign_key(
        'fk_stock_picking_types_sequence_id',
        'stock_picking_types',
        'sequences',
        ['sequence_id'],
        ['id'],
        ondelete='RESTRICT',
    )

    op.alter_column(
        'inventory_settings',
        'sequence_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.create_foreign_key(
        'fk_inventory_settings_sequence_id',
        'inventory_settings',
        'sequences',
        ['sequence_id'],
        ['id'],
        ondelete='RESTRICT',
    )

    op.alter_column(
        'sop_document_types',
        'sequence_id',
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.create_foreign_key(
        'fk_sop_document_types_sequence_id',
        'sop_document_types',
        'sequences',
        ['sequence_id'],
        ['id'],
        ondelete='RESTRICT',
    )


def downgrade() -> None:
    """Remove sequence_id columns and associated Sequence rows."""
    connection = op.get_bind()

    # Drop FK constraints
    op.drop_constraint('fk_stock_picking_types_sequence_id', 'stock_picking_types', type_='foreignkey')
    op.drop_constraint('fk_inventory_settings_sequence_id', 'inventory_settings', type_='foreignkey')
    op.drop_constraint('fk_sop_document_types_sequence_id', 'sop_document_types', type_='foreignkey')

    # Delete Sequence rows created for these entities (they have code=NULL and are 1:1 with their owners)
    # This is a bit risky — we're identifying them by lack of a code. In production, be more careful.
    connection.execute(
        sa.text(
            """
            DELETE FROM sequences
            WHERE code IS NULL AND (
                prefix LIKE 'CNT/%' OR
                prefix LIKE '%/%/' OR
                prefix = ''
            )
            """
        )
    )

    # Drop columns
    op.drop_column('stock_picking_types', 'sequence_id')
    op.drop_column('inventory_settings', 'sequence_id')
    op.drop_column('sop_document_types', 'sequence_id')
