"""add deviation tracker signature image

Revision ID: 7de921191f80
Revises: be5ab87c4eaa
Create Date: 2026-10-06 00:00:00.000000

Adds a drawn/typed signature image capture (base64 PNG) to
``dvt_signature``, captured alongside password re-auth at signing time —
deliberately outside the tamper-evident hash chain (content_hash/prev_hash/
hash are untouched), same tier as ip_address/user_agent. See
``core/esignature.py::sign()``'s ``signature_image_base64`` kwarg.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '7de921191f80'
down_revision: Union[str, Sequence[str], None] = 'be5ab87c4eaa'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'dvt_signature', sa.Column('signature_image_base64', sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('dvt_signature', 'signature_image_base64')
