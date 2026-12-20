import os
import uuid

# ── Test database — hard override so the container's DATABASE_URL is replaced.
# Derives kamilora_test_db from the real DB URL so host/port/credentials stay in sync.
_prod_url = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://kamilora_user:kamilora_pass@db:5432/kamilora_db",
)
_prod_async_url = os.environ.get(
    "ASYNC_DATABASE_URL",
    "postgresql+asyncpg://kamilora_user:kamilora_pass@db:5432/kamilora_db",
)

# Under pytest-xdist each worker is a separate process; give each its own
# physical database, named for this run (xdist's test-run id, shared by all of
# a run's workers) so a later run can tell this run's databases from the
# leftovers of a killed one.
_worker_id = os.environ.get("PYTEST_XDIST_WORKER", "")
_run_id = os.environ.get("PYTEST_XDIST_TESTRUNUID", uuid.uuid4().hex)[:12]
_test_db_name = (
    f"kamilora_test_db_{_run_id}_{_worker_id}"
    if _worker_id
    else f"kamilora_test_db_{_run_id}"
)

TEST_DATABASE_URL = _prod_url.rsplit("/", 1)[0] + f"/{_test_db_name}"
TEST_ASYNC_DATABASE_URL = _prod_async_url.rsplit("/", 1)[0] + f"/{_test_db_name}"

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ASYNC_DATABASE_URL"] = TEST_ASYNC_DATABASE_URL
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-testing-only")

# Required at import time by app.core.config's fail-fast validator.
from cryptography.fernet import Fernet as _Fernet  # noqa: E402

os.environ.setdefault("ENCRYPTION_KEY", _Fernet.generate_key().decode())
os.environ.setdefault("CELERY_BROKER_URL", "amqp://guest:guest@localhost:5672//")
os.environ.setdefault("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
# Notification emails follow Settings → Technical → Email Configuration, off by
# default in production; on here so the notification tests see what is sent.
os.environ["EMAIL_NOTIFICATIONS_DEFAULT"] = "true"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["CSRF_ENABLED"] = (
    "false"  # disable CSRF for existing tests; test_csrf.py enables it per-test
)
# Email-OTP login off: hundreds of fixtures log in through /auth/token and need
# tokens straight back. test_login_otp.py switches it on per test.
os.environ["LOGIN_OTP_ENABLED"] = "false"
os.environ["SELF_REGISTRATION_ENABLED"] = "true"
os.environ.setdefault(
    "ENV", "development"
)  # Use DevelopmentConfig so HSTS is disabled in tests
# Bcrypt is deliberately slow, and nearly every auth-dependent fixture hashes
# or verifies a password — drop to bcrypt's minimum cost factor in tests so
# that doesn't dominate the suite's runtime. See core/config.py.
os.environ.setdefault("BCRYPT_ROUNDS", "4")

# The test database is a copy of a template that holds the schema.
#
# Building the schema is ~1,600 CREATE statements and took about a minute per
# xdist worker — every worker built its own, at the same time, against the same
# Postgres. Now the schema is built once, into `kamilora_test_tpl_<fingerprint>`,
# and each worker's database is `CREATE DATABASE ... TEMPLATE` of it, which
# Postgres does in a few seconds. The fingerprint is a hash of the DDL the
# models produce, so the template is rebuilt the moment a model changes and
# reused, across runs, while none does.
#
# Building, cloning and the clean-up of leftovers happen under one Postgres
# advisory lock, so workers take turns rather than racing. Run with
# TEST_DB_REBUILD_TEMPLATE=1 to force a fresh template.
import hashlib  # noqa: E402

from sqlalchemy import Enum as _SAEnum  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.dialects import postgresql as _pg  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

_admin_url = _prod_url.rsplit("/", 1)[0] + "/postgres"
_TEMPLATE_LOCK = 0x7E57_DB  # pg_advisory_lock key: one builder or cloner at a time


def _schema_fingerprint(metadata) -> str:
    """A hash of every table's, index's and enum's DDL."""
    dialect = _pg.dialect()
    digest = hashlib.sha256()
    for table in sorted(metadata.tables.values(), key=lambda t: t.name):
        digest.update(str(CreateTable(table).compile(dialect=dialect)).encode())
        for index in sorted(table.indexes, key=lambda i: i.name or ""):
            digest.update(str(CreateIndex(index).compile(dialect=dialect)).encode())
        for column in table.columns:
            if isinstance(column.type, _SAEnum):
                digest.update(f"{column.type.name}:{column.type.enums}".encode())
    return digest.hexdigest()[:16]


def _database_names(conn, pattern: str) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            text("SELECT datname FROM pg_database WHERE datname LIKE :p"),
            {"p": pattern},
        )
    ]


def _unused(conn, name: str) -> bool:
    return not conn.execute(
        text("SELECT 1 FROM pg_stat_activity WHERE datname = :n LIMIT 1"), {"n": name}
    ).first()


def _prepare_test_database() -> None:
    from core.model import Base
    from core.model_loader import auto_import_models

    auto_import_models("api.v1")  # register every model with Base.metadata
    template = f"kamilora_test_tpl_{_schema_fingerprint(Base.metadata)}"

    admin = create_engine(_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _TEMPLATE_LOCK})
        try:
            # Leftovers: test databases of other runs that nothing is connected
            # to (a killed run never reaches its teardown), half-built
            # templates, and templates for a schema that has since changed.
            # Never this run's own databases: a sibling worker's may exist and
            # not be connected to yet.
            stale = [
                name
                for name in _database_names(conn, "kamilora_test_db%")
                if _run_id not in name
            ] + [
                name
                for name in _database_names(conn, "kamilora_test_tpl_%")
                if name != template
            ]
            if os.environ.get("TEST_DB_REBUILD_TEMPLATE") == "1":
                stale.append(template)
            for name in stale:
                if _unused(conn, name):
                    conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))

            if not _database_names(conn, template):
                # Built under another name and renamed when complete, so a run
                # killed halfway never leaves a template that looks finished.
                building = f"kamilora_test_tplbuild_{uuid.uuid4().hex[:12]}"
                conn.execute(text(f'CREATE DATABASE "{building}"'))
                build_engine = create_engine(
                    _prod_url.rsplit("/", 1)[0] + f"/{building}"
                )
                # A fresh database: no need to ask, table by table, what exists.
                Base.metadata.create_all(bind=build_engine, checkfirst=False)
                build_engine.dispose()
                conn.execute(
                    text(f'ALTER DATABASE "{building}" RENAME TO "{template}"')
                )

            conn.execute(
                text(f'CREATE DATABASE "{_test_db_name}" TEMPLATE "{template}"')
            )
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _TEMPLATE_LOCK})
    admin.dispose()


_prepare_test_database()

from unittest.mock import patch  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from core.security import generate_otp  # noqa: E402

_COOKIE = "kamilora_refresh_token"


def doc_type_sequence_id(db, company_id, code_prefix="SOP"):
    """A Sequence id for a hand-built sop_tracker DocumentType.

    ``sop_document_types.sequence_id`` is NOT NULL (migration 4c5d6e7f8a9b) and
    ``sop_tracker/services/documents.py`` numbers documents from it. Tests that
    mint a document type directly bypass ``create_document_type``, which is what
    provisions one — so they call this instead.
    """
    from api.v1.sop_tracker.services.document_types import document_type_sequence

    return document_type_sequence(db, company_id, code_prefix).id


@pytest.fixture(scope="session")
def app():
    """Create the FastAPI app once for the entire test session.

    Runs against this worker's own test database (a copy of the schema
    template, made at import time) and drops it afterwards, so tests never
    touch the real database. The schema must exist before `from main import
    app`, because create_app() calls sync_security_groups(db) at startup.
    """
    # The schema came with the database (a copy of the template), so there is
    # nothing to build here.
    from main import app as fastapi_app  # now safe: tables exist for startup

    from core.db import engine

    yield fastapi_app
    # Release this process's pooled connections before the database goes.
    engine.dispose()
    # Dropping the database takes its tables with it; FORCE ends any connection
    # a test left open, which used to deadlock a table-by-table drop.
    with create_engine(_admin_url, isolation_level="AUTOCOMMIT").begin() as admin_conn:
        admin_conn.execute(
            text(f'DROP DATABASE IF EXISTS "{_test_db_name}" WITH (FORCE)')
        )


@pytest.fixture(scope="session")
def client(app):
    """Single TestClient reused across the session. The one client that runs
    the app's lifespan; every other client is a `fresh_client`
    (tests/helpers/clients.py says why)."""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def isolated_client(app):
    """
    A fresh TestClient with no persistent cookies.
    Use this for tests that need to verify behaviour when no session cookie
    is present, so they are not affected by cookies from the shared client.
    """
    from tests.helpers.clients import fresh_client

    c = fresh_client(app)
    yield c
    c.close()


@pytest.fixture(scope="session")
def db(app):
    """Database session for querying state during tests."""
    from core.db import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        # Roll back any open transaction before close() so the underlying
        # connection isn't returned to the pool as `idle in transaction`.
        # An idle-in-transaction connection holds row locks and deadlocks
        # against the session-end DROP TABLE in the app fixture.
        session.rollback()
        session.close()


@pytest.fixture(autouse=True)
def _no_real_email():
    """No test reaches Resend, however the sender was imported.

    `mock_send_email` patches the name the Celery task uses; sales, Study
    Radar notifications and Synapse import `send_email` themselves, so their
    tests were making real HTTP calls to Resend (refused for the test key).
    This stops the one call every path ends in. Tests that assert on email
    keep patching their own name, which still sees the call.
    """
    with patch("resend.Emails.send") as send:
        yield send


@pytest.fixture(autouse=True)
def mock_send_email(mock_send_email_fn):
    """Auto-use the email mock so no real emails are sent in any test."""
    yield mock_send_email_fn


@pytest.fixture
def mock_send_email_fn():
    """Patch send_email where it's bound in the Celery task module."""
    with patch("tasks.email.send_email") as mock:
        yield mock


@pytest.fixture
def unique_email():
    return f"user_{uuid.uuid4().hex[:8]}@test.com"


@pytest.fixture
def fresh_email():
    """A completely independent email, not shared with unique_email dependants."""
    return f"fresh_{uuid.uuid4().hex[:8]}@test.com"


@pytest.fixture
def user_password():
    return "TestPassword123!"


@pytest.fixture
def registered_user(client, db, unique_email, user_password):
    """Register a user and return their credentials including TOTP secret."""
    client.post(
        "/auth/register", json={"email": unique_email, "password": user_password}
    )
    from api.v1.users.models import User

    user = db.query(User).filter(User.email == unique_email).first()
    return {"email": unique_email, "password": user_password, "secret": user.secret}


@pytest.fixture
def wrong_otp():
    """A code the server will refuse for this secret, right now.

    A literal "0000" is not one: codes are 4 digits and verify_otp accepts the
    current window and two either side, so five codes are live at any moment
    and "0000" is one of them about once in 2,000 runs — the test that sent it
    then got a 200 and failed with nothing wrong. Walk the code space and
    return the first one verify_otp rejects.
    """
    from core.security import verify_otp

    def make(encrypted_secret: str) -> str:
        for n in range(10_000):
            code = f"{n:04d}"
            if not verify_otp(code, encrypted_secret):
                return code
        raise AssertionError("every 4-digit code verified — the OTP check is off")

    return make


@pytest.fixture
def verified_user(client, registered_user):
    """Register and verify a user's email via OTP."""
    otp = generate_otp(registered_user["secret"])
    client.post(
        "/auth/verify-email",
        json={
            "email": registered_user["email"],
            "otp": otp,
        },
    )
    return registered_user


@pytest.fixture
def auth_token(client, verified_user):
    """Return a valid JWT access token for a verified user."""
    response = client.post(
        "/auth/token",
        data={
            "username": verified_user["email"],
            "password": verified_user["password"],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture
def auth_headers(auth_token):
    return {"Authorization": f"Bearer {auth_token}"}


@pytest.fixture
def auth_session(client, verified_user):
    """Return access_token and refresh cookie for a verified user."""
    response = client.post(
        "/auth/token",
        data={
            "username": verified_user["email"],
            "password": verified_user["password"],
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    refresh_cookie = response.cookies.get(_COOKIE)
    return {
        "access_token": data["access_token"],
        "refresh_cookie": refresh_cookie,
    }


@pytest.fixture
def privileged_user(client, db, unique_email, user_password, seeded_company):
    """A verified user assigned to an admin group with full permissions across all apps.

    Belongs to the test tenant: `/auth/register` leaves company_id null, but every
    real account has one (create_new_user always sets it), and tenant-scoped
    endpoints such as /users/all reject a caller without a company.
    """
    from uuid import uuid4

    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    # Register
    client.post(
        "/auth/register", json={"email": unique_email, "password": user_password}
    )
    user = db.query(User).filter(User.email == unique_email).first()

    # Verify email
    otp = generate_otp(user.secret)
    client.post(
        "/auth/verify-email",
        json={"email": unique_email, "otp": otp},
    )
    db.refresh(user)

    # Create admin group with broad permissions and assign user
    group = SecurityGroup(
        id=uuid4(),
        name=f"admin_{uuid4().hex[:6]}",
        app_name="users",
        permissions="read,write,delete",
    )
    db.add(group)
    db.flush()
    db.add(UserGroup(user_id=user.id, group_id=group.id))
    user.company_id = seeded_company.id
    db.commit()

    return {"email": unique_email, "password": user_password, "secret": user.secret}


@pytest.fixture
def seeded_company(db):
    """Return the single tenant company for tests, creating it if absent.

    Matched by NAME, not by "whichever row comes back first". Each xdist worker
    starts on an empty schema, so an unfiltered .first() hands back whatever
    company the test's other fixtures happened to insert — and a test that takes
    both `fresh_company` and `seeded_company` then gets the SAME tenant for
    home and foreign, which quietly turns a cross-tenant leak assertion into a
    coin flip on worker composition. sop_tracker's conftest already filtered;
    this is the same rule.
    """
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    existing = (
        db.query(Company).filter(Company.company_name == "Kamilora Test Tenant").first()
    )
    if existing:
        # Idempotent top-up — the row may predate the sequences feature. Commit
        # only if something was actually created: `db` is session-scoped and
        # shared, so an unconditional commit would flush other pending state.
        if seed_sequences_for_company(db, existing.id):
            db.commit()
        return existing

    import uuid as _uuid

    company = Company(id=_uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    # Document numbering draws from per-company Sequence rows; without them
    # every document create fails with "No sequence configured for ...".
    seed_sequences_for_company(db, company.id)
    db.commit()
    return company


@pytest.fixture
def admin_user(client, db, privileged_user, seeded_company):
    """A verified user with is_admin=True and a company_id set on the User record."""
    from api.v1.users.models import User

    user = db.query(User).filter(User.email == privileged_user["email"]).first()
    user.is_admin = True
    user.company_id = seeded_company.id
    db.commit()
    return privileged_user


@pytest.fixture
def admin_auth_headers(client, admin_user):
    """Bearer auth headers for an admin user (is_admin=True)."""
    response = client.post(
        "/auth/token",
        data={"username": admin_user["email"], "password": admin_user["password"]},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def privileged_auth_token(client, privileged_user):
    response = client.post(
        "/auth/token",
        data={
            "username": privileged_user["email"],
            "password": privileged_user["password"],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


@pytest.fixture
def privileged_auth_headers(privileged_auth_token):
    return {"Authorization": f"Bearer {privileged_auth_token}"}
