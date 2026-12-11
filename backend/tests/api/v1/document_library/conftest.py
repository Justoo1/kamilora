"""Fixtures for the Document Library suite.

People are built straight in the database (``create_verified_user``) with the
exact security groups a test needs:

* a library role — ``Document Reader`` / ``Manager`` / ``Admin``;
* "team" groups — plain security groups a test grants on a folder, standing in
  for QA Auditor / QA Lead in the real tree. Each fixture call makes a fresh,
  uniquely named group so tests sharing the session database never see each
  other's grants.

Records to link documents to are HR employees: a stable, already
Chatter-registered model (``hr/models.py``), registered here as a link target
for the duration of a test — the production registrations (QADM) come in a
later phase.
"""

import uuid

import pytest

from api.v1.document_library import registry
from tests.helpers.users import bearer_for_email, create_verified_user

BASE = "/document_library"


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

    existing = db.query(Company).first()
    if existing:
        return existing
    company = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _group(db, *, app_name: str, name: str):
    from api.v1.security_groups.models import SecurityGroup

    group = db.query(SecurityGroup).filter_by(app_name=app_name, name=name).first()
    assert group is not None, f"'{name}' ({app_name}) should be synced at startup"
    return group


@pytest.fixture
def make_team(db, seeded_company):
    """A fresh security group to grant on folders."""
    from api.v1.security_groups.models import SecurityGroup

    def _make(label: str = "Team"):
        group = SecurityGroup(
            company_id=seeded_company.id,
            name=f"{label} {uuid.uuid4().hex[:6]}",
            app_name="dl_test_team",
            permissions="read",
        )
        db.add(group)
        db.commit()
        db.refresh(group)
        return group

    return _make


@pytest.fixture
def make_user(db, seeded_company):
    """``make_user(role="Document Reader", teams=[group], hr="Employee User")``."""
    from api.v1.security_groups.models import UserGroup
    from api.v1.user_profiles.models import UserProfile

    def _make(
        *,
        role: str | None = "Document Reader",
        teams=(),
        hr: str | None = None,
        full_name: str = "Test Person",
    ):
        email = f"dl_{uuid.uuid4().hex[:10]}@test.com"
        user = create_verified_user(db, email=email, company_id=seeded_company.id)
        profile = db.query(UserProfile).filter_by(user_id=user.id).first()
        if profile is not None:
            profile.full_name = full_name
        groups = list(teams)
        if role:
            groups.append(_group(db, app_name="document_library", name=role))
        if hr:
            groups.append(_group(db, app_name="hr_employees", name=hr))
        for group in groups:
            db.add(
                UserGroup(
                    user_id=user.id, group_id=group.id, company_id=seeded_company.id
                )
            )
        db.commit()
        return {"id": user.id, "email": email, "headers": bearer_for_email(email)}

    return _make


@pytest.fixture
def manager(make_user):
    return make_user(role="Document Manager", full_name="Morgan Manager")


@pytest.fixture
def doc_admin(make_user):
    return make_user(role="Document Admin", full_name="Ada Admin")


@pytest.fixture
def make_folder(client, manager):
    """A top-level folder (unique name) with ``grants`` = [(group, level)]."""

    def _make(grants=(), name: str | None = None):
        created = client.post(
            f"{BASE}/folders",
            json={"name": name or f"Folder {uuid.uuid4().hex[:8]}"},
            headers=manager["headers"],
        )
        assert created.status_code == 201, created.text
        folder = created.json()
        if grants:
            response = client.put(
                f"{BASE}/folders/{folder['id']}/access",
                json={
                    "inherit_access": False,
                    "entries": [
                        {"group_id": str(g.id), "level": level} for g, level in grants
                    ],
                },
                headers=manager["headers"],
            )
            assert response.status_code == 200, response.text
        return folder

    return _make


def pdf(text: bytes = b"hello") -> bytes:
    """A tiny file libmagic reads as PDF, carrying ``text`` so two of them
    differ. The library takes Word, Excel and PDF only."""
    return b"%PDF-1.4\n%" + text + b"\n%%EOF\n"


def docx_bytes(text: str = "Protocol") -> bytes:
    import io

    import docx

    document = docx.Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def xlsx_bytes() -> bytes:
    import io

    import openpyxl

    workbook = openpyxl.Workbook()
    workbook.active.append(["Animal", "Weight"])
    workbook.active.append(["1001", 20.5])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def upload(client, headers, folder_id, *, name="report.pdf", content=None, **form):
    content = pdf() if content is None else content
    data = {"folder_id": str(folder_id), **form}
    return client.post(
        f"{BASE}/documents",
        data=data,
        files={"file": (name, content, "application/octet-stream")},
        headers=headers,
    )


@pytest.fixture
def link_target():
    """Register HR employees as a link target for one test. The returned dict
    drives the callbacks: set ``study`` / ``locked`` to change what the
    library is told about a record."""
    state: dict = {"study": None, "locked": None}
    registry.register_link_target(
        "employees",
        edit_actions=("update",),
        study_of=lambda _db, _id: state["study"],
        locked_reason=lambda _db, _id: state["locked"],
    )
    yield state
    registry.LINK_TARGETS.pop("employees", None)


@pytest.fixture
def employee(client, make_user):
    admin = make_user(role=None, hr="Employee Admin")
    response = client.post(
        "/hr/employees",
        json={
            "first_name": "Lin",
            "last_name": f"Ked{uuid.uuid4().hex[:4]}",
            "job_title": "Analyst",
            "work_email": f"lin_{uuid.uuid4().hex[:6]}@test.com",
        },
        headers=admin["headers"],
    )
    assert response.status_code in (200, 201), response.text
    return {**response.json(), "admin": admin}
