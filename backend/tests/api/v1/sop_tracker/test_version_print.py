"""The printed SOP version: the date beside each signature, and how far the
history table reaches (both reported from US production, 2026-11-11)."""

import uuid
from datetime import UTC, datetime

from api.v1.sop_tracker.models import Signature, SignatureKind, SopVersion
from api.v1.sop_tracker.report_contexts import _user_name, sop_version_pdf_ctx
from api.v1.users.models import User

from .test_versions_reviewer import (
    _create_doc,
    _create_type,
    _create_version,
    _set_user_pin,
    _sign_payload,
)


def _me(client, headers) -> dict:
    return client.get("/users/me", headers=headers).json()


def _render(ctx: dict) -> str:
    from core.report_engine import _env

    return _env.get_template("sop_tracker/sop_version.html").render(ctx)


def _submit_and_approve(client, headers, version_id: str) -> None:
    for action in ("submit", "approve"):
        resp = client.post(
            f"/sop_tracker/versions/{version_id}/{action}",
            json=_sign_payload(),
            headers=headers,
        )
        assert resp.status_code in (200, 201), resp.text


def test_each_signature_prints_its_own_date(client, db, sop_admin_approver_headers):
    """The author signed on one day and the approver on another: each row
    prints the day its signature was made, not the approval date for both."""
    from core.report_engine import _env, _filter_format_date

    _set_user_pin(client, sop_admin_approver_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    version = _create_version(client, sop_admin_approver_headers, doc["id"])
    _submit_and_approve(client, sop_admin_approver_headers, version["id"])

    version_id = uuid.UUID(version["id"])
    signed = {
        SignatureKind.submitter: datetime(2026, 2, 23, 15, 0, tzinfo=UTC),
        SignatureKind.approver: datetime(2026, 2, 24, 15, 0, tzinfo=UTC),
    }
    for sig in db.query(Signature).filter(Signature.version_id == version_id):
        sig.signed_at = signed[sig.kind]
    row = db.get(SopVersion, version_id)
    row.datetime_approved = datetime(2026, 2, 26, 15, 0, tzinfo=UTC)
    db.commit()

    me = _me(client, sop_admin_approver_headers)
    ctx = sop_version_pdf_ctx(
        db, company_id=uuid.UUID(me["company_id"]), version_id=version_id
    )
    assert (
        ctx["signatures"]["submitter"]["signed_at"] == signed[SignatureKind.submitter]
    )
    assert ctx["signatures"]["approver"]["signed_at"] == signed[SignatureKind.approver]

    html = _env.get_template("sop_tracker/sop_version.html").render(ctx)
    signatures = html[html.index(">SIGNATURES<") :]

    def fmt(value):
        return _filter_format_date(
            value, ctx["company"]["date_format"], ctx["company"].get("timezone")
        )

    prepared = signatures[
        signatures.index("Prepared by:") : signatures.index("Approved by:")
    ]
    approved = signatures[signatures.index("Approved by:") :]
    assert f"Date Signed: {fmt(signed[SignatureKind.submitter])}" in prepared
    assert f"Date Signed: {fmt(signed[SignatureKind.approver])}" in approved
    assert fmt(row.datetime_approved) not in signatures

    # The on-screen print view reads the same dates from the version itself.
    detail = client.get(
        f"/sop_tracker/versions/{version['id']}", headers=sop_admin_approver_headers
    ).json()
    assert detail["submitter_signed_at"].startswith("2026-02-23")
    assert detail["approver_signed_at"].startswith("2026-02-24")


def test_unsigned_version_names_who_is_due_to_sign(client, db, sop_admin_headers):
    """A draft has no signatures yet: Prepared by shows its author."""
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    me = _me(client, sop_admin_headers)

    ctx = sop_version_pdf_ctx(
        db,
        company_id=uuid.UUID(me["company_id"]),
        version_id=uuid.UUID(version["id"]),
    )
    assert ctx["signatures"]["submitter"] is None
    assert "Date Signed" not in _render(ctx)
    assert ctx["version"]["owner_name"] == _user_name(db.get(User, uuid.UUID(me["id"])))
    assert ctx["version"]["approver_name"] is None


def test_history_stops_at_the_version_being_printed(
    client, db, sop_admin_approver_headers
):
    """An earlier version's print lists the revisions up to itself; the
    newest version's print lists them all."""
    _set_user_pin(client, sop_admin_approver_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    first = _create_version(client, sop_admin_approver_headers, doc["id"])
    _submit_and_approve(client, sop_admin_approver_headers, first["id"])
    second = _create_version(client, sop_admin_approver_headers, doc["id"])
    _submit_and_approve(client, sop_admin_approver_headers, second["id"])

    first_rev = db.get(SopVersion, uuid.UUID(first["id"])).rev_number
    second_rev = db.get(SopVersion, uuid.UUID(second["id"])).rev_number
    assert second_rev > first_rev

    company_id = uuid.UUID(_me(client, sop_admin_approver_headers)["company_id"])
    old = sop_version_pdf_ctx(
        db, company_id=company_id, version_id=uuid.UUID(first["id"])
    )
    new = sop_version_pdf_ctx(
        db, company_id=company_id, version_id=uuid.UUID(second["id"])
    )
    assert [h["rev_number"] for h in old["history"]] == [first_rev]
    assert [h["rev_number"] for h in new["history"]] == [second_rev, first_rev]


def test_prepared_by_is_the_document_owner_of_the_version(
    client, db, sop_admin_approver_headers, sop_reviewer_headers
):
    """One person raised the revision (the submitter), another owned the
    document then and signed as author: the print names the document owner,
    as Odoo's did, and the version tells the screen who that is."""
    _set_user_pin(client, sop_admin_approver_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    version = _create_version(client, sop_admin_approver_headers, doc["id"])
    _submit_and_approve(client, sop_admin_approver_headers, version["id"])

    submitter = _me(client, sop_admin_approver_headers)
    doc_owner_id = uuid.UUID(_me(client, sop_reviewer_headers)["id"])
    version_id = uuid.UUID(version["id"])
    row = db.get(SopVersion, version_id)
    # Created and submitted by the document's owner: stamped with them.
    assert row.document_owner_id == uuid.UUID(submitter["id"])

    row.document_owner_id = doc_owner_id
    db.commit()

    ctx = sop_version_pdf_ctx(
        db, company_id=uuid.UUID(submitter["company_id"]), version_id=version_id
    )
    doc_owner_name = _user_name(db.get(User, doc_owner_id))
    assert doc_owner_name != _user_name(db.get(User, uuid.UUID(submitter["id"])))
    assert ctx["version"]["owner_name"] == doc_owner_name

    detail = client.get(
        f"/sop_tracker/versions/{version['id']}", headers=sop_admin_approver_headers
    ).json()
    assert detail["document_owner_id"] == str(doc_owner_id)
    assert detail["owner_id"] == submitter["id"]
    listed = client.get(
        f"/sop_tracker/documents/{doc['id']}/versions/",
        headers=sop_admin_approver_headers,
    ).json()["items"]
    assert listed[0]["document_owner_id"] == str(doc_owner_id)


def test_version_without_a_document_owner_falls_back_to_the_submitter(
    client, db, sop_admin_headers
):
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    me = _me(client, sop_admin_headers)
    row = db.get(SopVersion, uuid.UUID(version["id"]))
    row.document_owner_id = None
    db.commit()

    ctx = sop_version_pdf_ctx(
        db, company_id=uuid.UUID(me["company_id"]), version_id=row.id
    )
    assert ctx["version"]["owner_name"] == _user_name(db.get(User, uuid.UUID(me["id"])))
