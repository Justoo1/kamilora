"""Signatures follow the content they signed, wherever that content changes.

HR's own edit endpoints void a signed document as they happen (see
test_document_signoff.py). These tests change a signed document's content
*behind HR's back* — straight through the ORM or a bulk SQL update, the way the
SOP Tracker's API and Celery reconciliation write an employee's readings — and
check that the signatures are still voided before the document can be shown,
printed, approved or announced.
"""

import uuid
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from .test_document_signoff import (
    DOC_TYPES,
    _approver_sign,
    _employee_sign,
    _notify_approver,
    _seed,
)


@pytest.fixture(autouse=True)
def _no_email():
    with patch("tasks.email.send_email_task.delay"):
        yield


def _signable(client, headers, doc_type, employee_id):
    resp = client.get(
        f"/hr/signable-documents?document_type={doc_type}"
        f"&source_record_id={employee_id}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _change_behind_hrs_back(doc_type, db, record, emp):
    """Change printed content without going through any HR endpoint."""
    from api.v1.hr import models as hr

    # Hands-on / curriculum: a row removed. (A row's approval columns are the
    # reviewer's decision, not signed content — see test_document_signoff's
    # TestRowReviewKeepsEmployeeSignature.)
    if doc_type == "handson":
        db.delete(db.get(hr.HandsOnRecord, uuid.UUID(record["id"])))
    elif doc_type == "session":
        row = db.get(hr.ClassroomSession, uuid.UUID(record["id"]))
        row.trainer_name = "Somebody else"
    elif doc_type == "curriculum":
        db.delete(db.get(hr.CurriculumRecord, uuid.UUID(record["id"])))
    elif doc_type == "cv":
        edu = db.query(hr.CvEducation).filter(hr.CvEducation.employee_id == emp.id)
        edu.first().institution = "A different university"
    elif doc_type == "job_description":
        db.get(hr.Employee, emp.id).job_description = "Rewritten directly"
    else:  # sop — the employee reads the SOP in the SOP Tracker
        _mark_read_in_bulk(db, uuid.UUID(record["id"]))
    db.commit()


def _mark_read_in_bulk(db, reading_id):
    """A bulk UPDATE, as the SOP Tracker's own reconciliation issues: no ORM
    event fires, so only the fingerprint can notice."""
    from api.v1.sop_tracker.models import Reading, SopReadingStatus

    db.query(Reading).filter(Reading.id == reading_id).update(
        {
            Reading.read_status: SopReadingStatus.read,
            Reading.date_read: datetime(2026, 10, 30, 15, 0, tzinfo=UTC),
        },
        synchronize_session=False,
    )


def _void_entries(db, employee_id):
    from api.v1.chatter.models import Message, MessageTrackingValue, MessageType

    return (
        db.query(Message)
        .join(MessageTrackingValue, MessageTrackingValue.message_id == Message.id)
        .filter(
            Message.res_model == "employees",
            Message.res_id == employee_id,
            Message.message_type == MessageType.tracking,
            MessageTrackingValue.field_name.like("%\\_signature"),
        )
        .distinct()
        .all()
    )


@pytest.mark.parametrize("doc_type", DOC_TYPES)
class TestOutsideChangesVoidSignatures:
    def test_opening_the_document_voids_a_stale_signature(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        _change_behind_hrs_back(doc_type, db, record, emp)

        body = _signable(client, hr_admin_headers, doc_type, emp.id)
        assert body["employee_signed_date"] is None
        assert body["employee_signature"] is None
        assert body["is_updated"] is True

        # Logged on the timeline as a system entry — nobody in HR made it.
        (entry,) = _void_entries(db, emp.id)
        assert entry.author_id is None
        assert entry.tracking_values[0].old_value.startswith("Signed by ")

    def test_approver_cannot_sign_a_stale_document(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        _change_behind_hrs_back(doc_type, db, record, emp)

        resp = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert resp.status_code == 409, resp.text
        assert "changed after the employee signed it" in resp.text
        assert (
            _signable(client, hr_admin_headers, doc_type, emp.id)[
                "approver_signed_date"
            ]
            is None
        )

    def test_approvers_are_not_asked_to_sign_a_stale_document(
        self, doc_type, client, db, hr_admin_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        _change_behind_hrs_back(doc_type, db, record, emp)

        resp = _notify_approver(doc_type, client, hr_admin_headers, emp.id)
        assert resp.status_code == 409, resp.text

    def test_unchanged_content_keeps_its_signatures(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        _record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)

        assert (
            _signable(client, hr_admin_headers, doc_type, emp.id)[
                "employee_signed_date"
            ]
            is not None
        )
        resp = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert resp.status_code == 200, resp.text
        assert _void_entries(db, emp.id) == []

    def test_resigning_after_the_change_restores_the_cycle(
        self, doc_type, client, db, hr_admin_headers, hr_manager_headers, seeded_company
    ):
        record, emp = _seed(doc_type, client, db, hr_admin_headers, seeded_company.id)
        _employee_sign(doc_type, client, emp.id)
        _change_behind_hrs_back(doc_type, db, record, emp)
        _signable(client, hr_admin_headers, doc_type, emp.id)  # voids

        assert _employee_sign(doc_type, client, emp.id).status_code == 200
        resp = _approver_sign(doc_type, client, hr_manager_headers, emp.id)
        assert resp.status_code == 200, resp.text


class TestFingerprintDetails:
    def test_a_signature_from_before_fingerprints_is_baselined_not_voided(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.hr.models import DocumentType, HrSignableDocument

        _record, emp = _seed("cv", client, db, hr_admin_headers, seeded_company.id)
        _employee_sign("cv", client, emp.id)
        doc = (
            db.query(HrSignableDocument)
            .filter(
                HrSignableDocument.document_type == DocumentType.cv,
                HrSignableDocument.source_record_id == emp.id,
            )
            .one()
        )
        doc.content_fingerprint = None  # signed before this feature shipped
        db.commit()

        body = _signable(client, hr_admin_headers, "cv", emp.id)
        assert body["employee_signed_date"] is not None
        db.refresh(doc)
        assert doc.content_fingerprint is not None

    def test_renaming_a_catalog_entry_does_not_void_signatures(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.hr import models as hr

        record, emp = _seed("handson", client, db, hr_admin_headers, seeded_company.id)
        _employee_sign("handson", client, emp.id)
        row = db.get(hr.HandsOnRecord, uuid.UUID(record["id"]))
        db.get(hr.TrainingSkill, row.skill_id).name = f"Renamed {uuid.uuid4().hex[:6]}"
        db.commit()

        body = _signable(client, hr_admin_headers, "handson", emp.id)
        assert body["employee_signed_date"] is not None

    def test_the_sop_tracker_print_drops_stale_signatures(
        self, client, db, hr_admin_headers, seeded_company
    ):
        """The SOP tab's Print opens the SOP Tracker's "SOPs Read" PDF, which
        reads HR's sign-off directly — it must not print a signature over
        readings the employee didn't sign."""
        from api.v1.sop_tracker.report_contexts import sop_read_pdf_ctx

        record, emp = _seed("sop", client, db, hr_admin_headers, seeded_company.id)
        _employee_sign("sop", client, emp.id)
        _mark_read_in_bulk(db, uuid.UUID(record["id"]))
        db.commit()

        ctx = sop_read_pdf_ctx(db, company_id=seeded_company.id, employee_id=emp.id)
        assert ctx["signatures"]["employee"]["image"] is None
        assert ctx["signatures"]["employee"]["date"] is None
        assert len(ctx["readings"]) == 1

    def test_the_sop_reason_names_the_readings(
        self, client, db, hr_admin_headers, seeded_company
    ):
        record, emp = _seed("sop", client, db, hr_admin_headers, seeded_company.id)
        _employee_sign("sop", client, emp.id)
        _mark_read_in_bulk(db, uuid.UUID(record["id"]))
        db.commit()
        _signable(client, hr_admin_headers, "sop", emp.id)

        (entry,) = _void_entries(db, emp.id)
        assert entry.tracking_values[0].new_value.startswith(
            "Voided (the SOP readings changed)"
        )
