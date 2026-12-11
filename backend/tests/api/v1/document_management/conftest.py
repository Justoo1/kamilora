"""Fixtures for the Document Management tests.

Every role is a real user in a real security group, never an admin — an
admin bypasses every permission check and so proves only that a route
exists. The tenant is this module's own so template bindings (unique per
company) cannot collide with another suite's.
"""

from __future__ import annotations

import io
import json
import uuid
from datetime import date
from decimal import Decimal

import pytest
from docx import Document

from tests.helpers.users import bearer_for_email, create_verified_user

BASE = "/document_management"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PASSWORD = "TestPassword123!"

#: A tiny but genuinely valid 1x1 PNG as the signature pad emits it.
SIGNATURE_IMAGE = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0l"
    "EQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


# ── Users and tenants ───────────────────────────────────────────────────────


def make_role_user(client, db, company, *, groups, full_name=None):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.user_profiles.models import UserProfile

    email = f"dm_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, password=PASSWORD)
    db.refresh(user)
    user.company_id = company.id
    if full_name:
        profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
        if profile is None:
            profile = UserProfile(user_id=user.id, company_id=company.id)
            db.add(profile)
        profile.full_name = full_name

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        assert group is not None, f"({app_name}, {group_name}) should be auto-synced"
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))

    db.commit()
    db.refresh(user)
    return {"email": email, "password": PASSWORD, "user_id": str(user.id)}


def login(client, creds):
    return bearer_for_email(creds["email"])


def make_company(db, label):
    from api.v1.company.models import Company
    from api.v1.deviation_tracker.services.lookups import (
        seed_glp_subsections_for_company,
    )
    from api.v1.sequences.seed import seed_sequences_for_company

    company = Company(id=uuid.uuid4(), company_name=f"{label} {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    db.refresh(company)
    seed_sequences_for_company(db, company.id)
    seed_glp_subsections_for_company(db, company.id)
    db.commit()
    return company


@pytest.fixture
def dm_company(db):
    return make_company(db, "Documents Test")


@pytest.fixture
def other_company(db):
    return make_company(db, "Documents Other")


def role(client, db, company, *group_names, app="document_management", full_name=None):
    creds = make_role_user(
        client,
        db,
        company,
        groups=[(app, name) for name in group_names],
        full_name=full_name,
    )
    return {"headers": login(client, creds), **creds}


@pytest.fixture
def manager(client, db, dm_company):
    return role(
        client, db, dm_company, "Document Management Manager", full_name="Mia Manager"
    )


@pytest.fixture
def verifier(client, db, dm_company):
    return role(
        client, db, dm_company, "Document Management Formulation Sheet Verifier"
    )


@pytest.fixture
def reader(client, db, dm_company):
    return role(client, db, dm_company, "Document Management User")


@pytest.fixture
def other_tenant_manager(client, db, other_company):
    """Every right, in a different company. A 404 from here is about tenancy."""
    return role(
        client,
        db,
        other_company,
        "Document Management Manager",
        "Document Management Formulation Sheet Verifier",
    )


# ── Word files ──────────────────────────────────────────────────────────────


def make_docx(lines: list[str]) -> bytes:
    """A `.docx` with one paragraph per line, each written as a single run so
    docxtpl sees every tag whole (Word itself may split a typed tag)."""
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def paragraphs(docx_bytes: bytes) -> list[str]:
    return [p.text for p in Document(io.BytesIO(docx_bytes)).paragraphs]


def inline_image_count(docx_bytes: bytes) -> int:
    return len(Document(io.BytesIO(docx_bytes)).inline_shapes)


def upload(
    client,
    headers,
    *,
    entity,
    discriminator,
    data,
    name=None,
    file_name="t.docx",
    tag_map=None,
    record=None,
):
    """POST a template. `tag_map` is the Variables panel's answers, sent as
    the form sends them (JSON); `record` the record picked after the model."""
    form = {"entity": entity, "discriminator": discriminator}
    if name:
        form["name"] = name
    if tag_map is not None:
        form["tag_map"] = json.dumps(tag_map)
    if record is not None:
        form["sample_record_id"] = str(record)
    return client.post(
        f"{BASE}/templates",
        headers=headers,
        data=form,
        files={"file": (file_name, data, DOCX_MIME)},
    )


# ── Study Radar, Partners, Sales, Substance Tracker rows (read by the exports) ──


def make_study(
    db,
    company,
    *,
    number="S00042",
    title="Rat toxicology, 28 day",
    sponsor=None,
    director_id=None,
    base_value="10000",
    change_orders=(),
    order_number="SO0007",
):
    """A study with a sponsor, a sales order, financials and change orders.

    `change_orders` is a list of (name, status, [(description, price), …]).
    The financials are written the way Study Radar keeps them: study value =
    base + approved change orders.
    """
    from api.v1.sales.models import SaleOrder
    from api.v1.study_radar.models import (
        ChangeOrderStatus,
        Study,
        StudyChangeOrder,
        StudyChangeOrderLine,
        StudyFinancials,
    )

    sale_order = None
    if order_number and sponsor is not None:
        sale_order = SaleOrder(
            company_id=company.id,
            name=order_number,
            partner_id=sponsor.id,
            date_order=date(2026, 1, 15),
        )
        db.add(sale_order)
        db.flush()

    study = Study(
        company_id=company.id,
        study_number=number,
        title=title,
        sponsor_id=sponsor.id if sponsor else None,
        client_id=sponsor.id if sponsor else None,
        sale_order_id=sale_order.id if sale_order else None,
        study_director_id=director_id,
    )
    db.add(study)
    db.flush()

    approved_total = Decimal("0")
    for name, status, lines in change_orders:
        order = StudyChangeOrder(
            company_id=company.id,
            study_id=study.id,
            name=name,
            status=ChangeOrderStatus(status),
            total_value=sum((Decimal(str(p)) for _, p in lines), Decimal("0")),
        )
        if status == "approved":
            order.approved_by_id = director_id
            from datetime import UTC, datetime

            order.approved_at = datetime.now(UTC)
            approved_total += order.total_value
        db.add(order)
        db.flush()
        for sequence, (description, price) in enumerate(lines, start=1):
            db.add(
                StudyChangeOrderLine(
                    company_id=company.id,
                    change_order_id=order.id,
                    description=description,
                    price=Decimal(str(price)),
                    sequence=sequence * 10,
                )
            )

    db.add(
        StudyFinancials(
            company_id=company.id,
            study_id=study.id,
            base_study_value=Decimal(base_value),
            change_order_value=approved_total,
            study_value=Decimal(base_value) + approved_total,
        )
    )
    db.commit()
    db.refresh(study)
    return study


def make_sponsor(db, company, *, name="Deciphera Pharmaceuticals"):
    from api.v1.partners.models import Partner, PartnerType

    partner = Partner(
        company_id=company.id,
        name=name,
        partner_type=PartnerType.company,
        is_customer=True,
        address_line1="200 Smith Street",
        address_line2="Suite 9",
        city="Waltham",
        country="United States",
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def make_substance(db, company, study, *, kind, number, name, batch=None, expires=None):
    from api.v1.substance_tracker.domain.custody import SubstanceKind
    from api.v1.substance_tracker.models import Substance, SubstanceStudyLink

    substance = Substance(
        company_id=company.id,
        kind=SubstanceKind(kind),
        number=number,
        barcode=uuid.uuid4().hex[:14],
        name=name,
        batch_lot_number=batch,
        expiration_date=expires,
    )
    db.add(substance)
    db.flush()
    db.add(
        SubstanceStudyLink(
            company_id=company.id, substance_id=substance.id, study_id=study.id
        )
    )
    db.commit()
    return substance


@pytest.fixture
def sponsor(db, dm_company):
    return make_sponsor(db, dm_company)


@pytest.fixture
def study(db, dm_company, sponsor, manager):
    import uuid as _uuid

    return make_study(
        db,
        dm_company,
        sponsor=sponsor,
        director_id=_uuid.UUID(manager["user_id"]),
        change_orders=[
            (
                "CO-1",
                "approved",
                [("Extra histology", "1500"), ("Second necropsy", "250.5")],
            ),
            ("CO-2", "draft", [("Not yet agreed", "9999")]),
            ("CO-3", "approved", [("Added PK sampling", "800")]),
        ],
    )


@pytest.fixture
def substances(db, dm_company, study):
    return [
        make_substance(
            db,
            dm_company,
            study,
            kind="test_article",
            number="TA-200224-01",
            name="Diclofenac sodium",
            batch="BCCB7633",
            expires=date(2027, 2, 24),
        ),
        make_substance(
            db,
            dm_company,
            study,
            kind="test_article",
            number="TA-200430-01",
            name="DP-9004",
            batch="LOT-9",
            expires=None,
        ),
        make_substance(
            db,
            dm_company,
            study,
            kind="reagent",
            number="RG-2001",
            name="0.5% methylcellulose",
            expires=date(2026, 12, 31),
        ),
        make_substance(
            db,
            dm_company,
            study,
            kind="veterinary",
            number="VM-1",
            name="Ketamine",
        ),
    ]


def edit(
    client,
    headers,
    template_id,
    *,
    data=None,
    file=None,
    file_name="t.docx",
    tag_map=None,
):
    """PATCH a template from its form: form fields, and a file when given."""
    files = {"file": (file_name, file, DOCX_MIME)} if file is not None else None
    form = dict(data or {})
    if tag_map is not None:
        form["tag_map"] = json.dumps(tag_map)
    return client.patch(
        f"{BASE}/templates/{template_id}", headers=headers, data=form, files=files
    )
