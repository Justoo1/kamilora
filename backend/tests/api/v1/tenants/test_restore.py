"""Phase 15f: one school copied out to a scratch database and back, the way
the restore runbook brings a school back from a backup."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.tenants import closing, restore
from api.v1.tenants.models import TntAccount, TntEvent
from api.v1.users.models import User
from core.config import config
from core.model import Base
from tests.helpers.users import bearer

from .test_closing import _build, _counts, _student

#: The test suite's own template lock (tests/conftest.py): taken while
#: cloning the schema template, so no worker is building it meanwhile.
TEMPLATE_LOCK = 0x7E57_DB


@pytest.fixture
def scratch():
    """An empty database with the schema: a clone of the test template.
    ``_back_up`` fills it, standing in for a restored backup."""
    base = config.DATABASE_URL.rsplit("/", 1)[0]
    name = f"kamilora_scratch_{uuid.uuid4().hex[:10]}"
    admin = create_engine(f"{base}/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": TEMPLATE_LOCK})
        try:
            template = conn.execute(
                text(
                    "SELECT datname FROM pg_database WHERE datname LIKE "
                    "'kamilora_test_tpl_%' ORDER BY datname LIMIT 1"
                )
            ).scalar()
            assert template, "no schema template"
            conn.execute(text(f'CREATE DATABASE "{name}" TEMPLATE "{template}"'))
        finally:
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": TEMPLATE_LOCK})
    engine = create_engine(f"{base}/{name}")
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        admin.dispose()


def _back_up(db, engine) -> None:
    """Every row of the test database into ``engine``'s, foreign keys
    unchecked while loading, as restoring a pg_dump does."""
    db.commit()
    with engine.begin() as conn:
        conn.execute(text("SET session_replication_role = replica"))
        for table in Base.metadata.sorted_tables:
            rows = db.execute(table.select()).mappings().all()
            for start in range(0, len(rows), 1000):
                conn.execute(
                    table.insert(), [dict(r) for r in rows[start : start + 1000]]
                )


def _admin_headers(db, school_id):
    admin = (
        db.query(User)
        .filter(
            User.company_id == school_id,
            User.is_admin.is_(True),
            User.is_support.is_(False),
        )
        .first()
    )
    return bearer(admin.email, admin.id)


def test_a_deleted_school_comes_back_from_a_backup(client, db, operator, scratch):
    keep, _ = _build(client, db, "Neighbour")
    lost, account = _build(client, db, "Restored")
    keep_id, lost_id, account_id = keep.id, lost.id, account.id
    before = _counts(db, lost_id)
    keep_before = _counts(db, keep_id)

    _back_up(db, scratch)

    # Lost: closed and deleted for good.
    closing.close(db, account, reason="Mistake", actor_id=operator[0].id)
    assert closing.delete_school(db, account_id, operator[0].id) is True
    db.expunge_all()
    assert _counts(db, lost_id) == {}

    # Brought back.
    with Session(scratch) as backup:
        result = restore.copy_school(backup, db, lost_id)
    db.commit()
    db.expunge_all()
    assert db.query(Company).filter(Company.id == lost_id).first() is not None
    assert _counts(db, lost_id) == before
    assert _counts(db, keep_id) == keep_before
    assert result.rows["sch_students"] == 2
    assert result.files
    account = db.get(TntAccount, account_id)
    assert account.school_id == lost_id and account.deleted_at is None
    assert (
        db.query(TntEvent)
        .filter(TntEvent.account_id == account_id, TntEvent.kind == "restored")
        .count()
        == 1
    )

    # Its people can work again.
    r = client.get("/school/students", headers=_admin_headers(db, lost_id))
    assert r.status_code == 200 and r.json()["total"] == 2


def test_an_existing_school_is_only_replaced_when_asked(client, db, scratch):
    school, _ = _build(client, db, "Twice")
    school_id = school.id
    before = _counts(db, school_id)
    _back_up(db, scratch)
    # A student added since the backup goes with the replaced copy.
    _student(client, _admin_headers(db, school_id), "Late")
    assert _counts(db, school_id)["sch_students"] == 3

    with Session(scratch) as backup:
        with pytest.raises(restore.RestoreError):
            restore.copy_school(backup, db, school_id)
        restore.copy_school(backup, db, school_id, replace=True)
    db.commit()
    db.expunge_all()
    assert _counts(db, school_id) == before
