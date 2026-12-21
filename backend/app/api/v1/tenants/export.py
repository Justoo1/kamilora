"""A school's full export (Phase 15e): one zip with a CSV file per table of
its rows and every file it stored, kept for :data:`KEEP_DAYS` days.

Asked for by the school's administrators (Settings → Subscription, open
even while the school is switched off or closed) or an operator; written by
the Celery task ``app.tasks.tenants.export_school``. Sign-in secrets and keys
are left out (``school_data.SECRET_COLUMN``). The zip is the platform's own
file: counted against no plan, and deleted when it expires.
"""

from __future__ import annotations

import base64
import contextlib
import csv
import enum
import io
import json
import logging
import os
import re
import tempfile
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from core import storage
from core.config import config
from core.db import safe_commit

from . import accounts, school_data
from .accounts import log
from .models import ExportState, TntAccount, TntExport, TntStorageObject

logger = logging.getLogger(__name__)

KEEP_DAYS = 7
#: An export still waiting after this long lost its message (a worker
#: restarted without its task, a broker purge); one running this long, its
#: worker. Either is marked failed, so the school can ask again.
QUEUED_HOURS = 1
RUNNING_HOURS = 6
BATCH = 2000
FOLDER = "school-exports"


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes | bytearray | memoryview):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dict | list):
        return json.dumps(value, default=str, ensure_ascii=False)
    if isinstance(value, enum.Enum):
        return str(value.value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal | UUID):
        return str(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "school"


# ── Asking for one ────────────────────────────────────────────────────────────


def give_up_stale(db: Session, school_id: UUID | None = None) -> int:
    """Mark exports that will never finish as failed (see QUEUED_HOURS).
    All schools' when ``school_id`` is None (the hourly run). Commits."""
    now = accounts.now()
    query = db.query(TntExport).filter(
        or_(
            and_(
                TntExport.state == ExportState.queued,
                TntExport.created_at < now - timedelta(hours=QUEUED_HOURS),
            ),
            and_(
                TntExport.state == ExportState.running,
                TntExport.updated_at < now - timedelta(hours=RUNNING_HOURS),
            ),
        )
    )
    if school_id is not None:
        query = query.filter(TntExport.school_id == school_id)
    rows = query.all()
    for row in rows:
        row.state = ExportState.failed
        row.error = "It never finished. Ask for a new export."
        row.finished_at = now
        account = (
            db.query(TntAccount).filter(TntAccount.school_id == row.school_id).first()
        )
        if account is not None:
            log(
                db,
                account,
                "export",
                "An export never finished and was given up. Ask for a new one.",
                visible_to_school=True,
            )
    if rows:
        safe_commit(db)
    return len(rows)


def busy(db: Session, account: TntAccount) -> TntExport | None:
    give_up_stale(db, account.school_id)
    return (
        db.query(TntExport)
        .filter(
            TntExport.school_id == account.school_id,
            TntExport.state.in_([ExportState.queued, ExportState.running]),
        )
        .first()
    )


def request(
    db: Session, account: TntAccount, *, actor_id: UUID, by_operator: bool
) -> TntExport:
    if account.school_id is None or account.deleted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This school's data is deleted.")
    if busy(db, account) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An export is already being made. It will be listed here when ready.",
        )
    row = TntExport(
        school_id=account.school_id,
        requested_by_id=actor_id,
        requested_by_name=accounts.actor_label(db, actor_id),
    )
    db.add(row)
    log(
        db,
        account,
        "export",
        "Export asked for by the people who run the server."
        if by_operator
        else "Export asked for.",
        actor_id=actor_id,
        visible_to_school=True,
    )
    safe_commit(db)
    from app.tasks.tenants import export_school

    export_school.delay(str(row.id))
    return row


def exports_for(db: Session, account: TntAccount) -> list[TntExport]:
    if account.school_id is None:
        return []
    return (
        db.query(TntExport)
        .filter(TntExport.school_id == account.school_id)
        .order_by(TntExport.created_at.desc())
        .limit(10)
        .all()
    )


def downloadable(row: TntExport) -> bool:
    return (
        row.state == ExportState.ready
        and row.key is not None
        and (row.expires_at is None or row.expires_at > accounts.now())
    )


def download(db: Session, account: TntAccount, export_id: UUID) -> StreamingResponse:
    row = db.get(TntExport, export_id)
    if row is None or row.school_id != account.school_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Export not found.")
    if not downloadable(row):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This export has expired. Ask for a new one."
            if row.state == ExportState.ready
            else "This export isn't ready.",
        )
    try:
        stream = storage.open_stored(row.backend, row.key)
    except Exception as exc:  # missing object / storage outage
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "The export file could not be found."
        ) from exc
    name = os.path.basename(row.key)
    return StreamingResponse(
        iter(lambda: stream.read(64 * 1024), b""),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# ── Writing it (the task) ─────────────────────────────────────────────────────


def _write_table(db: Session, zf: zipfile.ZipFile, table, school_id: UUID) -> int:
    columns = school_data.exported_columns(table)
    if not columns:
        return 0
    result = db.execute(
        select(*columns)
        .where(school_data.belongs(table, school_id))
        .execution_options(yield_per=BATCH)
    )
    count = 0
    handle = text = writer = None
    try:
        for batch in result.partitions(BATCH):
            if handle is None:
                handle = zf.open(f"data/{table.name}.csv", "w", force_zip64=True)
                text = io.TextIOWrapper(handle, encoding="utf-8", newline="")
                writer = csv.writer(text)
                writer.writerow([c.name for c in columns])
            for row in batch:
                writer.writerow([_cell(v) for v in row])
                count += 1
    finally:
        if text is not None:
            text.flush()
            text.detach()
        if handle is not None:
            handle.close()
    return count


def _write_files(
    db: Session, zf: zipfile.ZipFile, school_id: UUID
) -> tuple[int, list[str]]:
    copied, missing = 0, []
    objects = (
        db.query(TntStorageObject)
        .filter(TntStorageObject.school_id == school_id)
        .order_by(TntStorageObject.key)
        .all()
    )
    for obj in objects:
        try:
            source = storage.open_stored(obj.backend, obj.key)
        except Exception:  # noqa: BLE001 — listed in the manifest instead
            missing.append(obj.key)
            continue
        try:
            with zf.open(f"files/{obj.key}", "w", force_zip64=True) as target:
                while chunk := source.read(64 * 1024):
                    target.write(chunk)
            copied += 1
        finally:
            close = getattr(source, "close", None)
            if close:
                close()
    return copied, missing


def write(db: Session, export_id: UUID) -> None:
    """Make the export. Runs on the worker; never raises."""
    row = db.get(TntExport, export_id)
    if row is None or row.state != ExportState.queued:
        return
    account = db.query(TntAccount).filter(TntAccount.school_id == row.school_id).first()
    row.state = ExportState.running
    safe_commit(db)
    school_id = row.school_id
    fd, path = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        counts: dict[str, int] = {}
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for table in school_data.plan().tables:
                n = _write_table(db, zf, table, school_id)
                if n:
                    counts[table.name] = n
            copied, missing = _write_files(db, zf, school_id)
            zf.writestr("README.txt", _readme(account, counts, copied, missing))
        stamp = accounts.now().strftime("%Y%m%d-%H%M")
        name = f"{_slug(account.school_name if account else 'school')}-{stamp}.zip"
        backend, key = storage.store_file(
            path,
            subdir=f"{FOLDER}/{school_id}/{row.id.hex[:8]}",
            filename=name,
            mime_type="application/zip",
        )
        row.backend, row.key = backend, key
        row.size = os.path.getsize(path)
        row.state = ExportState.ready
        row.finished_at = accounts.now()
        row.expires_at = row.finished_at + timedelta(days=KEEP_DAYS)
        if account is not None:
            log(
                db,
                account,
                "export",
                f"Export ready: {sum(counts.values())} rows in {len(counts)} tables "
                f"and {accounts.count_text(copied, 'file')}. It can be downloaded for {KEEP_DAYS} days.",
                visible_to_school=True,
            )
        safe_commit(db)
    except Exception as exc:  # noqa: BLE001 — reported on the row
        logger.exception("tenants: export %s failed", export_id)
        db.rollback()
        row = db.get(TntExport, export_id)
        row.state = ExportState.failed
        row.error = str(exc)[:500]
        row.finished_at = accounts.now()
        if account is not None:
            log(
                db,
                account,
                "export",
                "The export failed. Ask for it again.",
                visible_to_school=True,
            )
        safe_commit(db)
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


def _readme(account, counts: dict[str, int], copied: int, missing: list[str]) -> str:
    lines = [
        f"{config.APP_NAME}: export of {account.school_name if account else 'a school'}",
        f"Made {accounts.now().isoformat(timespec='minutes')} (UTC).",
        "",
        "data/<table>.csv: one file per table holding the school's rows. Sign-in",
        "passwords, secrets, tokens and keys are left out. Binary columns are",
        "base64; lists and objects are JSON.",
        "files/: every file the school stored, under its storage key.",
        "",
        "Rows per table:",
        *[f"  {name}: {n}" for name, n in sorted(counts.items())],
        "",
        f"Files: {copied}",
    ]
    if missing:
        lines += [
            "",
            "Files listed but not found in storage:",
            *[f"  {k}" for k in missing],
        ]
    return "\n".join(lines) + "\n"


def drop_expired(db: Session) -> int:
    """Delete expired export files (the rows stay, as history). Hourly."""
    rows = (
        db.query(TntExport)
        .filter(
            TntExport.state == ExportState.ready,
            TntExport.key.isnot(None),
            TntExport.expires_at < accounts.now(),
        )
        .all()
    )
    for row in rows:
        storage.delete_stored(row.backend, row.key, _record_gone=False)
        row.key = None
    if rows:
        safe_commit(db)
    return len(rows)
