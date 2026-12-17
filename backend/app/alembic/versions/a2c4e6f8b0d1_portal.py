"""portal: guardian and student sign-ins, announcements

Kamilora Phase 9. A sign-in may now belong to a family rather than staff:
``users.portal_kind`` (guardian or student; NULL = staff, as every account
so far) and ``users.portal_disabled_at`` (staff switched the account off).
A student's sign-in is ``sch_students.user_id``; a guardian's is the
existing ``partners.user_id`` on their contact. School announcements to
families are ``portal_announcements`` with their chosen grade levels and
classes.

Revision ID: a2c4e6f8b0d1
Revises: f7b9d1e3a5c6
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a2c4e6f8b0d1"
down_revision: str | Sequence[str] | None = "f7b9d1e3a5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PORTAL_KIND = sa.Enum("guardian", "student", name="user_portal_kind")
AUDIENCE = sa.Enum("school", "grade_levels", "classes", name="portal_audience")
STATUS = sa.Enum("draft", "published", "withdrawn", name="portal_announcement_status")


def upgrade() -> None:
    bind = op.get_bind()
    PORTAL_KIND.create(bind, checkfirst=True)
    op.add_column(
        "users",
        sa.Column(
            "portal_kind",
            sa.Enum("guardian", "student", name="user_portal_kind", create_type=False),
            nullable=True,
        ),
    )
    op.add_column(
        "users",
        sa.Column("portal_disabled_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column("sch_students", sa.Column("user_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_sch_students_user_id",
        "sch_students",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("uq_sch_students_user", "sch_students", ["user_id"], unique=True)

    op.create_table(
        "portal_announcements",
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "audience",
            sa.Enum(
                "school",
                "grade_levels",
                "classes",
                name="portal_audience",
            ),
            nullable=False,
            server_default="school",
        ),
        sa.Column(
            "for_guardians",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "for_students",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "pinned", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "status",
            sa.Enum(
                "draft", "published", "withdrawn", name="portal_announcement_status"
            ),
            nullable=False,
            server_default="draft",
        ),
        sa.Column("author_id", sa.UUID(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_by_id", sa.UUID(), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawn_reason", sa.String(length=500), nullable=True),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("emailed_count", sa.Integer(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "for_guardians OR for_students", name="ck_portal_announcements_readers"
        ),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["published_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_portal_announcements_id", "portal_announcements", ["id"], unique=False
    )
    op.create_index(
        "ix_portal_announcements_company_id",
        "portal_announcements",
        ["company_id"],
        unique=False,
    )
    op.create_index(
        "ix_portal_announcements_company_status",
        "portal_announcements",
        ["company_id", "status"],
        unique=False,
    )

    op.create_table(
        "portal_announcement_grade_levels",
        sa.Column("announcement_id", sa.UUID(), nullable=False),
        sa.Column("grade_level_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["announcement_id"], ["portal_announcements.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["grade_level_id"], ["sch_grade_levels.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("announcement_id", "grade_level_id"),
    )
    op.create_table(
        "portal_announcement_classes",
        sa.Column("announcement_id", sa.UUID(), nullable=False),
        sa.Column("class_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["announcement_id"], ["portal_announcements.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["class_id"], ["sch_classes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("announcement_id", "class_id"),
    )
    op.create_index(
        "ix_portal_announcement_classes_class",
        "portal_announcement_classes",
        ["class_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_portal_announcement_classes_class",
        table_name="portal_announcement_classes",
    )
    op.drop_table("portal_announcement_classes")
    op.drop_table("portal_announcement_grade_levels")
    op.drop_index(
        "ix_portal_announcements_company_status", table_name="portal_announcements"
    )
    op.drop_index(
        "ix_portal_announcements_company_id", table_name="portal_announcements"
    )
    op.drop_index("ix_portal_announcements_id", table_name="portal_announcements")
    op.drop_table("portal_announcements")
    bind = op.get_bind()
    STATUS.drop(bind, checkfirst=True)
    AUDIENCE.drop(bind, checkfirst=True)

    op.drop_index("uq_sch_students_user", table_name="sch_students")
    op.drop_constraint("fk_sch_students_user_id", "sch_students", type_="foreignkey")
    op.drop_column("sch_students", "user_id")

    op.drop_column("users", "portal_disabled_at")
    op.drop_column("users", "portal_kind")
    PORTAL_KIND.drop(bind, checkfirst=True)
