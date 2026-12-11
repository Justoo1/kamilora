import uuid

import pytest

from core.config import config
from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture(autouse=True)
def _default_feature_sop_reviewer_off(monkeypatch):
    """Every sop_tracker test assumes FEATURE_SOP_REVIEWER is off unless it
    opts in explicitly (see test_versions_reviewer.py's reviewer_feature_on
    fixture).

    Without this, the whole suite's behavior silently depends on a
    developer's local backend/.env — e.g. someone flips the flag on to try
    the reviewer feature by hand, and every unrelated submit/approve test in
    this module starts failing because submit_version() now routes through
    `in_review` instead of `inqueue`. Pinning it here keeps the suite
    deterministic regardless of ambient environment config.
    """
    monkeypatch.setattr(config, "FEATURE_SOP_REVIEWER", False)


@pytest.fixture(scope="module")
def seeded_company(db):
    from api.v1.company.models import Company

    existing = (
        db.query(Company).filter(Company.company_name == "Kamilora Test Tenant").first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_sop_user(
    client, db, seeded_company, *, fixture_slug: str, groups: list[tuple[str, str]]
):
    """Register a verified user, link them to seeded_company, and assign every
    (app_name, group_name) tuple in ``groups``."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"sop_{fixture_slug}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)

    user.company_id = seeded_company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name,
                SecurityGroup.name == group_name,
            )
            .first()
        )
        assert group is not None, (
            f"({app_name}, {group_name}) should be auto-synced at startup"
        )
        db.add(
            UserGroup(user_id=user.id, group_id=group.id, company_id=seeded_company.id)
        )

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


# ── Role fixtures ───────────────────────────────────────────────────────────
# Each preserves the original sop_<role>_headers test-API contract. The four
# sub-apps (sop_documents / sop_versions / sop_readings / sop_configuration,
# fifteen groups) collapsed into one `sop_tracker` app: a five-group base
# ladder plus two opt-in add-ons. See
# backend/app/api/v1/sop_tracker/permissions.py for the full registry.


@pytest.fixture
def sop_user_headers(client, db, seeded_company):
    """Everyday staff user: read the corpus, author documents and revisions,
    submit for approval, handle their own readings. No delete, no config, no
    reading-group administration."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="user",
        groups=[("sop_tracker", "Document User")],
    )
    return _login(client, creds)


@pytest.fixture
def sop_admin_headers(client, db, seeded_company):
    """SOP administrator: the whole module including configuration and reading
    groups. Authors versions (submit); approval is owner-based, so this user
    approves only documents it owns (it is not a platform admin)."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="admin",
        groups=[("sop_tracker", "Document Admin")],
    )
    return _login(client, creds)


@pytest.fixture
def sop_admin_approver_headers(client, db, seeded_company):
    """SOP administrator who also holds the SOP Approver add-on: may approve,
    including a version of a document they own and signed as author. Approval
    needs the approve right; owning the document is not enough."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="admin_approver",
        groups=[("sop_tracker", "Document Admin"), ("sop_tracker", "SOP Approver")],
    )
    return _login(client, creds)


@pytest.fixture
def sop_reading_admin_headers(client, db, seeded_company):
    """Add-on composition: a plain Document User handed the Reading Admin
    add-on. Exercises that verbs union across groups."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="reading_admin",
        groups=[("sop_tracker", "Document User"), ("sop_tracker", "Reading Admin")],
    )
    return _login(client, creds)


@pytest.fixture
def sop_reviewer_headers(client, db, seeded_company):
    """Add-on composition: a plain Document User handed the SOP Reviewer
    add-on. Only meaningful in tests that also enable FEATURE_SOP_REVIEWER —
    see test_versions_reviewer.py."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="reviewer",
        groups=[("sop_tracker", "Document User"), ("sop_tracker", "SOP Reviewer")],
    )
    return _login(client, creds)


def _make_is_admin_user(client, db, seeded_company, *, fixture_slug: str):
    """Register a verified user, link them to seeded_company, and set
    ``user.is_admin = True``. Platform admins bypass every permission guard
    and every service-level row rule."""

    email = f"sop_{fixture_slug}_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)
    user.company_id = seeded_company.id
    user.is_admin = True
    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


@pytest.fixture
def sop_super_user_headers(client, db, seeded_company):
    """Platform admin (``user.is_admin = True``). The old SOP Super User role
    retired into the global is_admin flag; the old ``configure`` verb retired
    with it. Tests that exercise admin-bypass paths use this fixture."""
    creds = _make_is_admin_user(client, db, seeded_company, fixture_slug="super")
    return _login(client, creds)


@pytest.fixture
def sop_viewer_headers(client, db, seeded_company):
    """External reader: row-scoped to docs they're externally invited to."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="viewer",
        groups=[("sop_tracker", "Document Reader External")],
    )
    return _login(client, creds)


@pytest.fixture
def sop_archivist_headers(client, db, seeded_company):
    """Reads documents + holds the ``archive`` verb."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="archivist",
        groups=[("sop_tracker", "Document Archivist")],
    )
    return _login(client, creds)


@pytest.fixture
def sop_emp_headers(client, db, seeded_company):
    """Internal-only reader: row-scoped to is_internal=True doc types."""
    creds = _make_sop_user(
        client,
        db,
        seeded_company,
        fixture_slug="emp",
        groups=[("sop_tracker", "Document Reader Internal")],
    )
    return _login(client, creds)


# ── Chatter/synapse notification assertions ─────────────────────────────────
# SOP notifications now ride on chatter: a Message posted to the record's
# thread, with a MessageNotification per mentioned recipient. These helpers
# replace the old `db.query(Notification)...` assertions.


def chatter_messages(db, *, res_model, res_id, body_contains=None):
    """Return chatter Messages on a record's thread (optionally body-filtered)."""
    from api.v1.chatter.models import Message

    q = db.query(Message).filter(
        Message.res_model == res_model, Message.res_id == res_id
    )
    if body_contains is not None:
        q = q.filter(Message.body.like(f"%{body_contains}%"))
    return q.all()


def notified_users(db, *, res_model, res_id, body_contains=None):
    """Return the set of user_ids notified (MessageNotification) for messages on
    the given record thread."""
    from api.v1.chatter.models import MessageNotification

    msgs = chatter_messages(
        db, res_model=res_model, res_id=res_id, body_contains=body_contains
    )
    if not msgs:
        return set()
    rows = (
        db.query(MessageNotification.user_id)
        .filter(MessageNotification.message_id.in_([m.id for m in msgs]))
        .all()
    )
    return {r[0] for r in rows}


def grant_sop_group(db, user_id, group_name: str = "Document User"):
    """Give a user a sop_tracker role.

    Needed by every fixture that assigns readings. A user with NO sop_tracker
    group cannot read anything — require_sop_any demands at least one group on
    the app, so /readings/me/ and every document 403 for them — which means a
    reading created for them is permanently undischargeable. Reading creation
    now refuses those, so a fixture that models a reader has to model one who
    can actually read.
    """
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    g = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "sop_tracker",
            SecurityGroup.name == group_name,
        )
        .first()
    )
    assert g is not None, f"{group_name} should be synced at startup"
    existing = (
        db.query(UserGroup)
        .filter(UserGroup.user_id == user_id, UserGroup.group_id == g.id)
        .first()
    )
    if existing is None:
        from api.v1.users.models import User

        u = db.query(User).filter(User.id == user_id).first()
        db.add(UserGroup(user_id=user_id, group_id=g.id, company_id=u.company_id))
        db.commit()
