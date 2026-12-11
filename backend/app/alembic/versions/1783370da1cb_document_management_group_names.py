"""document_management: the three groups carry the app's name (2026-10-11)

SOP Tracker already has groups called "Document User" and "Document Admin".
With two of each in Settings -> Assign Groups, an admin could not tell them
apart: the walkthrough's dry run ticked SOP Tracker's "Document User" and
the person got "Access denied" in Documents. The groups are now named as
Odoo showed them ("Document Management Groups / User") and as Supply
Ordering's are:

* Document User    -> Document Management User
* Document Manager -> Document Management Manager
* Document Admin   -> Document Management Admin

Renamed in place, so every member keeps their group. If a boot-sync of the
new build ran first and already created the new name, the members are moved
across and the old group is dropped.

Revision ID: 1783370da1cb
Revises: a410ab4fd813
Create Date: 2026-10-11
"""

import sqlalchemy as sa
from alembic import op

revision = "1783370da1cb"
down_revision = "a410ab4fd813"
branch_labels = None
depends_on = None

APP = "document_management"

RENAMES = {
    "Document User": "Document Management User",
    "Document Manager": "Document Management Manager",
    "Document Admin": "Document Management Admin",
}


def _group_id(conn, name):
    return conn.execute(
        sa.text("SELECT id FROM security_groups WHERE app_name = :a AND name = :n"),
        {"a": APP, "n": name},
    ).scalar()


def _rename(conn, old: str, new: str) -> None:
    old_id = _group_id(conn, old)
    if old_id is None:
        return
    new_id = _group_id(conn, new)
    if new_id is None:
        conn.execute(
            sa.text("UPDATE security_groups SET name = :n WHERE id = :g"),
            {"n": new, "g": old_id},
        )
        return
    # user_groups' key includes its own id, so (user, group) is not unique by
    # constraint: guard against a second copy by hand.
    conn.execute(
        sa.text(
            "INSERT INTO user_groups (id, user_id, group_id, company_id) "
            "SELECT gen_random_uuid(), ug.user_id, CAST(:new AS uuid), ug.company_id "
            "FROM user_groups ug WHERE ug.group_id = :old "
            "AND NOT EXISTS (SELECT 1 FROM user_groups x "
            "WHERE x.user_id = ug.user_id AND x.group_id = :new)"
        ),
        {"new": new_id, "old": old_id},
    )
    # user_groups rows cascade with the group.
    conn.execute(sa.text("DELETE FROM security_groups WHERE id = :g"), {"g": old_id})


def upgrade() -> None:
    conn = op.get_bind()
    for old, new in RENAMES.items():
        _rename(conn, old, new)


def downgrade() -> None:
    conn = op.get_bind()
    for old, new in RENAMES.items():
        _rename(conn, new, old)
