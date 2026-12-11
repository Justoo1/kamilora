"""drop sr_audit_event: the study history moves to Chatter

Study Radar kept its own append-only audit table with a SHA-256 hash chain and a
BEFORE UPDATE OR DELETE trigger. That is replaced by Chatter, the platform's
record-history infrastructure, which every other module already uses: a study's
history is now a thread on ``chatter_messages`` keyed by
``(res_model='sr_study', res_id=<study id>)``, and a substance's by
``('st_substance', <substance id>)``.

The existing rows are **migrated, not discarded.** Deleting a GLP module's
history because its storage changed would be the one genuinely unrecoverable
step in this change, and the rows carry actor, timestamp, field, before, after
and reason -- everything a note needs. Each becomes an internal ``note``
authored by the original actor, so the threads open with the history already in
them rather than starting blank on the day of the deploy.

Downgrade recreates the table, its trigger and its enum, but cannot restore the
rows: their hash chain is computed from a row order this migration does not
preserve, and a chain that does not verify would be worse than an empty table.

Revision ID: 8d41e07b93a2
Revises: 7664cac3447f
Create Date: 2026-09-18
"""

import sqlalchemy as sa
from alembic import op

revision = "8d41e07b93a2"
down_revision = "7664cac3447f"
branch_labels = None
depends_on = None


#: Which audit entity types belonged to which thread. Everything that hung off a
#: study is folded onto the study's own thread -- that is where the services now
#: write, and where the Activity tab reads. Rows for configuration tables
#: (templates, PPS programmes, report runs) have no thread to belong to and are
#: not carried over; the records themselves still exist and are unchanged.
STUDY_ENTITIES = (
    "sr_study",
    "sr_study_design",
    "sr_study_schedule",
    "sr_study_financials",
)

MIGRATE_SQL = """
INSERT INTO chatter_messages (
    id, company_id, res_model, res_id, author_id,
    message_type, body, is_internal, created_at, updated_at
)
SELECT
    gen_random_uuid(),
    e.company_id,
    'sr_study',
    e.entity_id,
    e.actor_id,
    'note',
    CASE
        WHEN e.event_type = 'creation' THEN
            'Created.' || COALESCE(' ' || e.new_value, '')
        WHEN e.event_type = 'deletion' THEN
            'Deleted.' || COALESCE(' ' || e.old_value, '')
        WHEN e.field_name IS NOT NULL THEN
            e.field_name || ': ' || COALESCE(e.old_value, '—')
                         || ' → '  || COALESCE(e.new_value, '—')
        ELSE e.event_type::text
    END
    || COALESCE(chr(10) || 'Reason: ' || e.reason, '')
    || chr(10) || '(migrated from the audit trail)',
    true,
    e.occurred_at,
    e.occurred_at
FROM sr_audit_event e
WHERE e.entity_type = ANY(:entities)
ORDER BY e.company_id, e.chain_index
"""

DROP_TRIGGER_SQL = """
DROP TRIGGER IF EXISTS sr_audit_event_no_update_or_delete ON sr_audit_event;
DROP FUNCTION IF EXISTS sr_audit_event_immutable();
"""

CREATE_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION sr_audit_event_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION
        'sr_audit_event is append-only: % on audit event % was refused',
        TG_OP, OLD.id
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS sr_audit_event_no_update_or_delete ON sr_audit_event;

CREATE TRIGGER sr_audit_event_no_update_or_delete
    BEFORE UPDATE OR DELETE ON sr_audit_event
    FOR EACH ROW EXECUTE FUNCTION sr_audit_event_immutable();
"""


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "sr_audit_event" not in inspector.get_table_names():
        return

    # Carry the history across before anything is dropped.
    bind.execute(sa.text(MIGRATE_SQL), {"entities": list(STUDY_ENTITIES)})

    # The trigger refuses DELETE on the rows, but not DROP TABLE. Removed first
    # regardless, so the function does not outlive the table it guards.
    op.execute(DROP_TRIGGER_SQL)
    op.drop_table("sr_audit_event")
    sa.Enum(name="sr_audit_event_type_enum").drop(bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    event_type = sa.Enum(
        "creation",
        "field_change",
        "transition",
        "signature",
        "bulk_operation",
        "deletion",
        name="sr_audit_event_type_enum",
    )
    event_type.create(bind, checkfirst=True)

    op.create_table(
        "sr_audit_event",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "company_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("chain_index", sa.BigInteger(), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("actor_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column(
            "entity_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=False
        ),
        sa.Column("event_type", event_type, nullable=False),
        sa.Column("field_name", sa.String(length=128), nullable=True),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("batch_id", sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("prev_hash", sa.String(length=64), nullable=True),
        sa.Column("hash", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "chain_index", name="uq_sr_audit_event_chain_index"
        ),
    )
    op.create_index("ix_sr_audit_event_id", "sr_audit_event", ["id"])
    op.create_index("ix_sr_audit_event_company_id", "sr_audit_event", ["company_id"])
    op.create_index(
        "ix_sr_audit_event_entity",
        "sr_audit_event",
        ["entity_type", "entity_id", "chain_index"],
    )
    op.create_index(
        "ix_sr_audit_event_company_chain",
        "sr_audit_event",
        ["company_id", "chain_index"],
    )
    op.create_index("ix_sr_audit_event_batch", "sr_audit_event", ["batch_id"])
    op.execute(CREATE_TRIGGER_SQL)
