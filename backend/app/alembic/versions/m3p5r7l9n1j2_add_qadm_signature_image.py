"""add qadm signature image

Revision ID: m3p5r7l9n1j2
Revises: 1ced3624941a
Create Date: 2026-10-19 00:00:00.000000

Adds a drawn/typed signature image (base64 PNG) to ``qadm_signature``,
required on audit completion and document format completion and captured
alongside password re-auth — deliberately outside the tamper-evident hash
chain (content_hash/prev_hash/hash are untouched), same tier as
ip_address/user_agent. Same column deviation_tracker added to
``dvt_signature`` in 7de921191f80.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'm3p5r7l9n1j2'
down_revision: Union[str, Sequence[str], None] = '1ced3624941a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'qadm_signature', sa.Column('signature_image_base64', sa.Text(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('qadm_signature', 'signature_image_base64')
