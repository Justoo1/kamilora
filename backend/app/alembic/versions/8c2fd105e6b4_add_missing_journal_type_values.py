"""add the journal types the model already declares (NAP-140)

``JournalType`` has carried ``misc`` and ``credit_card`` for some time, but the
Postgres enum was only ever created with sales/purchase/cash/bank. Nothing had
inserted either value, so the drift sat unnoticed: the test database is built
with ``create_all`` from the models, which produces the complete enum, while the
real one is built by migrations, which never added them.

NAP-140's Stock journal is typed ``misc`` and is the first thing to actually
write one, which is what surfaced this. Without it the accounting seed fails
with ``invalid input value for enum journal_type_enum`` and the whole company's
seed is rolled back.

``credit_card`` is added alongside it — not needed here, but leaving one of the
two behind would just leave the same trap set for whoever uses it next.

Revision ID: 8c2fd105e6b4
Revises: 6b1e9c47af30
Create Date: 2026-08-08 13:55:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8c2fd105e6b4"
down_revision: str | Sequence[str] | None = "6b1e9c47af30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_MISSING = ("misc", "credit_card")


def upgrade() -> None:
    """Upgrade schema."""
    # ALTER TYPE ... ADD VALUE cannot be used in the same transaction that adds
    # it, so this runs outside Alembic's transaction. IF NOT EXISTS keeps it
    # idempotent for any database that already has the labels — a fresh one
    # created from the models does.
    with op.get_context().autocommit_block():
        for value in _MISSING:
            op.execute(f"ALTER TYPE journal_type_enum ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Downgrade schema.

    Deliberately a no-op. Postgres cannot drop a value from an enum, and the
    only faithful alternative — rebuild the type without them — would fail
    against any database that has since used one, taking real journals with it.
    Leaving two unused labels behind is harmless; losing a journal is not.
    """
