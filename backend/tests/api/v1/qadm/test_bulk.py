"""Bulk delete (all seven resources) and catalog CSV import.

Bulk delete never fails the batch: each id is deleted or reported in
``skipped``. Workflow records go only while draft, unsigned and unreferenced;
catalog rows only while unused.
"""

from __future__ import annotations

import uuid

import pytest

from .conftest import auth_only, user_id

# ── helpers ────────────────────────────────────────────────────────────────


def _mk(client, headers, path, payload):
    r = client.post(f"/qadm/{path}", headers=auth_only(headers), json=payload)
    assert r.status_code == 200, r.text
    return r.json()


def _audit(client, headers):
    return _mk(client, headers, "audits", {"audit_type": "protocol"})


def _capa(client, headers):
    return _mk(
        client,
        headers,
        "capas",
        {"source_type": "other", "problem_description": "Bulk delete test."},
    )


def _deviation(client, headers):
    return _mk(
        client,
        headers,
        "deviations",
        {
            "record_type": "deviation",
            "title": "Bulk",
            "description": "Bulk delete test.",
        },
    )


def _format_type(client, headers, name=None):
    return _mk(
        client,
        headers,
        "document-format-types",
        {
            "name": name or f"FT {uuid.uuid4().hex[:8]}",
            "standard_time_frame_days": 7,
        },
    )


def _doc_format(client, headers, format_type_id):
    # A record needs a checklist to exist (QADM-BUG-01).
    client.post(
        f"/qadm/document-format-types/{format_type_id}/tasks",
        headers=auth_only(headers),
        json={"name": f"Check {uuid.uuid4().hex[:6]}", "is_required": False},
    )
    return _mk(client, headers, "document-formats", {"format_type_id": format_type_id})


def _bulk(client, headers, resource, ids):
    return client.post(
        f"/qadm/{resource}/bulk-delete",
        headers=auth_only(headers),
        json={"ids": [str(i) for i in ids]},
    )


def _skipped(body):
    return {s["id"]: s["reason"] for s in body["skipped"]}


def _set_state(db, model, row_id, state):
    row = db.query(model).filter(model.id == row_id).one()
    row.state = state
    db.commit()


def _sign(db, company_id, signer_id, entity_type, entity_id):
    from api.v1.qadm.domain.state_machine import QadmSignatureMeaning
    from api.v1.qadm.models import QadmSignature

    db.add(
        QadmSignature(
            company_id=company_id,
            entity_type=entity_type,
            entity_id=uuid.UUID(entity_id),
            meaning=QadmSignatureMeaning.audit_completion,
            signed_meaning="test",
            signer_id=uuid.UUID(signer_id),
            content_hash="0" * 64,
            hash="1" * 64,
        )
    )
    db.commit()


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    company = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()
    return company


# ── happy path, every workflow resource ────────────────────────────────────


def test_bulk_delete_drafts_happy_path(
    client, db, seeded_config, qadm_admin_headers, qadm_report_dm_headers
):
    from api.v1.qadm.models import Audit, Capa, Deviation, DocumentFormat

    h = qadm_admin_headers
    ft = _format_type(client, h)
    cases = {
        "audits": ([_audit(client, h)["id"] for _ in range(2)], Audit),
        "capas": ([_capa(client, h)["id"] for _ in range(2)], Capa),
        "deviations": ([_deviation(client, h)["id"] for _ in range(2)], Deviation),
        "document-formats": (
            [_doc_format(client, h, ft["id"])["id"] for _ in range(2)],
            DocumentFormat,
        ),
    }
    for resource, (ids, model) in cases.items():
        r = _bulk(client, h, resource, ids)
        assert r.status_code == 200, r.text
        assert r.json() == {"deleted": 2, "skipped": []}, resource
        db.expire_all()
        assert db.query(model).filter(model.id.in_(ids)).count() == 0


def test_bulk_delete_reports_unknown_ids_and_dedupes(
    client, seeded_config, qadm_admin_headers
):
    a = _audit(client, qadm_admin_headers)["id"]
    ghost = str(uuid.uuid4())
    r = _bulk(client, qadm_admin_headers, "audits", [a, a, ghost])
    body = r.json()
    assert body["deleted"] == 1
    assert _skipped(body) == {ghost: "Not found."}


def test_bulk_delete_rejects_empty_and_oversized_batches(
    client, seeded_config, qadm_admin_headers
):
    assert _bulk(client, qadm_admin_headers, "audits", []).status_code == 422
    too_many = [uuid.uuid4() for _ in range(101)]
    assert _bulk(client, qadm_admin_headers, "audits", too_many).status_code == 422


# ── skips ──────────────────────────────────────────────────────────────────


def test_non_draft_records_are_skipped(client, db, seeded_config, qadm_admin_headers):
    from api.v1.qadm.domain.state_machine import AuditState
    from api.v1.qadm.models import Audit

    draft = _audit(client, qadm_admin_headers)["id"]
    moved = _audit(client, qadm_admin_headers)["id"]
    _set_state(db, Audit, moved, AuditState.qa_action)

    body = _bulk(client, qadm_admin_headers, "audits", [draft, moved]).json()
    assert body["deleted"] == 1
    assert "draft" in _skipped(body)[moved]
    db.expire_all()
    assert db.query(Audit).filter(Audit.id == moved).count() == 1


def test_signed_records_are_skipped(client, db, seeded_config, qadm_admin_headers):
    audit = _audit(client, qadm_admin_headers)["id"]
    _sign(
        db,
        seeded_config.id,
        user_id(qadm_admin_headers),
        "qadm_audit",
        audit,
    )
    body = _bulk(client, qadm_admin_headers, "audits", [audit]).json()
    assert body["deleted"] == 0
    assert _skipped(body)[audit] == "Has e-signatures."


def test_audit_with_findings_is_skipped(client, db, seeded_config, qadm_admin_headers):
    from api.v1.qadm.models import Finding, FindingClassification, FindingSeverity

    audit = _audit(client, qadm_admin_headers)["id"]
    db.add(
        Finding(
            company_id=seeded_config.id,
            audit_id=uuid.UUID(audit),
            sequence_in_audit=1,
            title="f",
            description="d",
            severity=list(FindingSeverity)[0],
            classification=list(FindingClassification)[0],
        )
    )
    db.commit()
    body = _bulk(client, qadm_admin_headers, "audits", [audit]).json()
    assert body["deleted"] == 0
    assert _skipped(body)[audit] == "Has findings."


def test_cross_tenant_ids_are_skipped_as_not_found(
    client, db, seeded_config, qadm_admin_headers, other_company
):
    from api.v1.qadm.models import Audit, AuditType

    other_type = AuditType(company_id=other_company.id, code="x", name="X")
    db.add(other_type)
    db.flush()
    foreign = Audit(
        company_id=other_company.id,
        audit_number=f"AUD-X-{uuid.uuid4().hex[:6]}",
        audit_type_id=other_type.id,
    )
    db.add(foreign)
    db.commit()

    body = _bulk(client, qadm_admin_headers, "audits", [foreign.id]).json()
    assert body["deleted"] == 0
    assert _skipped(body) == {str(foreign.id): "Not found."}
    db.expire_all()
    assert db.query(Audit).filter(Audit.id == foreign.id).count() == 1


def test_capa_referenced_by_a_deviation_is_skipped(
    client, db, seeded_config, qadm_admin_headers
):
    from api.v1.qadm.models import Deviation

    capa = _capa(client, qadm_admin_headers)["id"]
    dev = _deviation(client, qadm_admin_headers)["id"]
    row = db.query(Deviation).filter(Deviation.id == dev).one()
    row.capa_id = uuid.UUID(capa)
    db.commit()

    body = _bulk(client, qadm_admin_headers, "capas", [capa]).json()
    assert body["deleted"] == 0
    assert _skipped(body)[capa] == "Referenced by a deviation."


# ── catalogs ───────────────────────────────────────────────────────────────


def test_catalog_in_use_is_skipped_and_unused_is_deleted(
    client, seeded_config, qadm_admin_headers
):
    h = qadm_admin_headers
    used = _format_type(client, h)
    unused = _format_type(client, h)
    _doc_format(client, h, used["id"])

    body = _bulk(client, h, "document-format-types", [used["id"], unused["id"]]).json()
    assert body["deleted"] == 1
    assert "in use" in _skipped(body)[used["id"]].lower()


def test_audit_type_in_use_is_skipped(client, seeded_config, qadm_admin_headers):
    h = qadm_admin_headers
    _audit(client, h)  # uses the seeded "protocol" type
    types = client.get("/qadm/audit-types", headers=auth_only(h)).json()
    protocol = next(t for t in types if t["code"] == "protocol")
    fresh = _mk(
        client, h, "audit-types", {"code": f"c{uuid.uuid4().hex[:8]}", "name": "N"}
    )
    body = _bulk(client, h, "audit-types", [protocol["id"], fresh["id"]]).json()
    assert body["deleted"] == 1
    assert protocol["id"] in _skipped(body)


def test_in_life_audit_type_bulk_delete(client, seeded_config, qadm_admin_headers):
    fresh = _mk(
        client,
        qadm_admin_headers,
        "in-life-audit-types",
        {"code": f"c{uuid.uuid4().hex[:8]}", "name": "N"},
    )
    body = _bulk(client, qadm_admin_headers, "in-life-audit-types", [fresh["id"]])
    assert body.json() == {"deleted": 1, "skipped": []}


# ── permissions ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "resource",
    [
        "audits",
        "capas",
        "deviations",
        "document-formats",
        "audit-types",
        "in-life-audit-types",
        "document-format-types",
    ],
)
def test_bulk_delete_denied_without_verb(
    client, seeded_config, qadm_auditor_headers, resource
):
    # QA Auditor holds neither delete_audit, archive nor configure.
    r = _bulk(client, qadm_auditor_headers, resource, [uuid.uuid4()])
    assert r.status_code == 403, r.text


def test_archive_verb_needed_for_capas_even_with_configure(
    client, seeded_config, qadm_lead_headers
):
    # QA Lead holds configure but not archive / delete_audit.
    assert _bulk(client, qadm_lead_headers, "capas", [uuid.uuid4()]).status_code == 403
    assert _bulk(client, qadm_lead_headers, "audits", [uuid.uuid4()]).status_code == 403
    assert (
        _bulk(client, qadm_lead_headers, "audit-types", [uuid.uuid4()]).status_code
        == 200
    )


# ── catalog import ─────────────────────────────────────────────────────────


def _import(client, headers, resource, rows, dry_run):
    return client.post(
        f"/qadm/{resource}/import",
        headers=auth_only(headers),
        json={"rows": rows, "dry_run": dry_run},
    )


def test_audit_type_import_dry_run_writes_nothing_then_real_run_writes(
    client, seeded_config, qadm_lead_headers
):
    h = qadm_lead_headers
    code = f"imp{uuid.uuid4().hex[:8]}"
    rows = [{"code": code, "name": "Imported", "is_in_life": True}]

    preview = _import(client, h, "audit-types", rows, True).json()
    assert preview == {
        "rows": [{"row": 1, "action": "create", "message": None}],
        "created": 0,
    }
    listing = client.get("/qadm/audit-types", headers=auth_only(h)).json()
    assert code not in {t["code"] for t in listing}

    done = _import(client, h, "audit-types", rows, False).json()
    assert done["created"] == 1
    listing = client.get("/qadm/audit-types", headers=auth_only(h)).json()
    created = next(t for t in listing if t["code"] == code)
    assert created["is_in_life"] is True and created["name"] == "Imported"


def test_import_skips_duplicates_and_flags_errors(
    client, seeded_config, qadm_lead_headers
):
    h = qadm_lead_headers
    code = f"imp{uuid.uuid4().hex[:8]}"
    rows = [
        {"code": "protocol", "name": "Already there"},  # exists in tenant
        {"code": code, "name": "New"},
        {"code": code, "name": "Repeated in file"},
        {"name": "No code"},  # schema violation
        {"code": "z" * 40, "name": "Too long"},  # schema violation
    ]
    body = _import(client, h, "audit-types", rows, False).json()
    assert [r["action"] for r in body["rows"]] == [
        "skip",
        "create",
        "skip",
        "error",
        "error",
    ]
    assert [r["row"] for r in body["rows"]] == [1, 2, 3, 4, 5]
    assert all(r["message"] for r in body["rows"] if r["action"] != "create")
    assert body["created"] == 1


def test_in_life_and_format_type_import(client, seeded_config, qadm_lead_headers):
    h = qadm_lead_headers
    code = f"il{uuid.uuid4().hex[:8]}"
    body = _import(
        client, h, "in-life-audit-types", [{"code": code, "name": "IL"}], False
    ).json()
    assert body["created"] == 1

    name = f"Fmt {uuid.uuid4().hex[:8]}"
    rows = [
        {"name": name, "standard_time_frame_days": 5},
        {"name": name.upper(), "standard_time_frame_days": 5},  # name dup, any case
        {"name": "Bad days", "standard_time_frame_days": 0},
    ]
    body = _import(client, h, "document-format-types", rows, False).json()
    assert [r["action"] for r in body["rows"]] == ["create", "skip", "error"]
    assert body["created"] == 1
    # Re-importing the same file now skips everything.
    again = _import(client, h, "document-format-types", rows[:1], False).json()
    assert again["rows"][0]["action"] == "skip" and again["created"] == 0


def test_import_requires_configure(client, seeded_config, qadm_auditor_headers):
    r = _import(
        client, qadm_auditor_headers, "audit-types", [{"code": "a", "name": "b"}], True
    )
    assert r.status_code == 403
