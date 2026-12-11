"""Retention settings (team decision 2026-11-17: the company sets them):
who may change them, that every change is logged, and that a trashed
document's purge date follows them — days for a non-study document, years
after the study is completed for a study record, or no timer at all."""

import uuid
from datetime import date, datetime, timedelta

import pytest

from .conftest import BASE, upload


@pytest.fixture
def clean_settings(db, seeded_company):
    """Settings are per company and the suite shares one: put the defaults
    back afterwards so other tests keep the 7-day rule."""
    from api.v1.document_library.models import DlSettings

    def _reset():
        db.query(DlSettings).filter(DlSettings.company_id == seeded_company.id).delete()
        db.commit()

    _reset()
    yield
    _reset()


def _put(client, user, days, years=None):
    return client.put(
        f"{BASE}/settings",
        json={"trash_retention_days": days, "study_retention_years": years},
        headers=user["headers"],
    )


def _trash(client, user, document_id):
    response = client.post(
        f"{BASE}/documents/{document_id}/trash",
        json={"reason": "Superseded"},
        headers=user["headers"],
    )
    assert response.status_code == 200, response.text
    return response.json()


def _study(db, company, completed: date | None):
    """A study, completed on ``completed`` (its schedule's date) or not yet."""
    from api.v1.study_radar.models import Study, StudySchedule

    study = Study(
        company_id=company.id, title=f"Retention study {uuid.uuid4().hex[:6]}"
    )
    db.add(study)
    db.flush()
    db.add(
        StudySchedule(
            company_id=company.id, study_id=study.id, date_completed=completed
        )
    )
    db.commit()
    return study


def test_defaults_and_who_may_change_them(client, clean_settings, manager, doc_admin):
    current = client.get(f"{BASE}/settings", headers=manager["headers"]).json()
    assert current["trash_retention_days"] == 7
    assert current["study_retention_years"] is None
    assert current["can_edit"] is False

    assert _put(client, manager, 30).status_code == 403
    saved = _put(client, doc_admin, 30, 10)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert (body["trash_retention_days"], body["study_retention_years"]) == (30, 10)
    assert body["updated_by"]["full_name"] == "Ada Admin"

    trail = client.get(
        f"/chatter/dl_settings/{body['id']}/messages", headers=doc_admin["headers"]
    ).json()
    text = " ".join(m["body"] or "" for m in trail)
    assert "Non-study documents in the trash: 7 → 30 days" in text
    assert (
        "Study documents kept: until the study is released → "
        "10 years after the study is completed" in text
    )


def test_out_of_range_periods_are_refused(client, clean_settings, doc_admin):
    assert _put(client, doc_admin, 0).status_code == 422
    assert _put(client, doc_admin, 3651).status_code == 422
    assert _put(client, doc_admin, 7, 0).status_code == 422
    assert _put(client, doc_admin, 7, 101).status_code == 422


def test_a_non_study_document_follows_the_trash_days(
    client, clean_settings, make_folder, doc_admin
):
    _put(client, doc_admin, 30)
    folder = make_folder()
    doc = upload(client, doc_admin["headers"], folder["id"]).json()
    trashed = _trash(client, doc_admin, doc["id"])
    gap = datetime.fromisoformat(trashed["purgeable_at"]) - datetime.fromisoformat(
        trashed["trashed_at"]
    )
    assert gap == timedelta(days=30)
    assert trashed["retention_rule"] == "Kept 30 days in the trash"


def test_a_study_record_is_kept_years_after_its_study_is_completed(
    client,
    db,
    clean_settings,
    seeded_company,
    make_folder,
    make_user,
    make_team,
    doc_admin,
    link_target,
    employee,
):
    writers = make_team("W")
    folder = make_folder(grants=[(writers, "write")])
    editor = make_user(teams=[writers], hr="Employee Admin")
    doc = upload(client, editor["headers"], folder["id"], name="study.pdf").json()
    client.post(
        f"{BASE}/links",
        json={
            "document_id": doc["id"],
            "res_model": "employees",
            "res_id": employee["id"],
        },
        headers=editor["headers"],
    )

    # No years set: kept until the study is released, whatever its dates.
    link_target["study"] = _study(db, seeded_company, date(2015, 1, 1)).id
    trashed = _trash(client, editor, doc["id"])
    assert trashed["purgeable_at"] is None
    assert "released for destruction" in trashed["retention_rule"]
    refused = client.post(
        f"{BASE}/documents/{doc['id']}/purge", headers=doc_admin["headers"]
    )
    assert refused.status_code == 409
    assert "released for destruction" in refused.json()["message"]

    # Five years after a study completed in 2015: long past — purgeable now.
    _put(client, doc_admin, 7, 5)
    detail = client.get(
        f"{BASE}/documents/{doc['id']}", headers=doc_admin["headers"]
    ).json()
    assert detail["purgeable_at"] == detail["trashed_at"]
    assert (
        detail["retention_rule"]
        == "Study record — kept 5 years after its study is completed"
    )

    # A study that isn't completed yet: no date to count from.
    link_target["study"] = _study(db, seeded_company, None).id
    waiting = client.post(
        f"{BASE}/documents/{doc['id']}/purge", headers=doc_admin["headers"]
    )
    assert waiting.status_code == 409
    assert "its study is completed" in waiting.json()["message"]

    # A study completed last month: purgeable five years on, not before.
    recent = date.today() - timedelta(days=30)
    link_target["study"] = _study(db, seeded_company, recent).id
    detail = client.get(
        f"{BASE}/documents/{doc['id']}", headers=doc_admin["headers"]
    ).json()
    assert detail["purgeable_at"].startswith(
        recent.replace(year=recent.year + 5).isoformat()
    )
