"""search_documents: passages of effective SOPs and Document Library files,
returned only to readers who can open the record (its read verbs and its
per-record rule), cited by reference and section; library reads logged."""

import uuid

import pytest

from api.v1.ai_assistant.doc_index import chunks, html_to_text, sync_index
from api.v1.ai_assistant.models import AIDocChunk
from api.v1.ai_assistant.tool_context import build_tool_context
from api.v1.ai_assistant.tools import execute_tool
from tests.helpers.users import bearer_for_email, create_verified_user


def _user(db, company_id, *groups: tuple[str, str]):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"docs_{uuid.uuid4().hex[:10]}@test.com"
    user = create_verified_user(db, email=email, company_id=company_id)
    for app_name, name in (("ai_assistant", "AI Assistant User"), *groups):
        group = db.query(SecurityGroup).filter_by(app_name=app_name, name=name).one()
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company_id))
    db.commit()
    return {"id": user.id, "headers": bearer_for_email(email)}


def _search(db, user, q):
    ctx = build_tool_context(db, user_id=user["id"], conversation_id=uuid.uuid4())
    outcome = execute_tool(db, ctx, name="search_documents", arguments={"q": q})
    assert outcome.status == "ok", outcome.content
    return outcome.content


class TestText:
    def test_html_becomes_readable_paragraphs(self):
        assert html_to_text(
            "<p>Wear <b>gloves</b>&nbsp;now.</p><ul><li>One</li></ul>"
        ) == ("Wear gloves now.\n\nOne")

    def test_chunks_respect_the_size_and_keep_every_word(self):
        text = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(20))
        pieces = list(chunks(text, size=500))
        assert all(len(p) <= 500 for p in pieces)
        assert sum(p.count("word") for p in pieces) == 20 * 60


@pytest.fixture
def effective_sop(client, db, seeded_company):
    """An active SOP document whose effective revision 2 says how to gown."""
    from api.v1.sop_tracker.models import (
        Document,
        Procedure,
        SopVersion,
        SopVersionState,
    )

    admin = _user(db, seeded_company.id, ("sop_tracker", "Document Admin"))
    suffix = uuid.uuid4().hex[:6]
    type_row = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Type {suffix}", "code_prefix": f"GW-{suffix}"},
        headers=admin["headers"],
    ).json()
    doc_body = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Barrier gowning {suffix}", "type_id": type_row["id"]},
        headers=admin["headers"],
    ).json()
    doc = db.query(Document).filter(Document.id == uuid.UUID(doc_body["id"])).one()
    version = SopVersion(
        company_id=doc.company_id,
        document_id=doc.id,
        owner_id=doc.owner_id,
        state=SopVersionState.approved,
        rev_number=2,
        is_effective=True,
        safety="<p>Wear <b>sterile gloves</b> before entering the barrier.</p>",
    )
    db.add(version)
    db.flush()
    db.add(
        Procedure(
            company_id=doc.company_id,
            version_id=version.id,
            name="Gowning",
            content="<p>Put on the coverall, then the overshoes.</p>",
            depth=0,
        )
    )
    db.commit()
    return {"doc": doc, "admin": admin, "prefix": type_row["code_prefix"]}


class TestSops:
    def test_indexed_and_cited_for_a_reader(self, db, effective_sop):
        sync_index(db)
        found = _search(db, effective_sop["admin"], "sterile gloves barrier")
        assert f'"reference": "{effective_sop["prefix"]}:001:02"' in found
        assert '"section": "Safety"' in found
        assert f"/sop-tracker/documents/{effective_sop['doc'].id}" in found

        procedure = _search(db, effective_sop["admin"], "coverall overshoes")
        assert '"section": "Gowning"' in procedure

    def test_hidden_from_someone_without_sop_access(
        self, db, seeded_company, effective_sop
    ):
        sync_index(db)
        outsider = _user(db, seeded_company.id)
        found = _search(db, outsider, "sterile gloves barrier")
        assert '"passages": []' in found

    def test_archiving_the_document_drops_its_passages(self, db, effective_sop):
        sync_index(db)
        doc = effective_sop["doc"]
        doc.active = False
        db.commit()
        sync_index(db)
        assert db.query(AIDocChunk).filter(AIDocChunk.res_id == doc.id).count() == 0


class TestDocumentLibrary:
    def test_folder_access_decides_and_reads_are_logged(
        self, client, db, seeded_company
    ):
        import io

        import docx

        from api.v1.document_library.models import DlAccessLog
        from api.v1.security_groups.models import SecurityGroup

        team = SecurityGroup(
            company_id=seeded_company.id,
            name=f"Balance team {uuid.uuid4().hex[:6]}",
            app_name="dl_test_team",
            permissions="read",
        )
        db.add(team)
        db.commit()
        manager = _user(db, seeded_company.id, ("document_library", "Document Manager"))
        insider = _user(db, seeded_company.id, ("document_library", "Document Reader"))
        outsider = _user(db, seeded_company.id, ("document_library", "Document Reader"))
        from api.v1.security_groups.models import UserGroup

        db.add(
            UserGroup(
                user_id=insider["id"], group_id=team.id, company_id=seeded_company.id
            )
        )
        db.commit()

        folder = client.post(
            "/document_library/folders",
            json={"name": f"Balances {uuid.uuid4().hex[:6]}"},
            headers=manager["headers"],
        ).json()
        client.put(
            f"/document_library/folders/{folder['id']}/access",
            json={
                "inherit_access": False,
                "entries": [{"group_id": str(team.id), "level": "read"}],
            },
            headers=manager["headers"],
        )
        word = docx.Document()
        word.add_heading("Calibration", level=1)
        word.add_paragraph("Check the balance with the 200 g reference weight daily.")
        buffer = io.BytesIO()
        word.save(buffer)
        uploaded = client.post(
            "/document_library/documents",
            data={"folder_id": folder["id"]},
            files={
                "file": ("balance.docx", buffer.getvalue(), "application/octet-stream")
            },
            headers=manager["headers"],
        )
        assert uploaded.status_code == 201, uploaded.text
        document_id = uuid.UUID(uploaded.json()["id"])

        sync_index(db)

        found = _search(db, insider, "reference weight balance")
        assert '"section": "Calibration"' in found
        assert "200 g reference weight" in found
        assert '"passages": []' in _search(db, outsider, "reference weight balance")

        reads = db.query(DlAccessLog).filter(
            DlAccessLog.document_id == document_id, DlAccessLog.action == "ai_read"
        )
        assert [r.user_id for r in reads] == [insider["id"]]


class TestPdfText:
    """A PDF's text is read page by page — with pdfplumber, or pypdf when an
    image lacks it (both are in requirements.txt)."""

    def _pdf(self) -> bytes:
        from weasyprint import HTML

        return HTML(
            string=(
                "<p>Page one: autoclave cycle at 121 C.</p>"
                "<p style='page-break-before: always'>Page two: log the load.</p>"
            )
        ).write_pdf()

    def test_pages_become_passages(self):
        from api.v1.ai_assistant.doc_index import _pdf_pages

        pages = dict(_pdf_pages(self._pdf()))
        assert "autoclave cycle" in pages[1]
        assert "log the load" in pages[2]

    def test_falls_back_to_pypdf(self, monkeypatch):
        import builtins

        from api.v1.ai_assistant.doc_index import _pdf_pages

        real_import = builtins.__import__

        def without_pdfplumber(name, *args, **kwargs):
            if name == "pdfplumber":
                raise ImportError(name)
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", without_pdfplumber)
        pages = dict(_pdf_pages(self._pdf()))
        assert "autoclave cycle" in pages[1]
