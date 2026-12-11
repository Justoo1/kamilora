"""Collapse the four SOP sub-apps into one `sop_tracker` app.

Reverses the sub-app split (`sop_documents` / `sop_versions` / `sop_readings` /
`sop_configuration`, fifteen groups). The split produced cross-app 403s for
things a single role obviously should do: a Document Admin could not open the
Configuration menu, and — because the New SOP form reads /document_types/ —
could not create a document at all. Granting a working SOP user meant handing
out four groups at once.

The end state is one app with a five-group base ladder plus two opt-in add-ons
(Reading Admin, SOP Configuration Admin). See
api/v1/sop_tracker/permissions.py.

Upgrade:
  1. Re-point the seven surviving groups onto `sop_tracker` and rewrite their
     permission strings. They keep their name — and therefore their id and
     every user_groups row hanging off it — so those memberships survive
     untouched.
  2. Give every member of a retired group a `Document User` membership, so
     nobody is left holding zero SOP access. Scoped readers are deliberately
     EXCLUDED: Document User carries broad `read`, and handing it to a Document
     Reader External would silently promote an invited reviewer to the whole
     corpus.
  3. Delete the eight retired groups; user_groups rows cascade.

Nobody is auto-promoted to Document Admin. The one capability that is lost is
Version Admin's non-owner edit override — by design (see the notice printed at
the end of the upgrade), a tenant admin re-grants Document Admin deliberately.

Downgrade recreates the retired groups and copies memberships back from
Document User (reverse-scope approximation — mirrors e6f7a8b9c0d1).

Revision ID: 9adbb98392be
Revises: 756801efcaf2
Create Date: 2026-08-24
"""

from alembic import op

revision = "9adbb98392be"
down_revision = "756801efcaf2"
branch_labels = None
depends_on = None

# (name, old_app_name, new permissions) — permissions must match
# APP_PERMISSIONS in api/v1/sop_tracker/permissions.py, comma-joined in the
# sorted order sync_security_groups writes, or boot-sync rewrites them anyway.
_SURVIVORS = [
    ("Document User", "sop_documents", "create,read,submit,update"),
    (
        "Document Admin",
        "sop_documents",
        "archive,configure,create,delete,manage_readings,read,submit,update",
    ),
    ("Document Archivist", "sop_documents", "archive,read"),
    ("Document Reader Internal", "sop_documents", "read_internal_only"),
    ("Document Reader External", "sop_documents", "read_external"),
    ("Reading Admin", "sop_readings", "manage_readings"),
    ("SOP Configuration Admin", "sop_configuration", "configure"),
]

# Retired groups: (app_name, name, permissions) — permissions only used to
# recreate them on downgrade.
_RETIRED = [
    ("sop_documents", "Document Manager", "create,read,update"),
    ("sop_versions", "Version Admin", "create,delete,read,submit,update"),
    ("sop_versions", "Version Manager", "create,read,submit,update"),
    ("sop_versions", "Version User", "read,submit"),
    ("sop_readings", "Reading Manager", "create,read,update"),
    ("sop_readings", "Reading User", "read"),
    ("sop_configuration", "SOP Configuration Manager", "create,read,update"),
    ("sop_configuration", "SOP Configuration User", "read"),
]

_SCOPED_READERS = ("Document Reader External", "Document Reader Internal")


def upgrade() -> None:
    conn = op.get_bind()

    # Name the users who lose an admin-tier capability, so the upgrade log is
    # the handover list for re-granting Document Admin.
    losing = conn.exec_driver_sql(
        """
        SELECT DISTINCT u.email, g.name
        FROM user_groups ug
        JOIN security_groups g ON g.id = ug.group_id
        JOIN users u ON u.id = ug.user_id
        WHERE g.name IN ('Version Admin', 'Reading Manager',
                         'SOP Configuration Manager', 'Document Manager')
        ORDER BY u.email
        """
    ).fetchall()
    if losing:
        print("  SOP collapse — these users drop to Document User; re-grant as needed:")
        for email, group in losing:
            print(f"    {email}  (was {group})")

    # 1. Re-point the survivors. Matching on (name, app_name) keeps this a
    #    no-op if it has already run.
    for name, old_app, permissions in _SURVIVORS:
        conn.exec_driver_sql(
            """
            UPDATE security_groups
            SET app_name = 'sop_tracker', permissions = %s, updated_at = NOW()
            WHERE name = %s AND app_name IN (%s, 'sop_tracker')
            """,
            (permissions, name, old_app),
        )
        # Fresh database (or a group somebody deleted by hand): create it.
        conn.exec_driver_sql(
            """
            INSERT INTO security_groups
                (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), %s, 'sop_tracker', %s, NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """,
            (name, permissions),
        )

    # 2. Everyone holding a retired group gets Document User — except the
    #    scoped readers, who must not be handed broad `read`.
    # DISTINCT ON collapses to one row per user first. Without it, someone
    # holding two retired groups (Version User + Reading User, say) would
    # produce two inserts for the same (user_id, group_id) in a single
    # statement — the NOT EXISTS guard only sees committed rows, so the
    # composite primary key would reject the batch.
    #
    # By this point step 1 has moved the survivors onto `sop_tracker`, so the
    # app_name filter below matches only the retired groups.
    conn.exec_driver_sql(
        """
        INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
        SELECT gen_random_uuid(), t.user_id, du.id, t.company_id, NOW(), NOW()
        FROM (
            SELECT DISTINCT ON (ug.user_id) ug.user_id, ug.company_id
            FROM user_groups ug
            JOIN security_groups old_g ON old_g.id = ug.group_id
            WHERE old_g.app_name IN ('sop_documents', 'sop_versions',
                                     'sop_readings', 'sop_configuration')
              AND NOT EXISTS (
                  SELECT 1 FROM user_groups ug3
                  JOIN security_groups sr ON sr.id = ug3.group_id
                  WHERE ug3.user_id = ug.user_id
                    AND sr.name IN ('Document Reader External',
                                    'Document Reader Internal')
              )
            ORDER BY ug.user_id
        ) t
        CROSS JOIN security_groups du
        WHERE du.name = 'Document User'
          AND NOT EXISTS (
              SELECT 1 FROM user_groups ug2
              WHERE ug2.user_id = t.user_id AND ug2.group_id = du.id
          )
        """
    )

    # 3. Delete the retired groups. user_groups rows cascade via the FK.
    conn.exec_driver_sql(
        """
        DELETE FROM security_groups
        WHERE app_name IN ('sop_documents', 'sop_versions',
                           'sop_readings', 'sop_configuration')
        """
    )


def downgrade() -> None:
    conn = op.get_bind()

    # Recreate the retired groups.
    for app_name, name, permissions in _RETIRED:
        conn.exec_driver_sql(
            """
            INSERT INTO security_groups
                (id, name, app_name, permissions, created_at, updated_at)
            VALUES (gen_random_uuid(), %s, %s, %s, NOW(), NOW())
            ON CONFLICT (name) DO NOTHING
            """,
            (name, app_name, permissions),
        )

    # Send the survivors back to their old app_name and permissions.
    _OLD_SURVIVOR_PERMS = {
        "Document User": "read",
        "Document Admin": "create,delete,read,update",
        "Document Archivist": "archive,read",
        "Document Reader Internal": "read_internal_only",
        "Document Reader External": "read_external",
        "Reading Admin": "create,delete,read,update",
        "SOP Configuration Admin": "create,delete,read,update",
    }
    for name, old_app, _permissions in _SURVIVORS:
        conn.exec_driver_sql(
            """
            UPDATE security_groups
            SET app_name = %s, permissions = %s, updated_at = NOW()
            WHERE name = %s AND app_name = 'sop_tracker'
            """,
            (old_app, _OLD_SURVIVOR_PERMS[name], name),
        )

    # Reverse-scope approximation: every Document User gets the old base tiers
    # back. The pre-collapse membership detail is not recoverable.
    for old_name in ("Version User", "Reading User", "SOP Configuration User"):
        conn.exec_driver_sql(
            """
            INSERT INTO user_groups (id, user_id, group_id, company_id, created_at, updated_at)
            SELECT gen_random_uuid(), ug.user_id, old_g.id, ug.company_id, NOW(), NOW()
            FROM user_groups ug
            JOIN security_groups du ON du.id = ug.group_id AND du.name = 'Document User'
            JOIN security_groups old_g ON old_g.name = %s
            WHERE NOT EXISTS (
                SELECT 1 FROM user_groups ug2
                WHERE ug2.user_id = ug.user_id AND ug2.group_id = old_g.id
            )
            """,
            (old_name,),
        )
