"""supply: roles match Odoo's four groups (2026-10-10)

The original port shipped Supply Admin / Manager / Approver / Buyer / User. Odoo 14 had
four groups, and the staff know them by name: Supply Ordering User, Approver,
Manager and Animal Orderer. Boot-sync creates the four from APP_PERMISSIONS
and never deletes the old five, so this moves every member across and drops
the old groups.

Nobody loses a right they held, and nobody gains approval:

* Supply User     -> Supply Ordering User
* Supply Approver -> Supply Ordering Approver (gains `order`: Odoo drew
  "Create PO" for Approvers)
* Supply Manager  -> Supply Ordering Manager + Approver (the old Manager
  approved and ordered; the new one does not)
* Supply Admin    -> Supply Ordering Manager + Approver (together they hold
  every verb the old Admin had)
* Supply Buyer    -> Supply Ordering User. Ordering now belongs to the
  Approver, and granting approval silently is worse than asking: a buyer
  who should keep ordering needs the Approver group given by hand.

The permissions written here are placeholders until the next boot-sync;
they mirror APP_PERMISSIONS in api/v1/supply_ordering/permissions.py.

Revision ID: 80fc2bbd55e4
Revises: 7e4a91c05d3b
Create Date: 2026-10-10
"""

import sqlalchemy as sa
from alembic import op

revision = "80fc2bbd55e4"
down_revision = "7e4a91c05d3b"
branch_labels = None
depends_on = None

APP = "supply_ordering"

_NEW = {
    "Supply Ordering User": "create,read,update",
    "Supply Ordering Approver": "approve,create,order,read,update",
    "Supply Ordering Manager": "archive,auto_po,create,delete,read,update",
    "Supply Ordering Animal Orderer": "archive,auto_po,create,delete,read,update",
}

_MOVES = {
    "Supply User": ["Supply Ordering User"],
    "Supply Approver": ["Supply Ordering Approver"],
    "Supply Manager": ["Supply Ordering Manager", "Supply Ordering Approver"],
    "Supply Admin": ["Supply Ordering Manager", "Supply Ordering Approver"],
    "Supply Buyer": ["Supply Ordering User"],
}


def _group_id(conn, name):
    return conn.execute(
        sa.text("SELECT id FROM security_groups WHERE app_name = :a AND name = :n"),
        {"a": APP, "n": name},
    ).scalar()


def upgrade() -> None:
    conn = op.get_bind()
    for name, permissions in _NEW.items():
        conn.execute(
            sa.text(
                "INSERT INTO security_groups (id, name, app_name, permissions, is_default) "
                "SELECT gen_random_uuid(), CAST(:n AS varchar), CAST(:a AS varchar), "
                "CAST(:p AS varchar), false "
                "WHERE NOT EXISTS (SELECT 1 FROM security_groups "
                "WHERE app_name = :a AND name = :n)"
            ),
            {"n": name, "a": APP, "p": permissions},
        )
    for old, targets in _MOVES.items():
        old_id = _group_id(conn, old)
        if old_id is None:
            continue
        for target in targets:
            # user_groups' key includes its own id, so (user, group) is not
            # unique by constraint: guard against a second copy by hand.
            conn.execute(
                sa.text(
                    "INSERT INTO user_groups (id, user_id, group_id, company_id) "
                    "SELECT gen_random_uuid(), ug.user_id, CAST(:new AS uuid), ug.company_id "
                    "FROM user_groups ug WHERE ug.group_id = :old "
                    "AND NOT EXISTS (SELECT 1 FROM user_groups x "
                    "WHERE x.user_id = ug.user_id AND x.group_id = :new)"
                ),
                {"new": _group_id(conn, target), "old": old_id},
            )
        # user_groups rows cascade with the group.
        conn.execute(
            sa.text("DELETE FROM security_groups WHERE id = :g"), {"g": old_id}
        )


def downgrade() -> None:
    """Not reversed: the old Buyer and Admin memberships cannot be told apart
    from the groups they were folded into. Boot-sync of an older build
    recreates the five old groups, empty."""
