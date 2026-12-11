"""synapse calls: who is on a call, for group calls of up to ten (owner, 2026-12-02)

Revision ID: d2a4c6e8f0b1
Revises: c9e7f2a4d5b1
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d2a4c6e8f0b1"
down_revision: str | Sequence[str] | None = "c9e7f2a4d5b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "vc_participants",
        sa.Column("id", UUID, primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column(
            "company_id",
            UUID,
            sa.ForeignKey("companies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "call_id",
            UUID,
            sa.ForeignKey("vc_calls.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="ringing"),
        sa.Column(
            "invited_by_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("rung_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("call_id", "user_id", name="uq_vc_participant"),
    )
    for col in ("id", "company_id", "call_id", "user_id"):
        op.create_index(f"ix_vc_participants_{col}", "vc_participants", [col])
    # Calls from before group calls: their two people, as they ended.
    op.execute("""
        INSERT INTO vc_participants (id, created_at, updated_at, company_id, call_id, user_id, status,
                                     rung_at, joined_at, left_at)
        SELECT gen_random_uuid(), c.created_at, c.updated_at, c.company_id, c.id, c.caller_id, 'left',
               c.created_at, c.created_at, c.ended_at FROM vc_calls c
        UNION ALL
        SELECT gen_random_uuid(), c.created_at, c.updated_at, c.company_id, c.id, c.callee_id,
               CASE WHEN c.answered_at IS NOT NULL THEN 'left' WHEN c.status = 'declined' THEN 'declined'
                    ELSE 'missed' END,
               c.created_at, c.answered_at, c.ended_at FROM vc_calls c
    """)
    op.execute(
        "UPDATE vc_calls SET status = 'failed', ended_at = now() WHERE status IN ('ringing', 'answered')"
    )


def downgrade() -> None:
    op.drop_table("vc_participants")
