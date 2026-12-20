from sqlalchemy import (
    Boolean,
    Column,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


# Many-to-many: users <-> groups
class UserGroup(BaseModel):
    __tablename__ = "user_groups"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    group_id = Column(
        UUID(as_uuid=True),
        ForeignKey("security_groups.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # Who put this row here. NULL: an administrator (Settings → Users, a
    # script, a seed). "default": a platform default group (a module's
    # DEFAULT_GROUPS). "companion:<module>": implied by one of the user's own
    # grants (that module's COMPANION_GROUPS). The companion sync only ever
    # adds and removes rows of the last kind, so a grant an administrator
    # made by hand is never touched by it.
    granted_via = Column(String(64), nullable=True)


class CompanionGroupOptOut(BaseModel):
    """An administrator took a companion group off a user in Settings → Users.

    The companion sync would put it straight back on the next grant or boot,
    so the removal is recorded here and the sync skips it. The row stands
    until an administrator grants that group to that user again by hand
    (users/services.py clears it then).
    """

    __tablename__ = "companion_group_opt_outs"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    group_id = Column(
        UUID(as_uuid=True),
        ForeignKey("security_groups.id", ondelete="CASCADE"),
        primary_key=True,
    )
    removed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("user_id", "group_id", name="uq_companion_opt_out_user_group"),
    )


class SecurityGroup(BaseModel):
    __tablename__ = "security_groups"

    name = Column(String)  # e.g. 'chemical_admin', 'chemical_viewer'
    app_name = Column(String)  # e.g. 'chemical', 'inventory', 'hr'
    permissions = Column(String)  # e.g. 'read,write,delete'
    # Declared via a module's DEFAULT_GROUPS (see core/permissions.py) — every
    # user is automatically a member of every group flagged default, kept in
    # sync on each startup by security_groups/services.py's backfill.
    is_default = Column(Boolean, nullable=False, default=False, server_default="false")
    users = relationship("User", secondary="user_groups", back_populates="groups")

    # A built-in group (from a module's permissions.py, synced at startup)
    # has no company and is shared by every school, read-only to them. A group
    # an administrator makes belongs to their company only (Phase 15). Names
    # are unique per app among the built-in ones, and per company and app
    # among a company's own.
    __table_args__ = (
        Index(
            "uq_security_group_name_app",
            "name",
            "app_name",
            unique=True,
            postgresql_where=text("company_id IS NULL"),
        ),
        Index(
            "uq_security_group_company_name_app",
            "company_id",
            "name",
            "app_name",
            unique=True,
            postgresql_where=text("company_id IS NOT NULL"),
        ),
    )
