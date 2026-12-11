"""document management — a template's record and variable mapping

Revision ID: fc24a53ed1c6
Revises: 7ba9a21c19db
Create Date: 2026-10-16

Nii, 2026-10-16: after the model, the template form picks an actual record
of it, and a file whose variables do not match is mapped field by field
before it is saved. `tag_map` keeps the mapping ({tag: key}, or "" to print
nothing); `sample_record_id` keeps the record (a study or a deviation, so no
foreign key). Existing templates get an empty map and no record.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "fc24a53ed1c6"
down_revision: str | Sequence[str] | None = "7ba9a21c19db"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "dm_templates",
        sa.Column(
            "tag_map",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "dm_templates",
        sa.Column("sample_record_id", postgresql.UUID(as_uuid=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("dm_templates", "sample_record_id")
    op.drop_column("dm_templates", "tag_map")
