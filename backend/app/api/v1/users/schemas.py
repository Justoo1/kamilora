import ipaddress
from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, computed_field, field_validator

from api.v1.auth.remote_access import clean_remote_apps
from api.v1.security_groups.schemas import SecurityGroupResponse
from api.v1.tenants.schemas import SchoolStatus
from api.v1.user_profiles.schemas import UserProfileResponse
from core.apps import effective_enabled_apps
from core.config import config as app_config
from core.security import validate_password_complexity

MAX_ALLOWED_IPS = 20


def _validate_allowed_ips(values: list[str] | None) -> list[str] | None:
    """Each entry is an exact IP address or a CIDR range; normalized to its
    canonical string form so equivalent inputs (e.g. leading zeros) de-dupe."""
    if values is None:
        return None
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in values:
        entry = (raw or "").strip()
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ValueError(f"'{entry}' is not a valid IP address or range.") from None
        normalized = str(network) if "/" in entry else str(network.network_address)
        if normalized not in seen:
            seen.add(normalized)
            cleaned.append(normalized)
    if len(cleaned) > MAX_ALLOWED_IPS:
        raise ValueError(f"Allowed IPs can't have more than {MAX_ALLOWED_IPS} entries.")
    return cleaned


class LinkedPartnerSummary(BaseModel):
    id: UUID
    name: str
    model_config = {"from_attributes": True}


class UserDirectoryEntry(BaseModel):
    """The name-and-email view of a user, for pickers.

    Deliberately narrower than ``UserResponse``: no groups, no ``is_admin``, no
    lock or verification state. That is what lets the directory endpoint be
    reachable without the ``users`` app right — a module role needs to look a
    colleague up, not to see how their account is administered (NAP-201).
    """

    id: UUID
    email: EmailStr | None = None
    full_name: str | None = None
    active: bool


class UserResponse(BaseModel):
    id: UUID
    # Nullable: the users.email column allows NULL (e.g. a user provisioned
    # with no email yet), so this must tolerate that rather than reject it.
    email: EmailStr | None = None
    email_verified: bool
    active: bool
    is_admin: bool = False
    is_locked: bool = False
    last_login: datetime | None = None
    company_id: UUID | None = None
    profile: Optional["UserProfileResponse"] = None
    groups: list[SecurityGroupResponse] = []
    # Which of `groups` are companions of a module the user was granted
    # (user_groups.granted_via). They work like any other group everywhere
    # except the launcher, which shows no card for them.
    companion_group_ids: list[UUID] = []
    partner: LinkedPartnerSummary | None = None
    # Sign-in IP allowlist (exact addresses or CIDR ranges). None/empty = no
    # restriction — sign-in is allowed from any network.
    allowed_ips: list[str] | None = None
    # Apps still open from outside `allowed_ips` (auth/remote_access.py).
    remote_apps: list[str] | None = None
    # The company's Settings → Apps choice, filled by the `/me` route only
    # (None elsewhere = no company narrowing). `enabled_apps` below is the
    # value the browser acts on. This must stay a sent field, not
    # `exclude=True`: FastAPI dumps the returned model and validates it again
    # into the response model, and an excluded field would be lost on the way,
    # so `enabled_apps` would silently fall back to the deployment ceiling.
    company_installed_apps: list[str] | None = None
    # A family's portal sign-in (api/v1/portal): "guardian" or "student".
    # None for staff. The browser sends a portal account to /portal.
    portal_kind: str | None = None

    model_config = {"from_attributes": True}

    @field_validator("portal_kind", mode="before")
    @classmethod
    def _kind_value(cls, v):
        return getattr(v, "value", v)

    @computed_field
    @property
    def full_name(self) -> str | None:
        return self.profile.full_name if self.profile else None

    @computed_field
    @property
    def enabled_apps(self) -> list[str] | None:
        """Apps offered in the launcher; None = all apps.

        The deployment's ENABLED_APPS ceiling, narrowed by the company's
        installed apps (Settings → Apps, core/apps.py). Not user-specific:
        applies the same to every user of the company, including admins.
        """
        return effective_enabled_apps(
            app_config.ENABLED_APPS, self.company_installed_apps
        )

    @computed_field
    @property
    def feature_sop_reviewer_enabled(self) -> bool:
        """Whether this deployment's region has the SOP Tracker reviewer
        sign-off sub-feature turned on.

        Deployment-level, not user-specific. See
        core.config.Config.FEATURE_SOP_REVIEWER and
        api/v1/sop_tracker/services/versions.py.
        """
        return app_config.FEATURE_SOP_REVIEWER


class MeResponse(UserResponse):
    """`/users/me`: the signed-in user plus the session limits in force for
    their company (auth/session_limits.py: Settings → Technical → Session
    Management over the environment), so the browser runs the idle countdown
    the server enforces. 0 = off. Filled by the `/me` route; the defaults are
    never sent.
    """

    session_idle_timeout_minutes: int = 0
    session_idle_warning_seconds: int = 0
    session_max_hours: int = 0
    # This request came from outside the user's IP list: only `remote_apps`
    # answer (auth/remote_access.py), so the launcher locks the rest.
    off_network: bool = False
    # Phase 15: an operator of the server (the operator console), and the
    # school's state (trial, read-only, switched off; a support session).
    is_operator: bool = False
    school: SchoolStatus | None = None


class RemoteAppOption(BaseModel):
    """An app that can be made available from home (Settings → Users)."""

    key: str
    label: str


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(default="", max_length=200)


class PasswordUpdate(BaseModel):
    current_password: str
    new_password: str
    new_password_confirm: str

    @field_validator("new_password")
    @classmethod
    def new_password_complexity(cls, v: str) -> str:
        return validate_password_complexity(v)


class PasswordResetRequest(BaseModel):
    email: EmailStr


class UserGroupUpdate(BaseModel):
    group_ids: list[UUID]


class UserUpdate(BaseModel):
    active: bool | None = None
    full_name: str | None = Field(default=None, max_length=200)
    # Omitted = leave untouched; [] explicitly clears the restriction (the
    # validator below never collapses an empty list to None, so the two stay
    # distinguishable the way `model_dump(exclude_unset=True)` normally would).
    allowed_ips: list[str] | None = None
    # Same omitted/[] convention. Needs an IP list (checked in the service
    # against the merged value); clearing the IP list clears these too.
    remote_apps: list[str] | None = None

    @field_validator("allowed_ips")
    @classmethod
    def _check_allowed_ips(cls, v: list[str] | None) -> list[str] | None:
        return _validate_allowed_ips(v)

    @field_validator("remote_apps")
    @classmethod
    def _check_remote_apps(cls, v: list[str] | None) -> list[str] | None:
        return clean_remote_apps(v)


class UserCompanyAssign(BaseModel):
    company_id: UUID | None


class SetPinRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_pin: str = Field(min_length=4, max_length=6, pattern=r"^\d{4,6}$")
