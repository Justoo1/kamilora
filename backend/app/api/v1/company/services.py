import re
from datetime import datetime
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy.orm import Session

from core import apps as core_apps
from core.config import config as app_config
from core.db import safe_commit
from core.validators import clean_text, field_error

from .models import Company, SequenceConfig
from .schemas import (
    CompanyAppsResponse,
    CompanyOfflineSettings,
    CompanyPaymentDetails,
    CompanyUpdate,
    SequenceConfigItem,
    SequenceNumberConfigResponse,
    SequenceNumberConfigUpdate,
)
from .utils import delete_company_file, save_company_file


def get_company(db: Session, company_id: UUID) -> Company:
    """The request's company (``CurrentCompany``). Many companies share one
    database (Phase 15), so there is no "the" company: always look one up by
    id."""
    return _company(db, company_id)


def create_company(db: Session, company_name: str, **fields) -> Company:
    """A new company with everything a company needs to work: document
    sequences, chart of accounts and every module's per-company defaults
    (``seed_company``). Commits."""
    company = Company(company_name=company_name, **fields)
    db.add(company)
    safe_commit(db)
    db.refresh(company)
    seed_company(db, company.id)
    return company


def seed_company(db: Session, company_id: UUID) -> None:
    """Every module's per-company defaults, for one company. Startup runs the
    same seeds for every company (``core/app.py``); a company created while the
    server runs gets them here, at once, not at the next restart."""
    from core.company_seeds import seed_one_company

    seed_one_company(db, company_id)


def update(
    db: Session,
    company_id: UUID,
    data: dict,
    logo: UploadFile | None = None,
    favicon: UploadFile | None = None,
) -> Company:
    company = _company(db, company_id)

    # Exclude fields not sent by the client (None = not provided via Form)
    filtered = {k: v for k, v in data.items() if v is not None}
    update_data = CompanyUpdate(**filtered).model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(company, key, value)

    if logo:
        delete_company_file(company.logo)
        company.logo = save_company_file(logo, subdir="logos")

    if favicon:
        delete_company_file(company.favicon)
        company.favicon = save_company_file(favicon, subdir="favicons")

    db.commit()
    db.refresh(company)
    return company


def remove_logo(db: Session, company_id: UUID) -> Company:
    company = _company(db, company_id)
    delete_company_file(company.logo)
    company.logo = None
    db.commit()
    db.refresh(company)
    return company


def remove_favicon(db: Session, company_id: UUID) -> Company:
    company = _company(db, company_id)
    delete_company_file(company.favicon)
    company.favicon = None
    db.commit()
    db.refresh(company)
    return company


def _company(db: Session, company_id: UUID) -> Company:
    company = db.get(Company, company_id)
    if company is None:
        # get_current_company only hands out ids of existing companies, so this
        # is a deleted company mid-request, not a user mistake.
        raise field_error("company", "This company no longer exists.", 404)
    return company


# ── Apps (Settings → Apps) ────────────────────────────────────────────────────


def installed_apps_for(db: Session, company_id: UUID | None) -> list[str] | None:
    """The company's layer of the app list: its Settings → Apps choice
    narrowed by its plan's apps (None = every offered app). A user with no
    company gets None: the deployment ceiling alone applies."""
    if company_id is None:
        return None
    from api.v1.tenants.limits import plan_apps

    installed = (
        db.query(Company.installed_apps).filter(Company.id == company_id).scalar()
    )
    return core_apps.narrow_by_plan(installed, plan_apps(db, company_id))


def enabled_apps_for(db: Session, company_id: UUID | None) -> list[str] | None:
    """What the company's users are offered: deployment ceiling ∩ installed."""
    return core_apps.effective_enabled_apps(
        app_config.ENABLED_APPS, installed_apps_for(db, company_id)
    )


def _apps_response(db: Session, company: Company) -> CompanyAppsResponse:
    """The page offers what both the deployment and the plan allow."""
    from api.v1.tenants.limits import plan_apps

    plan = plan_apps(db, company.id)
    return CompanyAppsResponse(
        installed_apps=company.installed_apps,
        offered_apps=core_apps.effective_enabled_apps(
            app_config.ENABLED_APPS, core_apps.narrow_by_plan(None, plan)
        )
        if plan is not None
        else app_config.ENABLED_APPS,
        core_apps=list(core_apps.CORE_APPS),
        plan_limits_apps=plan is not None,
    )


def get_apps(db: Session, company_id: UUID) -> CompanyAppsResponse:
    return _apps_response(db, _company(db, company_id))


def set_apps(
    db: Session, company_id: UUID, installed_apps: list[str] | None
) -> CompanyAppsResponse:
    company = _company(db, company_id)
    try:
        company.installed_apps = core_apps.clean_installed_apps(installed_apps)
    except core_apps.InvalidAppId as exc:
        raise field_error("installed_apps", f"{exc}.") from exc
    safe_commit(db)
    db.refresh(company)
    return _apps_response(db, company)


# ── Payment details (invoice remittance) ──────────────────────────────────────

_PAYMENT_FIELDS = tuple(CompanyPaymentDetails.model_fields)


def get_payment_details(db: Session, company_id: UUID) -> CompanyPaymentDetails:
    return CompanyPaymentDetails.model_validate(_company(db, company_id))


def set_payment_details(
    db: Session, company_id: UUID, details: CompanyPaymentDetails
) -> CompanyPaymentDetails:
    """Replace every payment field: a field left out or blank is cleared."""
    company = _company(db, company_id)
    for name in _PAYMENT_FIELDS:
        value = clean_text(getattr(details, name))
        if name == "bank_swift_code" and value:
            value = value.upper().replace(" ", "")
        setattr(company, name, value)
    safe_commit(db)
    db.refresh(company)
    return CompanyPaymentDetails.model_validate(company)


def get_offline_settings(db: Session, company_id: UUID) -> CompanyOfflineSettings:
    return CompanyOfflineSettings.model_validate(_company(db, company_id))


def set_offline_settings(
    db: Session, company_id: UUID, settings: CompanyOfflineSettings
) -> CompanyOfflineSettings:
    company = _company(db, company_id)
    company.offline_allowed = settings.offline_allowed
    company.offline_max_days = settings.offline_max_days
    safe_commit(db)
    db.refresh(company)
    return CompanyOfflineSettings.model_validate(company)


def get_config_for_model(
    db: Session, company_id: UUID, model_code: str
) -> SequenceConfigItem:
    """Get sequence config for a specific model, with defaults."""

    defaults = {
        "po": ("PO", "", 5, "/", "yearly"),
        "so": ("SO", "", 5, "/", "yearly"),
        "bill": ("BILL", "", 4, "/", "yearly"),
        "rinv": ("RINV", "", 5, "/", "yearly"),
        "rbill": ("RBILL", "", 5, "/", "yearly"),
        "pay": ("PAY", "", 5, "/", "yearly"),
        "stm": ("STM", "", 5, "/", "yearly"),
        "misc": ("MISC", "", 5, "/", "yearly"),
        "invoice": ("", "", 3, "", "daily"),
    }

    config = (
        db.query(SequenceConfig)
        .filter(
            SequenceConfig.company_id == company_id,
            SequenceConfig.model_code == model_code,
        )
        .first()
    )

    if config:
        return SequenceConfigItem(
            prefix=config.prefix,
            suffix=config.suffix,
            padding=config.padding,
            separator=config.separator,
            reset_frequency=config.reset_frequency,
        )
    else:
        prefix, suffix, padding, separator, reset_freq = defaults.get(
            model_code, ("", "", 5, "/", "yearly")
        )
        return SequenceConfigItem(
            prefix=prefix,
            suffix=suffix,
            padding=padding,
            separator=separator,
            reset_frequency=reset_freq,
        )


def get_sequence_config(db: Session, company_id: UUID) -> SequenceNumberConfigResponse:
    """Get sequence configuration for all models for a company."""
    # model_codes = ["po", "so", "bill", "rinv", "rbill", "pay", "stm", "misc", "invoice"]
    return SequenceNumberConfigResponse(
        po=get_config_for_model(db, company_id, "po"),
        so=get_config_for_model(db, company_id, "so"),
        bill=get_config_for_model(db, company_id, "bill"),
        rinv=get_config_for_model(db, company_id, "rinv"),
        rbill=get_config_for_model(db, company_id, "rbill"),
        pay=get_config_for_model(db, company_id, "pay"),
        stm=get_config_for_model(db, company_id, "stm"),
        misc=get_config_for_model(db, company_id, "misc"),
        invoice=get_config_for_model(db, company_id, "invoice"),
    )


def update_sequence_config(
    db: Session, company_id: UUID, updates: SequenceNumberConfigUpdate
) -> SequenceNumberConfigResponse:
    """Update sequence configuration for specific models."""

    # Update each model's config if provided
    model_updates = [
        ("po", updates.po),
        ("so", updates.so),
        ("bill", updates.bill),
        ("rinv", updates.rinv),
        ("rbill", updates.rbill),
        ("pay", updates.pay),
        ("stm", updates.stm),
        ("misc", updates.misc),
        ("invoice", updates.invoice),
    ]

    for model_code, update_item in model_updates:
        if update_item:
            config = (
                db.query(SequenceConfig)
                .filter(
                    SequenceConfig.company_id == company_id,
                    SequenceConfig.model_code == model_code,
                )
                .first()
            )

            if config:
                config.prefix = update_item.prefix
                config.suffix = update_item.suffix
                config.padding = update_item.padding
                config.separator = update_item.separator
                config.reset_frequency = update_item.reset_frequency
            else:
                config = SequenceConfig(
                    company_id=company_id,
                    model_code=model_code,
                    prefix=update_item.prefix,
                    suffix=update_item.suffix,
                    padding=update_item.padding,
                    separator=update_item.separator,
                    reset_frequency=update_item.reset_frequency,
                )
                db.add(config)

    db.commit()
    return get_sequence_config(db, company_id)


def parse_template_tokens(
    template: str,
    count: int,
    year: int | None = None,
    month: int | None = None,
    day: int | None = None,
) -> str:
    """Interpolate {YEAR}, {MONTH}, {DAY}, {SEQ} tokens in a template string.

    Args:
        template: Template string with optional {YEAR}, {MONTH}, {DAY}, {SEQ:02d} placeholders
        count: Sequence counter to use for {SEQ}
        year: Year for {YEAR} (default: current year)
        month: Month for {MONTH} (default: current month)
        day: Day for {DAY} (default: current day)

    Returns:
        Interpolated string with all tokens replaced
    """
    if year is None:
        year = datetime.now().year
    if month is None:
        month = datetime.now().month
    if day is None:
        day = datetime.now().day

    result = template

    # Replace {YEAR}, {MONTH}, {DAY} with zero-padded values
    result = result.replace("{YEAR}", f"{year:04d}")
    result = result.replace("{MONTH}", f"{month:02d}")
    result = result.replace("{DAY}", f"{day:02d}")

    # Replace {SEQ:XYZd} format (e.g., {SEQ:05d}) with padded count
    # If no format specifier, default to no padding
    seq_pattern = r"\{SEQ(?::(\d+)d)?\}"

    def replace_seq(match):
        format_spec = match.group(1)
        if format_spec:
            padding = int(format_spec)
            return f"{count:0{padding}d}"
        return str(count)

    result = re.sub(seq_pattern, replace_seq, result)
    return result
