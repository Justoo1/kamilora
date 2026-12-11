"""QADM records in the Document Library (design §8): the Quality Assurance
root and its access, uploads filed by study number, record rights deciding
who may add files, version pinning at signature, the folder following a
study change, and the frozen ``file_location``."""

from __future__ import annotations

import uuid

import pytest

from .conftest import SIGNATURE_PNG, auth_only, user_id, with_pin
from .test_audit_lifecycle import _create_finding, _transition_finding

LIB = "/document_library"


def _pdf(text: bytes) -> bytes:
    """A tiny file read as PDF: the library takes Word, Excel and PDF only."""
    return b"%PDF-1.4\n%" + text + b"\n%%EOF\n"


@pytest.fixture
def qa_root(db, seeded_config):
    from api.v1.qadm.document_links import seed_quality_assurance_folder

    seed_quality_assurance_folder(db, seeded_config.id)
    db.commit()
    return seeded_config


def _open_library(db, *role_headers):
    """What granting a QADM role does in the app: the companion sync adds
    Document Reader. Called before the user's first request."""
    from api.v1.security_groups.services import sync_companion_groups
    from api.v1.users.models import User

    for headers in role_headers:
        sync_companion_groups(db, db.get(User, uuid.UUID(user_id(headers))))
    db.commit()


def _study(db, company, number: str | None):
    from api.v1.study_radar.models import Study

    study = Study(
        company_id=company.id,
        title=f"Doc link study {uuid.uuid4().hex[:6]}",
        study_number=number,
    )
    db.add(study)
    db.commit()
    return study


def _audit(client, headers, **extra):
    response = client.post(
        "/qadm/audits",
        headers=auth_only(headers),
        json={
            "audit_type": "protocol",
            "lead_auditor_id": user_id(headers),
            "scope_description": "Protocol review",
            **extra,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _upload(client, headers, res_model, res_id, *, name="evidence.pdf", content=None):
    return client.post(
        f"{LIB}/links/upload",
        data={"res_model": res_model, "res_id": str(res_id)},
        files={
            "file": (
                name,
                content if content is not None else _pdf(b"evidence"),
                "application/pdf",
            )
        },
        headers=auth_only(headers),
    )


def _folder_of(db, document_id) -> str:
    from api.v1.document_library.models import DlDocument
    from api.v1.document_library.services.common import path_label

    db.expire_all()
    return path_label(db, db.get(DlDocument, document_id).folder)


# ── The root ─────────────────────────────────────────────────────────────────


def test_the_quality_assurance_folder_is_seeded_once_with_its_access(db, qa_root):
    from api.v1.document_library.models import DlFolder
    from api.v1.qadm.document_links import seed_quality_assurance_folder
    from api.v1.security_groups.models import SecurityGroup

    seed_quality_assurance_folder(db, qa_root.id)  # again: no second folder
    db.commit()
    roots = (
        db.query(DlFolder)
        .filter(
            DlFolder.company_id == qa_root.id,
            DlFolder.parent_id.is_(None),
            DlFolder.name == "Quality Assurance",
        )
        .all()
    )
    assert len(roots) == 1
    root = roots[0]
    assert root.is_system and not root.inherit_access
    levels = {
        db.get(SecurityGroup, e.group_id).name: e.level for e in root.access_entries
    }
    assert levels["QA Lead"] == "manage"
    assert levels["Quality Admin"] == "manage"
    assert levels["QA Auditor"] == "write"
    assert levels["CAPA Action Owner"] == "read"


def test_a_qadm_role_opens_the_library_through_its_companion(
    client, db, qa_root, qadm_auditor_headers
):
    _open_library(db, qadm_auditor_headers)
    tree = client.get(f"{LIB}/folders/tree", headers=auth_only(qadm_auditor_headers))
    assert tree.status_code == 200, tree.text
    levels = {n["name"]: n["level"] for n in tree.json()}
    assert levels["Quality Assurance"] == "write"


# ── Filing ───────────────────────────────────────────────────────────────────


def test_an_upload_from_a_study_audit_is_filed_by_study_number(
    client, db, qa_root, qadm_auditor_headers
):
    _open_library(db, qadm_auditor_headers)
    study = _study(db, qa_root, f"AS-{uuid.uuid4().hex[:5]}")
    audit = _audit(client, qadm_auditor_headers, study_id=str(study.id))

    response = _upload(client, qadm_auditor_headers, "qadm_audit", audit["id"])
    assert response.status_code == 201, response.text
    panel = response.json()
    assert panel["can_edit"] is True and panel["can_upload"] is True
    [row] = panel["documents"]
    assert row["name"] == "evidence.pdf" and row["version_no"] == 1

    assert _folder_of(db, row["document_id"]) == (
        f"Quality Assurance / Studies / {study.study_number} / Audits / "
        f"{audit['audit_number']}"
    )
    trail = client.get(
        f"/chatter/qadm_audit/{audit['id']}/messages",
        headers=auth_only(qadm_auditor_headers),
    ).json()
    assert any("Document linked: evidence.pdf" in (m["body"] or "") for m in trail)


def test_a_finding_files_inside_its_audit_and_no_study_means_non_study(
    client, db, qa_root, qadm_auditor_headers
):
    _open_library(db, qadm_auditor_headers)
    audit = _audit(client, qadm_auditor_headers)
    client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=auth_only(qadm_auditor_headers),
        json={"target": "qa_action"},
    )
    finding = _create_finding(client, qadm_auditor_headers, audit["id"])

    response = _upload(client, qadm_auditor_headers, "qadm_finding", finding["id"])
    assert response.status_code == 201, response.text
    document_id = response.json()["documents"][0]["document_id"]
    assert _folder_of(db, document_id) == (
        f"Quality Assurance / Non-Study / Audits / {audit['audit_number']} / Findings"
    )


def test_a_study_change_moves_the_records_folder(
    client, db, qa_root, qadm_auditor_headers
):
    _open_library(db, qadm_auditor_headers)
    first = _study(db, qa_root, f"AS-{uuid.uuid4().hex[:5]}")
    second = _study(db, qa_root, None)  # no number yet: named by its title
    audit = _audit(client, qadm_auditor_headers, study_id=str(first.id))
    document_id = _upload(
        client, qadm_auditor_headers, "qadm_audit", audit["id"]
    ).json()["documents"][0]["document_id"]

    moved = client.patch(
        f"/qadm/audits/{audit['id']}",
        headers=auth_only(qadm_auditor_headers),
        json={"study_id": str(second.id)},
    )
    assert moved.status_code == 200, moved.text
    assert _folder_of(db, document_id) == (
        f"Quality Assurance / Studies / {second.title} / Audits / {audit['audit_number']}"
    )


# ── Who may add files ────────────────────────────────────────────────────────


def test_a_capa_action_owner_adds_evidence_without_folder_write(
    client, db, qa_root, qadm_lead_headers, qadm_capa_action_owner_headers
):
    """The owner reads the Quality Assurance tree only; the CAPA's own
    `capa_action_update` right is what lets them upload to it."""
    _open_library(db, qadm_lead_headers, qadm_capa_action_owner_headers)
    capa = client.post(
        "/qadm/capas",
        headers=auth_only(qadm_lead_headers),
        json={"source_type": "management_review", "problem_description": "Q3 errors."},
    ).json()

    response = _upload(
        client,
        qadm_capa_action_owner_headers,
        "qadm_capa",
        capa["id"],
        name="photo.pdf",
    )
    assert response.status_code == 201, response.text
    document_id = response.json()["documents"][0]["document_id"]
    assert _folder_of(db, document_id) == (
        f"Quality Assurance / Non-Study / CAPA / {capa['capa_number']}"
    )
    # …but cannot upload straight into the library folder.
    from api.v1.document_library.models import DlDocument

    folder_id = db.get(DlDocument, document_id).folder_id
    direct = client.post(
        f"{LIB}/documents",
        data={"folder_id": str(folder_id)},
        files={"file": ("other.pdf", _pdf(b"other"), "application/pdf")},
        headers=auth_only(qadm_capa_action_owner_headers),
    )
    assert direct.status_code == 403


def test_a_role_that_only_reads_a_record_cannot_add_files(
    client, db, qa_root, qadm_auditor_headers, qadm_report_sd_headers
):
    _open_library(db, qadm_auditor_headers, qadm_report_sd_headers)
    audit = _audit(client, qadm_auditor_headers)
    panel = client.get(
        f"{LIB}/links",
        params={"res_model": "qadm_audit", "res_id": audit["id"]},
        headers=auth_only(qadm_report_sd_headers),
    )
    assert panel.status_code == 200, panel.text
    assert panel.json()["can_edit"] is False
    assert (
        _upload(client, qadm_report_sd_headers, "qadm_audit", audit["id"]).status_code
        == 403
    )


# ── Signing ──────────────────────────────────────────────────────────────────


def _close_finding(client, headers, finding_id):
    _transition_finding(client, headers, finding_id, "in_progress")
    _transition_finding(client, headers, finding_id, "disposition_pending")
    return _transition_finding(
        client,
        headers,
        finding_id,
        "closed",
        reason="No further action needed.",
        disposition_outcome="no_action_required",
        pin=with_pin(headers),
        signature_image=SIGNATURE_PNG,
    )


def test_signing_pins_the_documents_and_the_signature_covers_them(
    client, db, qa_root, qadm_lead_headers
):
    from api.v1.document_library.models import DlDocument, DlDocumentLink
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
    panel = _upload(
        client, qadm_lead_headers, "qadm_finding", finding["id"], content=_pdf(b"v1")
    ).json()
    document_id = panel["documents"][0]["document_id"]

    closed = _close_finding(client, qadm_lead_headers, finding["id"])
    assert closed.status_code == 200, closed.text

    signature = esignature.latest_for(
        db,
        company_id=qa_root.id,
        entity_type="qadm_finding",
        entity_id=uuid.UUID(finding["id"]),
        meaning=QadmSignatureMeaning.finding_disposition_closure,
    )
    content = esignature._CONTENT_BUILDERS["qadm_finding"](db, uuid.UUID(finding["id"]))
    assert [d["version_no"] for d in content["linked_documents"]] == [1]

    db.expire_all()
    assert db.get(DlDocument, document_id).legal_hold is True

    # A new version of the document does not change what the finding shows,
    # nor break its signature.
    v2 = client.post(
        f"{LIB}/documents/{document_id}/versions",
        data={"change_note": "Typo fixed"},
        files={"file": ("evidence.pdf", _pdf(b"v2"), "application/pdf")},
        headers=headers,
    )
    assert v2.status_code == 201, v2.text
    after = client.get(
        f"{LIB}/links",
        params={"res_model": "qadm_finding", "res_id": finding["id"]},
        headers=headers,
    ).json()
    [row] = after["documents"]
    assert (row["version_no"], row["latest_version_no"], row["pinned"]) == (1, 2, True)
    assert after["locked_reason"] == "closed" and after["can_upload"] is False
    db.expire_all()
    assert esignature.is_still_valid(db, signature)

    # Frozen: no unlink, no trash, no upload.
    link_id = (
        db.query(DlDocumentLink.id)
        .filter(DlDocumentLink.document_id == uuid.UUID(document_id))
        .scalar()
    )
    assert client.delete(f"{LIB}/links/{link_id}", headers=headers).status_code == 409
    trash = client.post(
        f"{LIB}/documents/{document_id}/trash",
        json={"reason": "Not needed"},
        headers=headers,
    )
    assert trash.status_code == 409
    assert (
        _upload(client, qadm_lead_headers, "qadm_finding", finding["id"]).status_code
        == 409
    )


def test_a_signature_without_documents_keeps_its_old_content(
    client, db, qa_root, qadm_lead_headers
):
    """Records signed before documents could be linked must stay valid: the
    content only gains `linked_documents` when there are some."""
    from api.v1.qadm.services import esignature

    audit = _audit(client, qadm_lead_headers)
    client.post(
        f"/qadm/audits/{audit['id']}/transition",
        headers=auth_only(qadm_lead_headers),
        json={"target": "qa_action"},
    )
    finding = _create_finding(client, qadm_lead_headers, audit["id"])
    content = esignature._CONTENT_BUILDERS["qadm_finding"](db, uuid.UUID(finding["id"]))
    assert "linked_documents" not in content
