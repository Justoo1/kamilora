"""Files attached to QADM records move into the Document Library (design
§8.3): into each record's folder, linked, original uploader and time kept,
checksum verified, safe to run twice, a damaged file skipped and reported —
and a record signed before the move keeps a valid signature. The
Attachments API then takes no new QADM file."""

from __future__ import annotations

import hashlib
import uuid

import pytest

from .conftest import SIGNATURE_PNG, auth_only, user_id, with_pin
from .test_audit_lifecycle import _create_finding, _transition_finding
from .test_document_links import _audit, _folder_of, _open_library, _study

LIB = "/document_library"


@pytest.fixture
def qa_root(db, seeded_config):
    from api.v1.qadm.document_links import seed_quality_assurance_folder

    seed_quality_assurance_folder(db, seeded_config.id)
    db.commit()
    return seeded_config


def _attach(db, company, *, res_model, res_id, name, data, uploader, checksum=None):
    from api.v1.attachments.models import Attachment
    from core.storage import store_bytes

    backend, key = store_bytes(
        data,
        subdir=f"attachments/{company.id}/{res_model}/{res_id}",
        filename=f"{uuid.uuid4()}.txt",
        mime_type="text/plain",
    )
    row = Attachment(
        company_id=company.id,
        res_model=res_model,
        res_id=uuid.UUID(str(res_id)),
        file_name=name,
        mime_type="text/plain",
        size_bytes=len(data),
        storage_backend=backend,
        storage_key=key,
        checksum_sha256=checksum or hashlib.sha256(data).hexdigest(),
        uploaded_by_id=uuid.UUID(uploader),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _migrate(db, company):
    from api.v1.document_library.services.attachment_migration import (
        migrate_attachments,
    )
    from api.v1.qadm.document_links import QADM_RECORD_MODELS

    return migrate_attachments(db, res_models=QADM_RECORD_MODELS, company_id=company.id)


def _panel(client, headers, res_model, res_id):
    response = client.get(
        f"{LIB}/links",
        params={"res_model": res_model, "res_id": str(res_id)},
        headers=auth_only(headers),
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_attachments_move_into_the_records_folder_once(
    client, db, qa_root, qadm_auditor_headers
):
    from api.v1.attachments.models import Attachment
    from api.v1.document_library.models import DlDocumentVersion

    _open_library(db, qadm_auditor_headers)
    study = _study(db, qa_root, f"AS-{uuid.uuid4().hex[:5]}")
    audit = _audit(client, qadm_auditor_headers, study_id=str(study.id))
    uploader = user_id(qadm_auditor_headers)
    first = _attach(
        db,
        qa_root,
        res_model="qadm_audit",
        res_id=audit["id"],
        name="scan.txt",
        data=b"page one",
        uploader=uploader,
    )
    _attach(
        db,
        qa_root,
        res_model="qadm_audit",
        res_id=audit["id"],
        name="scan.txt",
        data=b"page two",
        uploader=uploader,
    )

    report = _migrate(db, qa_root)
    assert report.moved == 2 and not report.skipped

    panel = _panel(client, qadm_auditor_headers, "qadm_audit", audit["id"])
    names = sorted(d["name"] for d in panel["documents"])
    assert names == ["scan (2).txt", "scan.txt"]
    doc = next(d for d in panel["documents"] if d["name"] == "scan.txt")
    assert _folder_of(db, doc["document_id"]) == (
        f"Quality Assurance / Studies / {study.study_number} / Audits / {audit['audit_number']}"
    )

    # The original uploader and time are kept; the bytes are the original's.
    version = db.get(DlDocumentVersion, uuid.UUID(doc["version_id"]))
    assert str(version.uploaded_by_id) == uploader
    assert version.uploaded_at == first.created_at
    download = client.get(
        f"{LIB}/documents/{doc['document_id']}/versions/{doc['version_id']}/download",
        headers=auth_only(qadm_auditor_headers),
    )
    assert download.content in (b"page one", b"page two")
    # The attachment row is left as it was.
    assert db.get(Attachment, first.id) is not None

    trail = client.get(
        f"/chatter/qadm_audit/{audit['id']}/messages",
        headers=auth_only(qadm_auditor_headers),
    ).json()
    assert (
        sum(
            "Attachment moved to the Document Library" in (m["body"] or "")
            for m in trail
        )
        == 2
    )

    again = _migrate(db, qa_root)
    assert again.moved == 0 and again.already >= 2
    assert (
        len(
            _panel(client, qadm_auditor_headers, "qadm_audit", audit["id"])["documents"]
        )
        == 2
    )


def test_a_damaged_file_is_skipped_and_reported(
    client, db, qa_root, qadm_auditor_headers
):
    _open_library(db, qadm_auditor_headers)
    audit = _audit(client, qadm_auditor_headers)
    bad = _attach(
        db,
        qa_root,
        res_model="qadm_audit",
        res_id=audit["id"],
        name="bad.txt",
        data=b"changed",
        uploader=user_id(qadm_auditor_headers),
        checksum="0" * 64,
    )

    report = _migrate(db, qa_root)
    assert (
        str(bad.id),
        "bad.txt",
        "the stored file no longer matches its checksum",
    ) in report.skipped
    assert (
        _panel(client, qadm_auditor_headers, "qadm_audit", audit["id"])["documents"]
        == []
    )


def test_moving_onto_a_signed_record_keeps_its_signature_valid(
    client, db, qa_root, qadm_lead_headers
):
    from api.v1.qadm.domain.state_machine import QadmSignatureMeaning
    from api.v1.qadm.services import esignature

    _open_library(db, qadm_lead_headers)
    headers = auth_only(qadm_lead_headers)
    audit = _audit(client, qadm_lead_headers)
    client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=headers,
        json={"target": "qa_action"},
    )
    finding = _create_finding(client, qadm_lead_headers, audit["id"])
    _attach(
        db,
        qa_root,
        res_model="qadm_finding",
        res_id=finding["id"],
        name="photo.txt",
        data=b"evidence",
        uploader=user_id(qadm_lead_headers),
    )
    _transition_finding(client, qadm_lead_headers, finding["id"], "in_progress")
    _transition_finding(client, qadm_lead_headers, finding["id"], "disposition_pending")
    closed = _transition_finding(
        client,
        qadm_lead_headers,
        finding["id"],
        "closed",
        reason="No further action needed.",
        disposition_outcome="no_action_required",
        pin=with_pin(qadm_lead_headers),
        signature_image=SIGNATURE_PNG,
    )
    assert closed.status_code == 200, closed.text

    _migrate(db, qa_root)
    db.expire_all()
    signature = esignature.latest_for(
        db,
        company_id=qa_root.id,
        entity_type="qadm_finding",
        entity_id=uuid.UUID(finding["id"]),
        meaning=QadmSignatureMeaning.finding_disposition_closure,
    )
    assert esignature.is_still_valid(db, signature)
    panel = _panel(client, qadm_lead_headers, "qadm_finding", finding["id"])
    [row] = panel["documents"]
    assert row["pinned"] is False  # it was not part of what was signed
    assert panel["locked_reason"] == "closed"


def test_a_failed_signature_attempt_pins_nothing(
    client, db, qa_root, qadm_lead_headers
):
    from api.v1.document_library.models import DlDocument

    _open_library(db, qadm_lead_headers)
    headers = auth_only(qadm_lead_headers)
    audit = _audit(client, qadm_lead_headers)
    client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=headers,
        json={"target": "qa_action"},
    )
    finding = _create_finding(client, qadm_lead_headers, audit["id"])
    uploaded = client.post(
        f"{LIB}/links/upload",
        data={"res_model": "qadm_finding", "res_id": finding["id"]},
        files={
            "file": (
                "note.pdf",
                b"%PDF-1.4\n%page 4 unsigned\n%%EOF\n",
                "application/pdf",
            )
        },
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    _transition_finding(client, qadm_lead_headers, finding["id"], "in_progress")
    _transition_finding(client, qadm_lead_headers, finding["id"], "disposition_pending")
    wrong = _transition_finding(
        client,
        qadm_lead_headers,
        finding["id"],
        "closed",
        reason="No further action needed.",
        disposition_outcome="no_action_required",
        pin="0000",
        signature_image=SIGNATURE_PNG,
    )
    assert wrong.status_code != 200

    [row] = _panel(client, qadm_lead_headers, "qadm_finding", finding["id"])[
        "documents"
    ]
    assert row["pinned"] is False
    db.expire_all()
    assert db.get(DlDocument, uuid.UUID(row["document_id"])).legal_hold is False


def test_the_attachments_api_takes_no_new_qadm_file(
    client, db, qa_root, qadm_lead_headers
):
    from fastapi import HTTPException

    from api.v1.attachments import services as attachment_services

    audit = _audit(client, qadm_lead_headers)
    refused = client.post(
        "/attachments",
        data={"res_model": "qadm_audit", "res_id": audit["id"]},
        files={"file": ("x.txt", b"x", "text/plain")},
        headers=auth_only(qadm_lead_headers),
    )
    assert refused.status_code == 409
    assert "Document Library" in refused.json()["message"]

    # The rows already attached are kept: deleting one is refused too.
    row = _attach(
        db,
        qa_root,
        res_model="qadm_audit",
        res_id=audit["id"],
        name="old.txt",
        data=b"old",
        uploader=user_id(qadm_lead_headers),
    )
    with pytest.raises(HTTPException) as exc:
        attachment_services.delete_attachment(
            db,
            row=row,
            company_id=qa_root.id,
            user_id=uuid.UUID(user_id(qadm_lead_headers)),
        )
    assert exc.value.status_code == 409
