"""Every module's per-company defaults, for one company.

Startup tops up every company through each module's own ``seed_*_defaults``
(``core/app.py``). A company made while the server runs (a school signing up,
Phase 15) needs the same set at once, or it would have no document sequences,
chart of accounts or warehouse until the next restart. This is that set, in
the order the seeds depend on each other: sequences first, accounts before
products (product categories point at stock accounts), inventory after
products (its warehouse uses their units).

A module that adds a per-company seed adds it here as well as to startup;
``tests/core/test_company_seeds.py`` makes a company and checks the result.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session


def seed_one_company(db: Session, company_id: UUID) -> None:
    from api.v1.accounting.seed import seed_accounting_for_company
    from api.v1.chatter.seed import seed_chatter_for_company
    from api.v1.company.models import Company
    from api.v1.crm.seed import seed_crm_for_company
    from api.v1.deviation_tracker.services.lookups import (
        seed_glp_subsections_for_company,
    )
    from api.v1.environmental.seed import seed_environmental_for_company
    from api.v1.inventory.seed import seed_inventory_for_company
    from api.v1.maintenance.seed import seed_maintenance_for_company
    from api.v1.payroll.seed import seed_payroll_for_company
    from api.v1.products.seed import seed_products_for_company
    from api.v1.qadm.document_links import seed_quality_assurance_folder
    from api.v1.qadm.services.audit_types import seed_audit_types_for_company
    from api.v1.sales.seed import seed_sales_for_company
    from api.v1.sequences.seed import seed_sequences_for_company
    from api.v1.study_radar.seed import seed_study_radar_for_company
    from api.v1.substance_tracker.seed import seed_substance_tracker_for_company
    from api.v1.test_management.seed import seed_test_management_for_company
    from api.v1.veterinary.seed import seed_veterinary_for_company

    company = db.get(Company, company_id)
    if company is None:
        raise ValueError(f"No company {company_id}")

    seed_sequences_for_company(db, company_id)
    db.commit()
    seed_accounting_for_company(db, company_id, company.company_name)
    seed_products_for_company(db, company_id)
    seed_inventory_for_company(db, company_id)
    seed_study_radar_for_company(db, company_id)
    seed_substance_tracker_for_company(db, company_id)
    seed_test_management_for_company(db, company_id)
    seed_audit_types_for_company(db, company_id)
    seed_quality_assurance_folder(db, company_id)
    seed_glp_subsections_for_company(db, company_id)
    seed_environmental_for_company(db, company_id, commit=False)
    seed_sales_for_company(db, company_id)
    seed_crm_for_company(db, company_id)
    seed_chatter_for_company(db, company_id)
    seed_maintenance_for_company(db, company_id)
    seed_veterinary_for_company(db, company_id)
    seed_payroll_for_company(db, company_id)
    db.commit()
