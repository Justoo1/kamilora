"""A company's payroll starting point: settings with the Ghana rates and the
2024 GRA monthly PAYE bands.

Called from ``company/services.py`` when a company is created, by the
migration that added payroll (for the companies that already existed), and
on first read of the settings (``services/settings.py::get_settings_row``)
as a backstop. Only ever adds: an existing settings row or band set is left
exactly as it is.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.accounting.models import Account

from .calculation import GRA_2024_BANDS
from .models import PaySettings, PayTaxBand, PayTaxBandSet

GRA_2024_EFFECTIVE = date(2024, 1, 1)
GRA_2024_NAME = "GRA monthly bands 2024"
SALARIES_ACCOUNT_CODE = "5100"


def seed_tax_bands(db: Session, company_id: UUID) -> PayTaxBandSet | None:
    """The 2024 GRA monthly bands, unless the company has any band set."""
    exists = (
        db.query(PayTaxBandSet.id)
        .filter(PayTaxBandSet.company_id == company_id)
        .first()
    )
    if exists is not None:
        return None
    band_set = PayTaxBandSet(
        company_id=company_id,
        effective_from=GRA_2024_EFFECTIVE,
        name=GRA_2024_NAME,
        notes="Resident individuals, monthly chargeable income.",
    )
    for index, band in enumerate(GRA_2024_BANDS):
        band_set.bands.append(
            PayTaxBand(
                company_id=company_id,
                sequence=index,
                width=band.width,
                rate=band.rate,
            )
        )
    db.add(band_set)
    db.flush()
    return band_set


def new_settings(db: Session, company_id: UUID) -> PaySettings:
    salaries = (
        db.query(Account.id)
        .filter(Account.company_id == company_id, Account.code == SALARIES_ACCOUNT_CODE)
        .scalar()
    )
    row = PaySettings(
        company_id=company_id,
        ssnit_enabled=True,
        paye_enabled=True,
        ssnit_employee_rate=Decimal("5.50"),
        ssnit_employer_rate=Decimal("13.00"),
        ssnit_tier1_rate=Decimal("13.50"),
        ssnit_tier2_rate=Decimal("5.00"),
        ssnit_cap=None,
        salaries_expense_account_id=salaries,
    )
    db.add(row)
    db.flush()
    return row


def seed_payroll_for_company(db: Session, company_id: UUID) -> None:
    """Settings and the default tax bands, whichever the company lacks.
    Flushes; the caller commits."""
    have = db.query(PaySettings.id).filter(PaySettings.company_id == company_id).first()
    if have is None:
        new_settings(db, company_id)
    seed_tax_bands(db, company_id)
