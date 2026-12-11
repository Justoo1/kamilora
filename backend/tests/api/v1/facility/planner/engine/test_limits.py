"""Upload limits added in the port: a Word file that unpacks too large, or a PDF with too many
pages, is refused before it is parsed (docs/FACILITY_STUDY_PLANNER_DESIGN.md, section 7)."""

import io
import zipfile

import pytest

from api.v1.facility.planner.engine import blocks, pdfdoc
from api.v1.facility.planner.engine.blocks import DocumentTooLarge, docx_to_html


def _docx(body: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", body)
    return buf.getvalue()


def test_small_docx_reads():
    xml = (
        f'<w:document xmlns:w="{blocks.W[1:-1]}"><w:body><w:p><w:r><w:t>Group 1</w:t></w:r></w:p>'
        "</w:body></w:document>"
    ).encode()
    assert "Group 1" in docx_to_html(_docx(xml))


def test_docx_that_unpacks_too_large_is_refused(monkeypatch):
    monkeypatch.setattr(blocks, "MAX_DOCX_XML_BYTES", 1024)
    data = _docx(b"<w:document>" + b" " * 4096 + b"</w:document>")
    assert len(data) < 1024  # small on the wire, large unpacked
    with pytest.raises(DocumentTooLarge):
        docx_to_html(data)


def test_pdf_page_limit(monkeypatch):
    monkeypatch.setattr(pdfdoc, "MAX_PDF_PAGES", 2)
    pdfdoc._check_pages(2)
    with pytest.raises(DocumentTooLarge):
        pdfdoc._check_pages(3)
