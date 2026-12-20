"""Word and Excel previews: shown in the browser as a PDF made from the file.

QA staff open a document before deciding to download it (team decision
2026-11-19). A browser shows a PDF but not a Word or Excel file, so the
server converts the version to PDF with LibreOffice, headless — the same
converter ``document_management`` uses for its Word exports, and the one that
keeps Word's tables, headers and images — the first time someone previews
it, stores the PDF and reuses it from then on (``dl_version_preview``). The
version's own file is never changed; downloading still gives the original.

Spreadsheets are exported with each sheet on a single page, so a wide sheet
reads as one table rather than being cut into print pages.

Each conversion gets its own throwaway LibreOffice profile (LibreOffice
locks its profile, so two previews at once would otherwise wait on each
other) and a time limit, so a hung conversion never holds a worker.
Where LibreOffice (Writer for Word, Calc for Excel) is not installed, a
Word/Excel preview answers 503 and downloading still works.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.storage import delete_stored, open_stored, store_bytes

from ..models import DlDocumentVersion, DlVersionPreview
from .files import PREVIEW_AS_PDF, STORAGE_SUBDIR

#: A large workbook on a busy host; a hung LibreOffice must not hold a worker.
TIMEOUT_SECONDS = 90

#: Spreadsheets: every sheet on one page (LibreOffice 7.4+).
_CALC_FILTER = (
    'pdf:calc_pdf_Export:{"SinglePageSheets":{"type":"boolean","value":"true"}}'
)
_SPREADSHEETS = {"xlsx", "xls"}


class PreviewUnavailable(Exception):
    """LibreOffice is not installed on this server."""


class PreviewFailed(Exception):
    """LibreOffice ran but made no PDF."""


def soffice_path() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def office_to_pdf(data: bytes, ext: str, *, timeout: int = TIMEOUT_SECONDS) -> bytes:
    soffice = soffice_path()
    if soffice is None:
        raise PreviewUnavailable()
    with tempfile.TemporaryDirectory(prefix="dl_preview_") as tmp:
        folder = Path(tmp)
        source = folder / f"document.{ext}"
        source.write_bytes(data)
        target = _CALC_FILTER if ext in _SPREADSHEETS else "pdf"
        try:
            result = subprocess.run(
                [
                    soffice,
                    "--headless",
                    "--norestore",
                    f"-env:UserInstallation=file://{folder / 'profile'}",
                    "--convert-to",
                    target,
                    "--outdir",
                    str(folder / "out"),
                    str(source),
                ],
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise PreviewFailed("the conversion took too long") from exc
        pdf = folder / "out" / "document.pdf"
        if not pdf.exists():
            output = (result.stderr or result.stdout or b"").decode(errors="replace")
            # Calc or Writer missing shows up as "source file could not be loaded".
            if "could not be loaded" in output:
                raise PreviewUnavailable()
            raise PreviewFailed(output.strip()[:300] or "no PDF was produced")
        return pdf.read_bytes()


def _cached(db: Session, version: DlDocumentVersion) -> bytes | None:
    row = (
        db.query(DlVersionPreview)
        .filter(DlVersionPreview.version_id == version.id)
        .first()
    )
    if row is None:
        return None
    try:
        stream = open_stored(row.storage_backend, row.storage_key)
        try:
            data = stream.read()
        finally:
            stream.close()
    except Exception:
        data = None
    if data is None or hashlib.sha256(data).hexdigest() != row.checksum_sha256:
        # A lost or altered cached PDF is simply made again.
        db.delete(row)
        db.flush()
        return None
    return data


def preview_pdf(db: Session, version: DlDocumentVersion, original: bytes) -> bytes:
    """The PDF a Word/Excel version is previewed as. ``original`` is the
    version's own bytes, already checked against its checksum."""
    cached = _cached(db, version)
    if cached is not None:
        return cached
    try:
        pdf = office_to_pdf(original, PREVIEW_AS_PDF[version.mime_type])
    except PreviewUnavailable as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Word and Excel previews aren't available on this server right now. "
            "Download the file to open it.",
        ) from exc
    except PreviewFailed as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "This file couldn't be prepared for preview. Download it to open it.",
        ) from exc
    backend, key = store_bytes(
        pdf,
        subdir=f"{STORAGE_SUBDIR}/{version.company_id}/{version.document_id}/previews",
        filename=f"{uuid.uuid4()}.pdf",
        mime_type="application/pdf",
        company_id=version.company_id,
    )
    try:
        db.add(
            DlVersionPreview(
                company_id=version.company_id,
                version_id=version.id,
                storage_backend=backend,
                storage_key=key,
                checksum_sha256=hashlib.sha256(pdf).hexdigest(),
            )
        )
        safe_commit(db)
    except Exception:
        db.rollback()
        delete_stored(backend, key)
        # Someone previewed it at the same moment and stored theirs first.
        theirs = _cached(db, version)
        if theirs is not None:
            return theirs
        raise
    return pdf


def drop_previews(db: Session, version_ids: list) -> list[tuple[str, str]]:
    """Remove the cached previews of these versions (a purge). Returns the
    stored files to delete once the caller has committed."""
    rows = (
        db.query(DlVersionPreview)
        .filter(DlVersionPreview.version_id.in_(version_ids))
        .all()
    )
    files = [(r.storage_backend, r.storage_key) for r in rows]
    for row in rows:
        db.delete(row)
    return files
