"""merge crm and login otp heads

b7d2e4f6a1c3 (CRM opportunities, from develop) and f4a7c2e9d1b3 (email OTP
login challenges, feature/facility) both descend from c3e8a1f5b2d6 and were
written independently, leaving two heads. f4a7c2e9d1b3 is already pushed, so it can't
be re-parented without stranding a database that recorded it; this joins them
instead. No schema change.

Revision ID: 3915577ff612
Revises: b7d2e4f6a1c3, f4a7c2e9d1b3
Create Date: 2026-10-13

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "3915577ff612"
down_revision: str | Sequence[str] | None = ("b7d2e4f6a1c3", "f4a7c2e9d1b3")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
