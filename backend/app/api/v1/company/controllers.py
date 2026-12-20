from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from api.v1.auth.dependencies import CurrentUser, require_admin
from core.dependencies import CurrentCompany, DbSession
from core.utils import get_client_ip

from . import email_settings, services
from .schemas import (
    CompanyAppsResponse,
    CompanyAppsUpdate,
    CompanyOfflineSettings,
    CompanyPaymentDetails,
    CompanyResponse,
    EmailSettingsResponse,
    EmailSettingsUpdate,
    SequenceNumberConfigResponse,
    SequenceNumberConfigUpdate,
)

router = APIRouter()


@router.get("/", response_model=CompanyResponse)
def get_company(db: DbSession, _: CurrentUser, company_id: CurrentCompany):
    """The signed-in user's company. Any authenticated user."""
    return services.get_company(db, company_id)


@router.patch("/update", response_model=CompanyResponse)
def update_company(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
    # Identity
    company_name: str = Form(None, max_length=200),
    tagline: str = Form(None, max_length=500),
    website: str = Form(None, max_length=2048),
    email: str = Form(None, max_length=254),
    phone: str = Form(None, max_length=32),
    fax: str = Form(None, max_length=32),
    # Address
    address_line1: str = Form(None, max_length=255),
    city: str = Form(None, max_length=100),
    state: str = Form(None, max_length=100),
    postal_code: str = Form(None, max_length=20),
    country: str = Form(None, max_length=100),
    # Financial & Legal
    default_currency: str = Form(None, max_length=3),
    fiscal_year_end: str = Form(None, max_length=20),
    tax_id: str = Form(None, max_length=64),
    registration_number: str = Form(None, max_length=64),
    default_terms_and_conditions: str = Form(None),
    expiration_duration: int = Form(None, ge=0),
    # Colors
    primary_color: str = Form(None, max_length=20),
    secondary_color: str = Form(None, max_length=20),
    accent_color: str = Form(None, max_length=20),
    # Localization
    timezone: str = Form(None, max_length=64),
    language: str = Form(None, max_length=16),
    date_format: str = Form(None, max_length=16),
    number_format: str = Form(None, max_length=16),
    decimal_accuracy: int = Form(None),
    # Files
    logo: UploadFile | None = File(None),
    favicon: UploadFile | None = File(None),
):
    data = {
        "company_name": company_name,
        "tagline": tagline,
        "website": website,
        "email": email,
        "phone": phone,
        "fax": fax,
        "address_line1": address_line1,
        "city": city,
        "state": state,
        "postal_code": postal_code,
        "country": country,
        "default_currency": default_currency,
        "fiscal_year_end": fiscal_year_end,
        "tax_id": tax_id,
        "registration_number": registration_number,
        "default_terms_and_conditions": default_terms_and_conditions,
        "expiration_duration": expiration_duration,
        "primary_color": primary_color,
        "secondary_color": secondary_color,
        "accent_color": accent_color,
        "timezone": timezone,
        "language": language,
        "date_format": date_format,
        "number_format": number_format,
        "decimal_accuracy": decimal_accuracy,
    }
    return services.update(db, company_id, data, logo=logo, favicon=favicon)


@router.delete("/logo", response_model=CompanyResponse)
def delete_logo(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    return services.remove_logo(db, company_id)


@router.delete("/favicon", response_model=CompanyResponse)
def delete_favicon(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_admin),
):
    return services.remove_favicon(db, company_id)


@router.get("/apps", response_model=CompanyAppsResponse)
def get_company_apps(
    _=Depends(require_admin), *, db: DbSession, company_id: CurrentCompany
):
    """Settings → Apps: what the company uses and what the deployment offers."""
    return services.get_apps(db, company_id)


@router.put("/apps", response_model=CompanyAppsResponse)
def set_company_apps(
    payload: CompanyAppsUpdate,
    _=Depends(require_admin),
    *,
    db: DbSession,
    company_id: CurrentCompany,
):
    """Install or uninstall apps for the company. Uninstalling only hides an
    app: nothing is deleted, and installing it again brings everything back.
    Dashboard and Settings are always kept."""
    return services.set_apps(db, company_id, payload.installed_apps)


@router.get("/payment-details", response_model=CompanyPaymentDetails)
def get_payment_details(
    _=Depends(require_admin), *, db: DbSession, company_id: CurrentCompany
):
    return services.get_payment_details(db, company_id)


@router.put("/payment-details", response_model=CompanyPaymentDetails)
def set_payment_details(
    payload: CompanyPaymentDetails,
    _=Depends(require_admin),
    *,
    db: DbSession,
    company_id: CurrentCompany,
):
    """Bank and remittance details for invoices. Replaces all of them: a field
    left out or blank is cleared."""
    return services.set_payment_details(db, company_id, payload)


@router.get("/offline-settings", response_model=CompanyOfflineSettings)
def get_offline_settings(_: CurrentUser, db: DbSession, company_id: CurrentCompany):
    """Whether devices may work with no connection, and for how many days
    without a sync. Any signed-in user: their device follows it."""
    return services.get_offline_settings(db, company_id)


@router.put("/offline-settings", response_model=CompanyOfflineSettings)
def set_offline_settings(
    payload: CompanyOfflineSettings,
    _=Depends(require_admin),
    *,
    db: DbSession,
    company_id: CurrentCompany,
):
    return services.set_offline_settings(db, company_id, payload)


@router.get(
    "/sequences/",
    response_model=SequenceNumberConfigResponse,
    dependencies=[Depends(require_admin)],
)
def get_sequence_config(db: DbSession, company_id: CurrentCompany):
    """Get sequence number configuration for current company."""
    return services.get_sequence_config(db, company_id)


@router.patch(
    "/sequences/",
    response_model=SequenceNumberConfigResponse,
    dependencies=[Depends(require_admin)],
)
def update_sequence_config(
    db: DbSession,
    company_id: CurrentCompany,
    data: SequenceNumberConfigUpdate,
):
    """Update sequence number configuration for current company."""
    return services.update_sequence_config(db, company_id, data)


# ── Email Configuration (Settings → Technical) ────────────────────────────────


@router.get("/email-settings", response_model=EmailSettingsResponse)
def get_email_settings(
    db: DbSession,
    company_id: CurrentCompany,
    _admin=Depends(require_admin),
):
    return email_settings.get_email_settings(db, company_id=company_id)


@router.patch("/email-settings", response_model=EmailSettingsResponse)
def update_email_settings(
    payload: EmailSettingsUpdate,
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    admin=Depends(require_admin),
):
    return email_settings.update_email_settings(
        db,
        company_id=company_id,
        payload=payload,
        actor_id=admin.user_id,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
