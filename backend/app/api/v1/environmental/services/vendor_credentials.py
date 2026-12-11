"""Where vendor credentials come from.

One seam, so the eventual move to a per-company encrypted store changes this
function and no caller. Today it reads process-wide env vars, exactly as the
Slack and Azure integrations do: there is one Onset account per regional
deployment, and a per-company store would mean a CRUD screen, a Fernet
round-trip, a "test connection" endpoint and an audit trail for who read the
secret — none of which is needed to collect a temperature.

When that store does land (``env_vendor_credentials`` + ``core.security
.decrypt_secret``), only the body below changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from core.config import config

from ..domain.enums import DeviceVendor


@dataclass(frozen=True)
class VendorCredentials:
    """What a vendor client needs to authenticate.

    ``static_token`` is the primary path: Onset's LiCOR Cloud issues a
    long-lived bearer token, and the legacy service used nothing else — its
    OAuth helper carries the comment "not in use for the new hobolink's version
    one". ``client_id``/``client_secret`` are the client_credentials fallback,
    kept so a vendor policy change is a config edit rather than an outage.
    """

    vendor: DeviceVendor
    base_url: str
    static_token: str | None = None
    client_id: str | None = None
    client_secret: str | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.static_token or (self.client_id and self.client_secret))


def get_credentials(
    db: Session, *, company_id: UUID, vendor: DeviceVendor
) -> VendorCredentials | None:
    """Credentials for ``vendor``, or ``None`` if this deployment has none.

    ``db`` and ``company_id`` are unused today and are in the signature on
    purpose: every caller already passes them, so the per-company store can be
    introduced without touching a single task, service or controller.
    """
    del db, company_id  # see docstring

    if vendor is DeviceVendor.hobolink:
        creds = VendorCredentials(
            vendor=vendor,
            base_url=config.HOBOLINK_BASE_URL.rstrip("/"),
            static_token=config.HOBOLINK_TOKEN or None,
            client_id=config.HOBOLINK_CLIENT_ID or None,
            client_secret=config.HOBOLINK_CLIENT_SECRET or None,
        )
    elif vendor is DeviceVendor.intemp:
        creds = VendorCredentials(
            vendor=vendor,
            base_url=config.INTEMP_BASE_URL.rstrip("/"),
            static_token=None,
            client_id=config.INTEMP_CLIENT_ID or None,
            client_secret=config.INTEMP_CLIENT_SECRET or None,
        )
    else:  # pragma: no cover — the enum has no third member
        return None

    return creds if creds.is_configured else None
