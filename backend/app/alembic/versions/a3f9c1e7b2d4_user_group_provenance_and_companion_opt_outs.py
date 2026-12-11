"""user_groups.granted_via + companion_group_opt_outs

Revision ID: a3f9c1e7b2d4
Revises: 7dc37d95d94f
Create Date: 2026-11-03 12:00:00.000000

Companion groups (a module's COMPANION_GROUPS in its permissions.py): the
read-only groups a user gets with any grant that opens the module, so one
grant opens the whole module instead of 403-ing on the first sibling sub-app.

- ``user_groups.granted_via`` records who put a membership row there: NULL
  for an administrator, ``default`` for a platform default group,
  ``companion:<module>`` for a companion. The sync only adds and removes the
  last kind. Rows of the groups flagged ``is_default`` are marked here;
  everything else stays NULL (an administrator's own grant).
- ``companion_group_opt_outs``: an administrator took a companion off a user
  in Settings → Users, and the sync must not put it back.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a3f9c1e7b2d4'
down_revision: Union[str, Sequence[str], None] = '7dc37d95d94f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'user_groups', sa.Column('granted_via', sa.String(length=64), nullable=True)
    )
    op.execute(
        """
        UPDATE user_groups ug
        SET granted_via = 'default'
        FROM security_groups sg
        WHERE sg.id = ug.group_id
          AND sg.is_default
          AND ug.granted_via IS NULL
        """
    )

    # Same shape as user_groups (migration f2f7fed25ca7): the membership pair
    # plus the BaseModel columns, and a real uniqueness on the pair.
    op.create_table(
        'companion_group_opt_outs',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('group_id', sa.UUID(), nullable=False),
        sa.Column('removed_by_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=True,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=True,
        ),
        sa.Column('company_id', sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(
            ['group_id'], ['security_groups.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(['removed_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', 'group_id', 'id'),
        sa.UniqueConstraint(
            'user_id', 'group_id', name='uq_companion_opt_out_user_group'
        ),
    )
    op.create_index(
        op.f('ix_companion_group_opt_outs_id'),
        'companion_group_opt_outs',
        ['id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_companion_group_opt_outs_company_id'),
        'companion_group_opt_outs',
        ['company_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f('ix_companion_group_opt_outs_company_id'),
        table_name='companion_group_opt_outs',
    )
    op.drop_index(
        op.f('ix_companion_group_opt_outs_id'), table_name='companion_group_opt_outs'
    )
    op.drop_table('companion_group_opt_outs')
    # Companion rows exist only because of this revision; without the column
    # they would look like an administrator's own grants, so take them out.
    op.execute("DELETE FROM user_groups WHERE granted_via LIKE 'companion:%'")
    op.drop_column('user_groups', 'granted_via')
