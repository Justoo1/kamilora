"""Word → PDF, for the "Export to PDF" buttons (SPEC q3, Nii 2026-10-08).

The documents are made as Word files from the company's templates, so the
PDF has to come from the finished `.docx`, not from a second HTML layout that
would drift from the template. LibreOffice is the converter that reproduces
Word's tables, headers, footers and images; it runs headless in the backend
container (`infra/backend.Dockerfile` installs `libreoffice-writer-nogui` and
the metric-compatible fonts the templates use: Liberation for Arial / Times,
Carlito for Calibri, Caladea for Cambria).

Each conversion gets its own throwaway LibreOffice profile directory.
LibreOffice locks its profile, so two exports at the same moment sharing the
default profile would fail or wait on each other; with one profile per call
they run side by side.

Where LibreOffice is not installed (GitHub's test runner, a host without the
new image) the PDF routes answer 503 with a reason, and the Word export
works as before.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

#: Long enough for a 3-page form with images on a busy host; a hung
#: LibreOffice must not hold a web worker for ever.
TIMEOUT_SECONDS = 90

PDF_MIME = "application/pdf"


class PdfUnavailable(Exception):
    """LibreOffice is not installed on this server."""


class PdfConversionError(Exception):
    """LibreOffice ran but produced no PDF; the message carries its output."""


def soffice_path() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def docx_to_pdf(data: bytes, *, timeout: int = TIMEOUT_SECONDS) -> bytes:
    soffice = soffice_path()
    if soffice is None:
        raise PdfUnavailable(
            "PDF export is not available on this server: LibreOffice is not "
            "installed. The Word export works."
        )
    with tempfile.TemporaryDirectory(prefix="dm_pdf_") as tmp:
        folder = Path(tmp)
        source = folder / "document.docx"
        source.write_bytes(data)
        profile = folder / "profile"
        command = [
            soffice,
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--convert-to",
            "pdf",
            "--outdir",
            str(folder),
            str(source),
        ]
        try:
            result = subprocess.run(
                command, capture_output=True, timeout=timeout, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise PdfConversionError(
                f"The PDF conversion took longer than {timeout} seconds."
            ) from exc
        output = folder / "document.pdf"
        if not output.exists():
            detail = (result.stderr or result.stdout or b"").decode(errors="replace")
            raise PdfConversionError(
                "The PDF conversion failed: " + (detail.strip()[:300] or "no output")
            )
        return output.read_bytes()
