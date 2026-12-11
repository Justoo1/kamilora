import uuid

import pytest

from core.config import config


def _new_type_payload(prefix: str = "DT") -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"{prefix}-{suffix}",
    }


def _create_type(client, headers) -> dict:
    response = client.post(
        "/sop_tracker/document_types/", json=_new_type_payload(), headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_doc(client, headers, type_id: str) -> dict:
    name = f"Versioned Doc {uuid.uuid4().hex[:6]}"
    response = client.post(
        "/sop_tracker/documents/",
        json={"name": name, "type_id": type_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _valid_content() -> dict:
    return {
        "content": "Step 1: do the thing.",
        "definitions": "Acronym definitions go here.",
        "safety": "PPE required.",
        "equipment_and_materials": "Pipette, gloves.",
        "references": "ISO 9001.",
        "attachments_appendices": "See Appendix A.",
        "reason_for_change": "Initial draft.",
    }


def _create_version(client, headers, doc_id: str) -> dict:
    response = client.post(
        f"/sop_tracker/documents/{doc_id}/versions/",
        json=_valid_content(),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_user_pin(client, headers, pin: str = "1234"):
    resp = client.put(
        "/users/me/pin",
        json={"current_password": "TestPassword123!", "new_pin": pin},
        headers=headers,
    )
    assert resp.status_code in (200, 204), resp.text


def _sign_payload(pin: str = "1234") -> dict:
    return {
        "signature_image": "data:image/png;base64,AAAA",
        "pin": pin,
    }


@pytest.fixture
def reviewer_feature_on(monkeypatch):
    """Flip FEATURE_SOP_REVIEWER on for the duration of a test — the module
    stays mounted for every region; this only enables the sub-feature.

    The "flag off" tests in this file need no matching opt-out fixture: the
    autouse `_default_feature_sop_reviewer_off` in conftest.py already pins
    the flag off for every sop_tracker test by default, regardless of a
    developer's local backend/.env.
    """
    monkeypatch.setattr(config, "FEATURE_SOP_REVIEWER", True)


# ── Flag off (default) — no regression to the existing submit -> inqueue path ──


def test_flag_off_submit_still_goes_straight_to_inqueue(client, sop_admin_headers):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_headers,
    )
    assert response.status_code in (200, 201), response.text
    assert response.json()["state"] == "inqueue"


def test_flag_off_review_endpoint_404s_even_for_a_reviewer(
    client, sop_admin_headers, sop_reviewer_headers
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_reviewer_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text
    assert submit.json()["state"] == "inqueue"

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/review",
        json=_sign_payload(),
        headers=sop_reviewer_headers,
    )
    assert response.status_code == 404, response.text


# ── Flag on ──────────────────────────────────────────────────────────────────


def test_flag_on_submit_routes_through_in_review(
    client, sop_admin_headers, reviewer_feature_on
):
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_headers,
    )
    assert response.status_code in (200, 201), response.text
    assert response.json()["state"] == "in_review"


def test_flag_on_review_then_approve_full_cycle(
    client, db, sop_admin_approver_headers, sop_reviewer_headers, reviewer_feature_on
):
    from api.v1.sop_tracker.models import Signature, SignatureKind

    _set_user_pin(client, sop_admin_approver_headers)
    _set_user_pin(client, sop_reviewer_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    version = _create_version(client, sop_admin_approver_headers, doc["id"])

    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_approver_headers,
    )
    assert submit.status_code in (200, 201), submit.text
    assert submit.json()["state"] == "in_review"

    # Approving before review is done is impossible: approve_version only
    # ever fires from `inqueue`, which in_review hasn't reached yet.
    early_approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_sign_payload(),
        headers=sop_admin_approver_headers,
    )
    assert early_approve.status_code == 409, early_approve.text

    review = client.post(
        f"/sop_tracker/versions/{version['id']}/review",
        json=_sign_payload(),
        headers=sop_reviewer_headers,
    )
    assert review.status_code in (200, 201), review.text
    assert review.json()["state"] == "inqueue"
    assert review.json()["reviewer_signature_id"] is not None

    db.expire_all()
    version_uuid = uuid.UUID(version["id"])
    reviewer_sig = (
        db.query(Signature)
        .filter(
            Signature.version_id == version_uuid,
            Signature.kind == SignatureKind.reviewer,
        )
        .first()
    )
    assert reviewer_sig is not None

    approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_sign_payload(),
        headers=sop_admin_approver_headers,
    )
    assert approve.status_code in (200, 201), approve.text
    assert approve.json()["state"] == "approved"


def test_flag_on_review_requires_review_permission(
    client, sop_admin_headers, sop_user_headers, reviewer_feature_on
):
    """sop_user_headers holds Document User only — no SOP Reviewer add-on."""
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_user_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/review",
        json=_sign_payload(),
        headers=sop_user_headers,
    )
    assert response.status_code == 403, response.text


def test_flag_on_review_wrong_state_409(
    client, sop_admin_headers, sop_reviewer_headers, reviewer_feature_on
):
    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_reviewer_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    # Still draft — never submitted.

    response = client.post(
        f"/sop_tracker/versions/{version['id']}/review",
        json=_sign_payload(),
        headers=sop_reviewer_headers,
    )
    assert response.status_code == 409, response.text


def test_flag_on_approver_can_reject_directly_from_in_review(
    client, sop_admin_headers, sop_super_user_headers, reviewer_feature_on
):
    """Review is sign-off only — a reviewer has no reject power. An approver
    may still reject at either stage, per _REJECTABLE_STATES."""
    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text
    assert submit.json()["state"] == "in_review"

    reject = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Needs more detail before it even reaches review."},
        headers=sop_super_user_headers,
    )
    assert reject.status_code in (200, 201), reject.text
    assert reject.json()["state"] == "rejected"


def test_flag_on_reject_after_review_clears_reviewer_signoff_and_resubmit_re_reviews(
    client,
    db,
    sop_admin_headers,
    sop_reviewer_headers,
    sop_super_user_headers,
    reviewer_feature_on,
):
    from api.v1.sop_tracker.models import Signature, SignatureKind

    _set_user_pin(client, sop_admin_headers)
    _set_user_pin(client, sop_reviewer_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    version_uuid = uuid.UUID(version["id"])

    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text

    review = client.post(
        f"/sop_tracker/versions/{version['id']}/review",
        json=_sign_payload(),
        headers=sop_reviewer_headers,
    )
    assert review.status_code in (200, 201), review.text
    assert review.json()["state"] == "inqueue"

    db.expire_all()
    assert (
        db.query(Signature)
        .filter(
            Signature.version_id == version_uuid,
            Signature.kind == SignatureKind.reviewer,
        )
        .count()
        == 1
    )

    reject = client.post(
        f"/sop_tracker/versions/{version['id']}/reject",
        json={"reason": "Found a safety gap during approval."},
        headers=sop_super_user_headers,
    )
    assert reject.status_code in (200, 201), reject.text
    assert reject.json()["state"] == "rejected"

    db.expire_all()
    assert (
        db.query(Signature)
        .filter(
            Signature.version_id == version_uuid,
            Signature.kind == SignatureKind.reviewer,
        )
        .count()
        == 0
    )

    resubmit = client.post(
        f"/sop_tracker/versions/{version['id']}/resubmit",
        headers=sop_admin_headers,
    )
    assert resubmit.status_code in (200, 201), resubmit.text
    assert resubmit.json()["state"] == "in_review"


# ── PDF report: a "Reviewed by:" row between submitter and approver ────────


def _assert_pdf(resp):
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    assert len(resp.content) > 1000


def test_pdf_flag_off_renders_with_no_reviewer_row(client, sop_admin_approver_headers):
    """Regression: the version PDF must still render when the region has
    never enabled the reviewer sub-feature — same two rows as before."""
    _set_user_pin(client, sop_admin_approver_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    version = _create_version(client, sop_admin_approver_headers, doc["id"])
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_approver_headers,
    )
    assert submit.status_code in (200, 201), submit.text

    approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_sign_payload(),
        headers=sop_admin_approver_headers,
    )
    assert approve.status_code in (200, 201), approve.text

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}/pdf?inline=true",
        headers=sop_admin_approver_headers,
    )
    _assert_pdf(resp)


def test_pdf_context_flag_on_includes_reviewer_row(
    client, db, sop_admin_approver_headers, sop_reviewer_headers, reviewer_feature_on
):
    """With FEATURE_SOP_REVIEWER on, the version PDF context carries a
    reviewer row (name + signature image) positioned between submitter and
    approver — see templates/reports/sop_tracker/sop_version.html."""
    from api.v1.sop_tracker.report_contexts import sop_version_pdf_ctx

    _set_user_pin(client, sop_admin_approver_headers)
    _set_user_pin(client, sop_reviewer_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    version = _create_version(client, sop_admin_approver_headers, doc["id"])

    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_approver_headers,
    )
    assert submit.status_code in (200, 201), submit.text

    review = client.post(
        f"/sop_tracker/versions/{version['id']}/review",
        json=_sign_payload(),
        headers=sop_reviewer_headers,
    )
    assert review.status_code in (200, 201), review.text

    approve = client.post(
        f"/sop_tracker/versions/{version['id']}/approve",
        json=_sign_payload(),
        headers=sop_admin_approver_headers,
    )
    assert approve.status_code in (200, 201), approve.text

    company_id = uuid.UUID(
        client.get("/users/me", headers=sop_admin_approver_headers).json()["company_id"]
    )
    ctx = sop_version_pdf_ctx(
        db, company_id=company_id, version_id=uuid.UUID(version["id"])
    )
    assert ctx["reviewer_enabled"] is True
    assert ctx["signatures"]["reviewer"] is not None
    assert ctx["signatures"]["reviewer"]["image"]
    assert ctx["version"]["reviewer_name"]

    # Render the actual template and check the row lands where the report is
    # supposed to put it: between "Prepared by:" (submitter) and "Approved
    # by:" (approver), not merely present somewhere on the page.
    from core.report_engine import _env

    html = _env.get_template("sop_tracker/sop_version.html").render(ctx)
    assert "Reviewed by:" in html
    prepared_at = html.index("Prepared by:")
    reviewed_at = html.index("Reviewed by:")
    approved_at = html.index("Approved by:")
    assert prepared_at < reviewed_at < approved_at

    resp = client.get(
        f"/sop_tracker/versions/{version['id']}/pdf?inline=true",
        headers=sop_admin_approver_headers,
    )
    _assert_pdf(resp)


def test_pdf_context_flag_off_has_no_reviewer_row(client, db, sop_admin_headers):
    from api.v1.sop_tracker.report_contexts import sop_version_pdf_ctx

    _set_user_pin(client, sop_admin_headers)
    type_row = _create_type(client, sop_admin_headers)
    doc = _create_doc(client, sop_admin_headers, type_row["id"])
    version = _create_version(client, sop_admin_headers, doc["id"])
    submit = client.post(
        f"/sop_tracker/versions/{version['id']}/submit",
        json=_sign_payload(),
        headers=sop_admin_headers,
    )
    assert submit.status_code in (200, 201), submit.text

    company_id = uuid.UUID(
        client.get("/users/me", headers=sop_admin_headers).json()["company_id"]
    )
    ctx = sop_version_pdf_ctx(
        db, company_id=company_id, version_id=uuid.UUID(version["id"])
    )
    assert ctx["reviewer_enabled"] is False
    assert ctx["signatures"]["reviewer"] is None
    assert ctx["version"]["reviewer_name"] is None

    from core.report_engine import _env

    html = _env.get_template("sop_tracker/sop_version.html").render(ctx)
    assert "Reviewed by:" not in html


def test_pdf_history_prints_odoo_html_reason_as_text(
    client, db, sop_admin_approver_headers
):
    """Odoo-migrated versions carry reason_for_change as markup; the PDF
    history prints the words, not the tags, and has no Author column."""
    from api.v1.sop_tracker.models import SopVersion
    from api.v1.sop_tracker.report_contexts import sop_version_pdf_ctx
    from core.report_engine import _env

    _set_user_pin(client, sop_admin_approver_headers)
    type_row = _create_type(client, sop_admin_approver_headers)
    doc = _create_doc(client, sop_admin_approver_headers, type_row["id"])
    version = _create_version(client, sop_admin_approver_headers, doc["id"])
    for action in ("submit", "approve"):
        resp = client.post(
            f"/sop_tracker/versions/{version['id']}/{action}",
            json=_sign_payload(),
            headers=sop_admin_approver_headers,
        )
        assert resp.status_code in (200, 201), resp.text

    row = db.get(SopVersion, uuid.UUID(version["id"]))
    row.reason_for_change = (
        "<div> <p style='font-size: 1em !important; font-family: \"Times New "
        "Roman\", Times, serif;'>Biennial &amp; review.</p> </div>"
    )
    db.commit()

    company_id = uuid.UUID(
        client.get("/users/me", headers=sop_admin_approver_headers).json()["company_id"]
    )
    ctx = sop_version_pdf_ctx(
        db, company_id=company_id, version_id=uuid.UUID(version["id"])
    )
    assert ctx["history"][0]["reason_for_change"] == "Biennial & review."
    assert "author_name" not in ctx["history"][0]

    html = _env.get_template("sop_tracker/sop_version.html").render(ctx)
    history = html[html.index(">HISTORY<") : html.index(">SIGNATURES<")]
    assert "Biennial &amp; review." in history
    assert "&lt;p" not in history
    assert "Author" not in history
