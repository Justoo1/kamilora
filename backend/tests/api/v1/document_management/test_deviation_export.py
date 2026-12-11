"""The deviation reports, over develop's Deviation Tracker: a deviation is
raised and signed through that module's own API, then exported here with
the three signature images in place. Read-only on its tables throughout."""

from datetime import UTC, datetime

import pytest

from .conftest import (
    BASE,
    SIGNATURE_IMAGE,
    inline_image_count,
    login,
    make_docx,
    make_role_user,
    paragraphs,
    upload,
)

DVT = "/deviation_tracker"

STUDY_SOP_TEMPLATE = make_docx(
    [
        "Deviation {{deviation_number}} ({{Secondary_Classification}}, {{Severity}})",
        "Author: {{Author}} Responsible: {{Responsible_Party}} SD: {{Study_Director_SD}}",
        "Study {{Study_Number}} day {{Study_Days}} animals {{Affected_Animals}} no {{Study_Deviation_Number}}",
        "SOP {{SOP_Number}} §{{SOP_Section_Number}} {{SOP_Section_Title}} on {{Date_of_Occurrence}}",
        "{{Description_of_Deviation_Event}}",
        "{{Impact_Assessment}}",
        "Author signed {{Author_Signed_Date}} {{Author_Signature}}",
        "SD signed {{Study_Director_Signed_Date}} {{Study_Director_Signature}}",
        "Ack {{SD_Acknowledgement_Date}} {{SD_Acknowledgement_Signature}}",
    ]
)

FACILITY_GLP_TEMPLATE = make_docx(
    [
        "{{Responsible_Party}} | {{Facility_Director}} | {{Functional_Area}} | {{GLP_Subsection}} | {{Facility_Deviation_Number}}",
        "Impact: {{Impact_Assessment}}",
        "[{{Author_Signed_Date}}][{{Author_Signature}}]",
    ]
)


#: The signature PIN the Deviation Tracker re-authenticates every signature with.
SIGNATURE_PIN = "2468"


def _dvt_role(client, db, company, group, *, full_name):
    from api.v1.users.models import User
    from core.security import hash_password

    creds = make_role_user(
        client, db, company, groups=[("deviation_tracker", group)], full_name=full_name
    )
    user = db.query(User).filter(User.email == creds["email"]).one()
    user.validation_pin = hash_password(SIGNATURE_PIN)
    db.commit()
    return {"headers": login(client, creds), "pin": SIGNATURE_PIN, **creds}


@pytest.fixture
def investigator(client, db, dm_company):
    return _dvt_role(
        client, db, dm_company, "Deviation Investigator", full_name="Ivan Investigator"
    )


@pytest.fixture
def qa_reviewer(client, db, dm_company):
    return _dvt_role(client, db, dm_company, "QA Reviewer", full_name="Quinn Reviewer")


def _create_deviation(client, investigator, **fields):
    payload = {
        "record_type": "deviation",
        "description": "<p>Temperature excursion</p>",
        "date_of_occurrence": "2026-01-05",
        "reported_by_id": investigator["user_id"],
        "severity": "minor",
        **fields,
    }
    response = client.post(
        f"{DVT}/deviations", headers=investigator["headers"], json=payload
    )
    assert response.status_code == 200, response.text
    return response.json()


def _sign_all_three(client, deviation_id, *, investigator, qa_reviewer):
    """draft → in_progress → reviewed (QA signs) → author_signed (reporter
    signs) → completed (QA signs): the Deviation Tracker's own walk."""

    def post(who, body):
        response = client.post(
            f"{DVT}/deviations/{deviation_id}/transition",
            headers=who["headers"],
            json=body,
        )
        assert response.status_code == 200, response.text

    post(investigator, {"target": "in_progress"})
    # The Deviation Tracker will not let QA review until the investigator
    # has written up the investigation.
    summary = client.patch(
        f"{DVT}/deviations/{deviation_id}",
        headers=investigator["headers"],
        json={"investigation_summary": "Door seal failure."},
    )
    assert summary.status_code == 200, summary.text
    post(
        qa_reviewer,
        {
            "target": "reviewed",
            "pin": qa_reviewer["pin"],
            "signature_image": SIGNATURE_IMAGE,
        },
    )
    post(
        investigator,
        {
            "target": "author_signed",
            "pin": investigator["pin"],
            "signature_image": SIGNATURE_IMAGE,
        },
    )
    patched = client.patch(
        f"{DVT}/deviations/{deviation_id}",
        headers=qa_reviewer["headers"],
        json={"disposition_outcome": "closed_no_capa"},
    )
    assert patched.status_code == 200, patched.text
    post(
        qa_reviewer,
        {
            "target": "completed",
            "reason": "No CAPA required.",
            "pin": qa_reviewer["pin"],
            "signature_image": SIGNATURE_IMAGE,
        },
    )


def test_a_signed_study_sop_deviation_exports_with_three_signatures(
    client, manager, study, investigator, qa_reviewer
):
    deviation = _create_deviation(
        client,
        investigator,
        classification="study",
        secondary_classification="sop",
        study_id=str(study.id),
        sop_number="SOP-12",
        sop_section="4.2",
        sop_section_title="Freezer checks",
        study_day="3",
        affected_animal="Rat 7",
        protocol_deviation_number="PD-01",
        impact_note="<p>Freezer <b>door</b> open</p><p>Second line</p>",
    )
    _sign_all_three(
        client, deviation["id"], investigator=investigator, qa_reviewer=qa_reviewer
    )
    assert (
        upload(
            client,
            manager["headers"],
            entity="deviation",
            discriminator="deviation_study_sop",
            data=STUDY_SOP_TEMPLATE,
        ).status_code
        == 201
    )

    response = client.get(
        f"{BASE}/exports/deviations/{deviation['id']}/report",
        headers=manager["headers"],
    )
    assert response.status_code == 200, response.text
    number = deviation["deviation_number"]
    assert (
        f'filename="{number} Study - SOP deviation.docx"'
        in response.headers["content-disposition"]
    )

    text = paragraphs(response.content)
    assert text[0] == f"Deviation {number} (SOP, Minor)"
    # The study director is the study's, through Study Radar; the reporter is
    # both Author and Responsible Party (Odoo's facility overwrite is gone).
    assert (
        text[1]
        == "Author: Ivan Investigator Responsible: Ivan Investigator SD: Mia Manager"
    )
    assert text[2] == "Study S00042 day 3 animals Rat 7 no PD-01"
    assert text[3] == "SOP SOP-12 §4.2 Freezer checks on 05 Jan 2026"
    # The HTML fields arrived as real paragraphs, not markup and not blanks.
    assert "Temperature excursion" in text
    assert "Freezer door open" in text
    assert "Second line" in text
    today = datetime.now(UTC).strftime("%d %b %Y")
    assert any(p.startswith(f"Author signed {today}") for p in text), text
    assert any(p.startswith(f"SD signed {today}") for p in text), text
    assert any(p.startswith(f"Ack {today}") for p in text), text
    assert inline_image_count(response.content) == 3


def test_an_unsigned_facility_deviation_exports_with_blank_signatures(
    client, db, dm_company, manager, investigator, qa_reviewer
):
    from api.v1.deviation_tracker.models import DeviationResponsible, GlpSubsection

    subsection = (
        db.query(GlpSubsection)
        .filter(GlpSubsection.company_id == dm_company.id)
        .first()
    )
    deviation = _create_deviation(
        client,
        investigator,
        classification="facility",
        secondary_classification="glp",
        facility_deviation_number="FD-2026-03",
        functional_area="animal_care",
        glp_subsection_id=str(subsection.id),
        impact_note="<p>None</p>",
    )
    db.add(
        DeviationResponsible(
            company_id=dm_company.id,
            deviation_id=deviation["id"],
            user_id=qa_reviewer["user_id"],
        )
    )
    db.commit()
    assert (
        upload(
            client,
            manager["headers"],
            entity="deviation",
            discriminator="deviation_facility_glp",
            data=FACILITY_GLP_TEMPLATE,
        ).status_code
        == 201
    )

    response = client.get(
        f"{BASE}/exports/deviations/{deviation['id']}/report",
        headers=manager["headers"],
    )
    assert response.status_code == 200, response.text
    text = paragraphs(response.content)
    assert text[0] == (
        f"Ivan Investigator | Quinn Reviewer | Animal Care | {subsection.name} | FD-2026-03"
    )
    # An HTML field sharing its paragraph with other text is kept as text.
    assert text[1] == "Impact: None"
    assert text[2] == "[][]"
    assert inline_image_count(response.content) == 0


def test_an_unclassified_deviation_cannot_be_exported(client, manager, investigator):
    deviation = _create_deviation(client, investigator)
    response = client.get(
        f"{BASE}/exports/deviations/{deviation['id']}/report",
        headers=manager["headers"],
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "deviation.unclassified"


def test_the_summary_reports_signatures_and_the_template(
    client, manager, reader, investigator, qa_reviewer
):
    deviation = _create_deviation(
        client, investigator, classification="study", secondary_classification="method"
    )
    url = f"{BASE}/exports/deviations/{deviation['id']}"
    before = client.get(url, headers=reader["headers"]).json()
    assert before["discriminator"] == "deviation_study_method"
    assert before["label"] == "Study – Method deviation"
    assert before["template_uploaded"] is False
    assert [s["signed"] for s in before["signatures"]] == [False, False, False]

    _sign_all_three(
        client, deviation["id"], investigator=investigator, qa_reviewer=qa_reviewer
    )
    upload(
        client,
        manager["headers"],
        entity="deviation",
        discriminator="deviation_study_method",
        data=make_docx(["{{Method_Number}}"]),
    )
    after = client.get(url, headers=reader["headers"]).json()
    assert after["template_uploaded"] is True
    assert after["template_ready"] is True
    # Not set up on this deviation: its page shows no button.
    assert after["template_on_record"] is False
    assert [s["signed"] for s in after["signatures"]] == [True, True, True]
    assert all(s["has_image"] for s in after["signatures"])
    by_meaning = {s["meaning"]: s for s in after["signatures"]}
    assert by_meaning["deviation_author_sign"]["signer_name"] == "Ivan Investigator"
    assert by_meaning["deviation_final_sign"]["signer_name"] == "Quinn Reviewer"


def test_rights_and_tenancy(
    client, manager, reader, other_tenant_manager, investigator
):
    deviation = _create_deviation(
        client, investigator, classification="study", secondary_classification="sop"
    )
    upload(
        client,
        manager["headers"],
        entity="deviation",
        discriminator="deviation_study_sop",
        data=make_docx(["{{deviation_number}}"]),
    )
    url = f"{BASE}/exports/deviations/{deviation['id']}/report"
    # Any Documents user exports a deviation report, as in Odoo (no group).
    assert client.get(url, headers=reader["headers"]).status_code == 200
    assert client.get(url, headers=manager["headers"]).status_code == 200
    assert client.get(url, headers=other_tenant_manager["headers"]).status_code == 404
    assert (
        client.get(
            f"{BASE}/exports/deviations/{deviation['id']}",
            headers=other_tenant_manager["headers"],
        ).status_code
        == 404
    )


def test_mapped_variables_print_rich_text_signatures_and_unparseable_tags(
    client, manager, study, investigator, qa_reviewer
):
    """A template naming its variables another way, mapped on the form (Nii,
    2026-10-16): an HTML field still arrives as paragraphs, a signature as an
    image, and a tag Word cannot parse prints the field it was mapped to."""
    deviation = _create_deviation(
        client,
        investigator,
        classification="study",
        secondary_classification="sop",
        study_id=str(study.id),
        study_day="3",
        impact_note="<p>Freezer <b>door</b> open</p>",
    )
    _sign_all_three(
        client, deviation["id"], investigator=investigator, qa_reviewer=qa_reviewer
    )
    created = upload(
        client,
        manager["headers"],
        entity="deviation",
        discriminator="deviation_study_sop",
        data=make_docx(["Day {{Study_Day(s)}}", "{{Impact}}", "Signed {{Sig}}"]),
        tag_map={
            "Study_Day(s)": "Study_Days",
            "Impact": "Impact_Assessment",
            "Sig": "Author_Signature",
        },
        record=deviation["id"],
    )
    assert created.status_code == 201, created.text
    assert created.json()["sample_record"]["label"] == deviation["deviation_number"]
    # Its Record: this deviation's page shows Export Deviation To Word.
    summary = client.get(
        f"{BASE}/exports/deviations/{deviation['id']}", headers=manager["headers"]
    ).json()
    assert summary["template_on_record"] is True

    response = client.get(
        f"{BASE}/exports/deviations/{deviation['id']}/report",
        headers=manager["headers"],
    )
    assert response.status_code == 200, response.text
    text = paragraphs(response.content)
    assert text[0] == "Day 3"
    assert "Freezer door open" in text
    assert inline_image_count(response.content) == 1


def test_a_deviation_record_must_be_of_the_template_kind(
    client, manager, study, investigator
):
    deviation = _create_deviation(
        client,
        investigator,
        classification="study",
        secondary_classification="protocol",
        study_id=str(study.id),
    )
    refused = upload(
        client,
        manager["headers"],
        entity="deviation",
        discriminator="deviation_study_sop",
        data=make_docx(["{{deviation_number}}"]),
        record=deviation["id"],
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "template.record_mismatch"
    assert "Study – Protocol deviation" in refused.json()["message"]
