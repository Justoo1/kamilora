"""The document index behind ``search_documents``: passages of effective SOPs
and Document Library files, full-text searchable in Postgres.

Full-text search first (``tsvector`` + GIN), no embeddings: it needs no new
extension or service in any region, and SOP questions are mostly about the
words in them ("gowning", "euthanasia", "balance calibration"). The index is
derived data — ``sync_index`` brings it in line with the sources and can be
re-run at any time; it never changes a source record.

What is indexed:

- **SOPs** — each active document's effective version (the highest
  ``rev_number`` with ``is_effective``): its six content sections and its
  procedures, one section per passage group, cited by the document code the
  UI shows (``KG:041:02``).
- **Document Library** — each active document's current version, when it is
  a PDF, a Word file or plain text and at most ``MAX_FILE_BYTES``; PDFs by
  page, Word files by heading.

Access is never decided here. Each passage keeps the Chatter key of its
record (``sop_documents`` / ``dl_document``) and the search re-checks it for
the reader every time (``tools/documents.py``).

This module reads the SOP and Document Library models; it sits outside
``tools/`` for the same reason ``record_threads.py`` does.
"""

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from html.parser import HTMLParser
from uuid import UUID

from sqlalchemy.orm import Session

from core.config import config
from core.loggers import logger

from .models import AIDocChunk

CHUNK_CHARS = 1500
MAX_DOC_CHARS = 200_000
MAX_FILE_BYTES = 20 * 1024 * 1024
# Documents (re)indexed per run, so one run stays short; the rest follow.
MAX_DOCUMENTS_PER_RUN = 200

SOP_SECTIONS = (
    ("content", "Content"),
    ("definitions", "Definitions"),
    ("safety", "Safety"),
    ("equipment_and_materials", "Equipment and Materials"),
    ("references", "References"),
    ("attachments_appendices", "Attachments and Appendices"),
)
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT_TYPES = ("text/plain", "text/markdown", "text/csv")
INDEXED_TYPES = (PDF, DOCX, *TEXT_TYPES)


@dataclass(frozen=True)
class Passage:
    section: str | None
    text: str


@dataclass(frozen=True)
class Source:
    """One record's current version, ready to be indexed."""

    source: str
    res_model: str
    res_id: UUID
    company_id: UUID
    version_id: UUID
    reference: str
    title: str
    link: str


# ── Text ─────────────────────────────────────────────────────────────────────

_BLOCK_TAGS = {
    "p", "div", "br", "li", "ul", "ol", "tr", "table",
    "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "section",
}  # fmt: skip


class _TextOnly(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCK_TAGS:
            self.parts.append("\n\n" if tag != "br" else "\n")

    def handle_endtag(self, tag):
        if tag in _BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html: str | None) -> str:
    """Rich text as readable plain text: tags dropped, entities decoded,
    blocks kept apart by blank lines."""
    if not html:
        return ""
    parser = _TextOnly()
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def chunks(text: str, size: int = CHUNK_CHARS) -> Iterator[str]:
    """Paragraph-aligned pieces of at most ``size`` characters."""
    buffer = ""
    for paragraph in (p.strip() for p in text.split("\n\n")):
        if not paragraph:
            continue
        while len(paragraph) > size:
            if buffer:
                yield buffer
                buffer = ""
            cut = paragraph.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            yield paragraph[:cut].strip()
            paragraph = paragraph[cut:].strip()
        if buffer and len(buffer) + len(paragraph) + 2 > size:
            yield buffer
            buffer = ""
        buffer = f"{buffer}\n\n{paragraph}" if buffer else paragraph
    if buffer:
        yield buffer


# ── Sources ──────────────────────────────────────────────────────────────────


def _sop_sources(db: Session) -> dict[tuple[str, UUID], tuple[Source, object]]:
    from api.v1.sop_tracker.models import Document, DocumentType, SopVersion
    from api.v1.sop_tracker.services.documents import compute_document_code

    rows = (
        db.query(SopVersion, Document, DocumentType)
        .join(Document, SopVersion.document_id == Document.id)
        .join(DocumentType, Document.type_id == DocumentType.id)
        .filter(SopVersion.is_effective.is_(True), Document.active.is_(True))
        .order_by(SopVersion.rev_number)
        .all()
    )
    out: dict[tuple[str, UUID], tuple[Source, object]] = {}
    for version, document, type_ in rows:  # later revisions overwrite earlier
        out[("sop_documents", document.id)] = (
            Source(
                source="sop",
                res_model="sop_documents",
                res_id=document.id,
                company_id=document.company_id,
                version_id=version.id,
                reference=compute_document_code(document, type_, version.rev_number),
                title=document.name,
                link=f"/sop-tracker/documents/{document.id}",
            ),
            version,
        )
    return out


def _library_sources(db: Session) -> dict[tuple[str, UUID], tuple[Source, object]]:
    from api.v1.document_library.models import DlDocument, DlDocumentVersion

    rows = (
        db.query(DlDocument, DlDocumentVersion)
        .join(DlDocumentVersion, DlDocument.current_version_id == DlDocumentVersion.id)
        .filter(
            DlDocument.state == "active",
            DlDocumentVersion.purged_at.is_(None),
            DlDocumentVersion.mime_type.in_(INDEXED_TYPES),
            DlDocumentVersion.size_bytes <= MAX_FILE_BYTES,
        )
        .all()
    )
    return {
        ("dl_document", document.id): (
            Source(
                source="document_library",
                res_model="dl_document",
                res_id=document.id,
                company_id=document.company_id,
                version_id=version.id,
                reference=document.name[:120],
                title=document.name,
                link=f"/document-library/documents/{document.id}",
            ),
            version,
        )
        for document, version in rows
    }


def _sop_passages(db: Session, version) -> Iterator[Passage]:
    from api.v1.sop_tracker.models import Procedure

    for field, label in SOP_SECTIONS:
        text = html_to_text(getattr(version, field))
        for piece in chunks(text):
            yield Passage(label, piece)
    procedures = (
        db.query(Procedure)
        .filter(Procedure.version_id == version.id)
        .order_by(Procedure.depth, Procedure.sequence)
        .all()
    )
    for procedure in procedures:
        text = html_to_text(procedure.content)
        for piece in chunks(text):
            yield Passage(procedure.name[:255], piece)


def _pdf_pages(data: bytes) -> Iterator[tuple[int, str]]:
    """Each page's text: pdfplumber when installed (better layout), else
    pypdf — the same pairing as the Facility planner's PDF reader. Both are
    in requirements.txt; an image built before they were added has neither,
    and every PDF then fails to index (logged) until it is rebuilt."""
    try:
        import pdfplumber
    except ImportError:
        from pypdf import PdfReader

        for number, page in enumerate(PdfReader(io.BytesIO(data)).pages, start=1):
            yield number, page.extract_text() or ""
        return
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            yield number, page.extract_text() or ""


def _file_passages(version) -> Iterator[Passage]:
    from core.storage import open_stored

    with open_stored(version.storage_backend, version.storage_key) as handle:
        data = handle.read(MAX_FILE_BYTES + 1)
    if version.mime_type == PDF:
        for number, text in _pdf_pages(data):
            for piece in chunks(text):
                yield Passage(f"Page {number}", piece)
    elif version.mime_type == DOCX:
        import docx

        heading: str | None = None
        body: list[str] = []

        def flush() -> Iterator[Passage]:
            for piece in chunks("\n\n".join(body)):
                yield Passage(heading, piece)

        for paragraph in docx.Document(io.BytesIO(data)).paragraphs:
            style = (paragraph.style.name or "") if paragraph.style else ""
            if style.startswith("Heading") and paragraph.text.strip():
                yield from flush()
                heading, body = paragraph.text.strip()[:255], []
            elif paragraph.text.strip():
                body.append(paragraph.text)
        yield from flush()
    else:
        for piece in chunks(data.decode("utf-8", errors="replace")):
            yield Passage(None, piece)


# ── Sync ─────────────────────────────────────────────────────────────────────


def _write(db: Session, source: Source, passages: Iterator[Passage]) -> int:
    """Replace the record's passages. A version with no readable text (a
    scanned PDF, an empty SOP) still gets one empty passage, so it is found
    by its title and not downloaded again every run."""
    db.query(AIDocChunk).filter(
        AIDocChunk.res_model == source.res_model, AIDocChunk.res_id == source.res_id
    ).delete(synchronize_session=False)
    written = total = 0
    for passage in passages:
        total += len(passage.text)
        if total > MAX_DOC_CHARS:
            break
        db.add(_chunk(source, passage, written))
        written += 1
    if not written:
        db.add(_chunk(source, Passage(None, ""), 0))
    db.commit()
    return written


def _chunk(source: Source, passage: Passage, position: int) -> AIDocChunk:
    return AIDocChunk(
        company_id=source.company_id,
        source=source.source,
        res_model=source.res_model,
        res_id=source.res_id,
        source_version_id=source.version_id,
        reference=source.reference,
        title=source.title[:255],
        section=passage.section,
        link=source.link,
        position=position,
        content=passage.text,
    )


def sync_index(db: Session) -> dict[str, int]:
    """Bring the index in line with the sources: drop passages of records
    that left (archived, trashed) or moved to a new version, index what is
    new. A source that cannot be read is logged and retried next run."""
    wanted = {**_sop_sources(db), **_library_sources(db)}
    indexed = {
        (res_model, res_id): version_id
        for res_model, res_id, version_id in db.query(
            AIDocChunk.res_model, AIDocChunk.res_id, AIDocChunk.source_version_id
        ).distinct()
    }
    removed = 0
    for key in set(indexed) - set(wanted):
        removed += (
            db.query(AIDocChunk)
            .filter(AIDocChunk.res_model == key[0], AIDocChunk.res_id == key[1])
            .delete(synchronize_session=False)
        )
    db.commit()

    stale = [
        key
        for key, (source, _) in wanted.items()
        if indexed.get(key) != source.version_id
    ]
    indexed_now = failed = 0
    for key in stale[:MAX_DOCUMENTS_PER_RUN]:
        source, version = wanted[key]
        try:
            passages = (
                _sop_passages(db, version)
                if source.source == "sop"
                else _file_passages(version)
            )
            _write(db, source, passages)
            indexed_now += 1
        except Exception:  # noqa: BLE001 — one unreadable file must not stop the run
            db.rollback()
            failed += 1
            logger.exception(
                "ai_assistant: could not index %s %s", source.res_model, source.res_id
            )
    return {
        "indexed": indexed_now,
        "removed_chunks": removed,
        "failed": failed,
        "waiting": max(len(stale) - MAX_DOCUMENTS_PER_RUN, 0),
    }


def log_library_reads(db: Session, ctx, rows: list[AIDocChunk]) -> None:
    """One Document Library access-log entry (``ai_read``) per document the
    user was just shown passages of — the library logs every read."""
    from api.v1.document_library.models import DlAccessLog

    seen: set[UUID] = set()
    for row in rows:
        if row.res_model != "dl_document" or row.res_id in seen:
            continue
        seen.add(row.res_id)
        db.add(
            DlAccessLog(
                company_id=row.company_id,
                document_id=row.res_id,
                version_id=row.source_version_id,
                user_id=ctx.user_id,
                action="ai_read",
                user_agent=f"{config.APP_NAME} AI Assistant",
            )
        )
    if seen:
        db.commit()
