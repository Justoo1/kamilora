import enum

from sqlalchemy import Boolean, Column, DateTime, Enum, Integer, String, false
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship

from core.model import BaseModel


class PortalKind(str, enum.Enum):
    """Who a family sign-in belongs to (Phase 9, ``api/v1/portal``). A staff
    account has none."""

    guardian = "guardian"
    student = "student"


class User(BaseModel):
    __tablename__ = "users"

    email = Column(String, unique=True, index=True)
    password = Column(String, nullable=True)  # was non-nullable
    sso_only = Column(Boolean, default=False)  # NEW
    email_verified = Column(Boolean, default=False)
    active = Column(Boolean, default=False)
    # NOT NULL with a database default of false (migration f3b5d7e9a1c2): an
    # account inserted outside the app used to get NULL, which the startup
    # companion backfill skipped and the user list could not read.
    is_admin = Column(Boolean, default=False, server_default=false(), nullable=False)
    # Staff of the company that runs this server, who look after every school
    # on it from the operator console (Phase 15, api/v1/tenants). Not the same
    # as `is_admin`, which is an administrator of the user's own school.
    is_operator = Column(Boolean, default=False, server_default=false(), nullable=False)
    # The hidden account an operator's support session acts as (Phase 15): an
    # administrator of its school whom no one can sign in as, left out of
    # every picker like a portal account. One per school, made on first use.
    is_support = Column(Boolean, default=False, server_default=false(), nullable=False)
    secret = Column(String, nullable=True)  # For 2FA OTP storage (hashed or encrypted)

    # activation tracking
    activation_token_sent_at = Column(DateTime(timezone=True), nullable=True)

    # login tracking
    last_login = Column(DateTime(timezone=True), nullable=True)

    # account lockout
    failed_login_attempts = Column(Integer, default=0)
    is_locked = Column(Boolean, default=False)
    validation_pin = Column(String(255), nullable=True)

    # Per-user sign-in IP allowlist (exact addresses or CIDR ranges). NULL or
    # empty = unrestricted, same as every account today. Enforced at login
    # time in auth/service.py — distinct from the deployment-wide, env-var
    # driven core.middlewares.IPRestrictionMiddleware, which this does not
    # replace.
    allowed_ips = Column(ARRAY(String(45)), nullable=True)
    # Apps this user may still open from outside `allowed_ips` (module names,
    # auth/remote_access.py::REMOTE_APPS). Only meaningful with an IP list;
    # with one, sign-in from elsewhere is allowed but reaches only these.
    remote_apps = Column(ARRAY(String(64)), nullable=True)

    # A family's sign-in to the school portal (api/v1/portal): NULL for staff.
    # A portal account holds no security groups and reaches only the portal
    # (auth/remote_access.py::network_guard refuses everything else). A
    # guardian's is linked through their contact's `partners.user_id`, a
    # student's through `sch_students.user_id`.
    portal_kind = Column(
        Enum(PortalKind, name="user_portal_kind", native_enum=True), nullable=True
    )
    # Staff switched this portal account off (it was active or invited).
    portal_disabled_at = Column(DateTime(timezone=True), nullable=True)

    # relationship to UserProfile
    profile = relationship(
        "UserProfile", back_populates="user", uselist=False, passive_deletes=True
    )
    # relationship to SecurityGroup through UserGroup
    groups = relationship(
        "SecurityGroup",
        secondary="user_groups",
        back_populates="users",
        order_by="SecurityGroup.name",
        passive_deletes=True,
    )
    # The membership rows themselves, for who granted each one
    # (user_groups.granted_via). Read-only: memberships are changed through
    # `groups` or by security_groups/services.py, never through this.
    group_memberships = relationship(
        "UserGroup",
        primaryjoin="User.id == UserGroup.user_id",
        foreign_keys="UserGroup.user_id",
        viewonly=True,
    )

    @property
    def companion_group_ids(self) -> list:
        """Groups this user holds only as companions of a module they were
        granted (security_groups/services.py). They open that module's
        screens; the launcher does not show a card for them."""
        return [
            m.group_id
            for m in self.group_memberships
            if (m.granted_via or "").startswith("companion:")
        ]

    # optional one-to-one link to a Partner record
    partner = relationship(
        "Partner", back_populates="user", uselist=False, passive_deletes=True
    )
    # optional one-to-one link to an Employee record
    employee = relationship(
        "Employee", back_populates="user", uselist=False, passive_deletes=True
    )

    def __repr__(self):
        return f"<User(username={self.username}, email={self.email})>"
