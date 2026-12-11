"""Export to PDF (SPEC q3): the same rendered Word file, converted.

The conversion itself runs LibreOffice, which the backend image installs and
GitHub's test runner does not; the real-conversion test runs where
LibreOffice is present (the dev container) and is skipped elsewhere. The
routing, naming and error handling are tested with the converter swapped
out, everywhere.
"""

import pytest

from api.v1.document_management import pdf

from .conftest import BASE, make_docx, upload

FAKE_PDF = b"%PDF-1.7 fake"


@pytest.fixture
def co_template(client, manager):
    response = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=make_docx(["Change Order {{study_number}}"]),
    )
    assert response.status_code == 201, response.text


def test_pdf_is_the_rendered_word_file_converted(
    client, manager, study, co_template, monkeypatch
):
    seen = {}

    def convert(data, **kwargs):
        seen["docx"] = data
        return FAKE_PDF

    monkeypatch.setattr(pdf, "docx_to_pdf", convert)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order",
        headers=manager["headers"],
        params={"format": "pdf"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert (
        'filename="S00042 Change Order.pdf"' in response.headers["content-disposition"]
    )
    assert response.content == FAKE_PDF
    assert seen["docx"][:2] == b"PK"  # the Word file went in


def test_pdf_answers_503_with_a_reason_when_libreoffice_is_missing(
    client, manager, study, co_template, monkeypatch
):
    monkeypatch.setattr(pdf, "soffice_path", lambda: None)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order",
        headers=manager["headers"],
        params={"format": "pdf"},
    )
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "document.pdf_unavailable"
    # The Word export is unaffected.
    word = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order", headers=manager["headers"]
    )
    assert word.status_code == 200


def test_an_unknown_format_is_refused(client, manager, study, co_template):
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order",
        headers=manager["headers"],
        params={"format": "odt"},
    )
    assert response.status_code == 422


def test_pdf_keeps_the_export_rights(client, reader, study, co_template, monkeypatch):
    monkeypatch.setattr(pdf, "docx_to_pdf", lambda data, **kw: FAKE_PDF)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order",
        headers=reader["headers"],
        params={"format": "pdf"},
    )
    assert response.status_code == 403


@pytest.mark.skipif(
    pdf.soffice_path() is None, reason="LibreOffice is not installed here"
)
def test_libreoffice_converts_a_real_document(client, manager, study, co_template):
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order",
        headers=manager["headers"],
        params={"format": "pdf"},
    )
    assert response.status_code == 200, response.text
    assert response.content.startswith(b"%PDF-")
    assert b"S00042" in response.content or len(response.content) > 1000
