"""Study planner, phase 5: protocols and amendments.

Ported from Alf Botchway's Study Scheduler (``v2/protocols.py``): a study's
protocol, or an amendment, uploaded after the design is read with the same
engine (Word, PDF, HTML or text), compared with the study model, and the
reviewer takes the protocol's version of each difference or keeps the design's.
Taking changes saves a new version of the study model, which goes back to
review (and so needs approving and applying again, as after any model change).
An amendment states only what changes, so what it leaves out is not listed as
missing. The file is kept as uploaded; every step is noted on the reservation.
"""

from __future__ import annotations

import hashlib
import logging
import zipfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.storage import open_stored, store_bytes
from core.validators import field_error

from .design import (
    _analysis_or_404,
    _assert_plannable,
    _back_to_review,
    _note,
    _reservation,
    _snapshot,
    _user_name,
    get_plan,
    library_for,
)
from .engine import checks as engine_checks
from .engine import compare as engine_compare
from .engine import protocol as engine_protocol
from .engine import serialize
from .engine.blocks import DocumentTooLarge
from .models import FacilityStudyProtocol

logger = logging.getLogger(__name__)

KINDS = {"protocol": "Protocol", "amendment": "Amendment"}
MAX_BYTES = 25 * 1024 * 1024
TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".html": "text/html",
    ".htm": "text/html",
    ".txt": "text/plain",
}


def _rows(db: Session, reservation_id: UUID) -> list[FacilityStudyProtocol]:
    return (
        db.query(FacilityStudyProtocol)
        .filter(FacilityStudyProtocol.reservation_id == reservation_id)
        .order_by(FacilityStudyProtocol.number.desc())
        .all()
    )


def _differences(model: dict, p: FacilityStudyProtocol) -> list[dict[str, Any]]:
    diffs = engine_compare.compare(model, p.model, p.facts or {})
    if p.kind == "amendment":
        diffs = [d for d in diffs if d["kind"] != "missing"]
    return diffs


def _out(
    db: Session, a, p: FacilityStudyProtocol, with_diffs: bool = True
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": p.id,
        "number": p.number,
        "kind": p.kind,
        "kind_label": KINDS.get(p.kind, p.kind),
        "filename": p.filename,
        "status": p.status,
        "uploaded_at": p.created_at,
        "uploaded_by": _user_name(db, p.uploaded_by_id) if p.uploaded_by_id else None,
        "applied_at": p.applied_at,
        "applied_version": p.applied_version,
        "compared_version": p.compared_version,
        "notes": (p.facts or {}).get("notes", []),
        "choices": p.choices or {},
        "questions": [
            q["text"]
            for q in (p.model or {}).get("questions", [])
            if q.get("severity") != "note"
        ][:20],
    }
    if with_diffs:
        diffs = _differences(a.model, p)
        for d in diffs:
            d["choice"] = (p.choices or {}).get(d["id"])
        out["differences"] = diffs
        out["model_version"] = a.version
    return out


def list_protocols(
    db: Session, *, company_id: UUID, reservation_id: UUID
) -> dict[str, Any]:
    reservation = _reservation(db, reservation_id, company_id)
    a = _analysis_or_404(db, reservation)
    rows = _rows(db, reservation.id)
    return {
        "latest": _out(db, a, rows[0]) if rows else None,
        "history": [_out(db, a, r, with_diffs=False) for r in rows],
        "kinds": [{"code": k, "label": v} for k, v in KINDS.items()],
    }


def upload(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    filename: str,
    data: bytes,
    kind: str,
) -> dict[str, Any]:
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    a = _analysis_or_404(db, reservation)
    if kind not in KINDS:
        raise field_error("kind", "Choose protocol or amendment.")
    name = PurePath(filename or "protocol").name[:255] or "protocol"
    ext = PurePath(name).suffix.lower()
    if ext not in TYPES:
        raise field_error(
            "file", "Upload the protocol as a Word (.docx), PDF, HTML or text file."
        )
    if not data:
        raise field_error("file", "This file is empty.")
    if len(data) > MAX_BYTES:
        raise field_error(
            "file", f"This file is larger than {MAX_BYTES // (1024 * 1024)} MB."
        )
    try:
        canonical, _design_html, model, facts = engine_protocol.read_protocol(
            data, name, library_for(db, company_id)
        )
    except DocumentTooLarge as exc:
        raise field_error("file", str(exc)) from exc
    except (zipfile.BadZipFile, KeyError) as exc:
        raise field_error(
            "file", "This file can't be read as a Word document (.docx)."
        ) from exc
    except Exception as exc:  # noqa: BLE001 - a malformed file must not be a 500
        logger.warning("protocol %s could not be read: %r", name, exc)
        raise field_error(
            "file",
            "This file couldn't be read. Is it a PDF or Word file with text in it (not a scan)?",
        ) from exc
    mdict = serialize.model_to_dict(model)
    if not mdict.get("groups") and not mdict.get("procedures"):
        raise field_error(
            "file",
            "Nothing to plan was found in this file. Is it the study protocol, with text in it (not a scan)?",
        )
    backend, key = store_bytes(
        data,
        subdir=f"facility/study-protocols/{company_id}",
        filename=f"{uuid4()}{ext}",
        mime_type=TYPES[ext],
    )
    number = (
        db.query(func.max(FacilityStudyProtocol.number))
        .filter(FacilityStudyProtocol.reservation_id == reservation.id)
        .scalar()
        or 0
    ) + 1
    p = FacilityStudyProtocol(
        company_id=company_id,
        reservation_id=reservation.id,
        number=number,
        kind=kind,
        filename=name,
        mime_type=TYPES[ext],
        file_backend=backend,
        file_key=key,
        checksum=hashlib.sha256(data).hexdigest(),
        html=canonical,
        model=mdict,
        facts=asdict(facts),
        status="compared",
        choices={},
        compared_version=a.version,
        uploaded_by_id=user_id,
    )
    db.add(p)
    safe_flush(db)
    n = len([d for d in _differences(a.model, p) if d["kind"] != "info"])
    _note(
        db,
        reservation,
        user_id,
        f"**{KINDS[kind]} {number} uploaded:** {name}. Compared with study model version "
        f"{a.version}: {n} difference(s) to review.",
    )
    safe_commit(db)
    return list_protocols(db, company_id=company_id, reservation_id=reservation.id)


def _protocol(
    db: Session, reservation_id: UUID, protocol_id: UUID
) -> FacilityStudyProtocol:
    p = (
        db.query(FacilityStudyProtocol)
        .filter(
            FacilityStudyProtocol.reservation_id == reservation_id,
            FacilityStudyProtocol.id == protocol_id,
        )
        .first()
    )
    if p is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="That protocol isn't on this reservation."
        )
    return p


def apply(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    protocol_id: UUID,
    choices: dict[str, str],
    version: int | None,
) -> dict[str, Any]:
    """Record the reviewer's choice for each difference; take the protocol's
    version of those chosen ("protocol") into a new version of the study model."""
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    a = _analysis_or_404(db, reservation)
    if version is not None and version != a.version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Someone saved this study model meanwhile (now version {a.version}). Reload it.",
        )
    p = _protocol(db, reservation.id, protocol_id)
    diffs = {d["id"]: d for d in _differences(a.model, p) if d["kind"] != "info"}
    bad = [
        k
        for k, v in choices.items()
        if k not in diffs or v not in ("protocol", "design")
    ]
    if bad:
        raise field_error(
            "choices",
            "Some choices don't match the current differences. Reload the page.",
        )
    if not choices:
        raise field_error(
            "choices",
            "Choose the protocol's or the design's version of at least one difference.",
        )
    take = {k: v for k, v in choices.items() if v == "protocol"}
    p.choices = {**(p.choices or {}), **choices}
    label = f"{KINDS.get(p.kind, p.kind)} {p.number} ({p.filename})"
    if take:
        new, taken = engine_compare.apply(a.model, p.model, take)
        m = serialize.model_from_dict(new)
        m.questions = [q for q in m.questions if not q.id.startswith("check_")]
        engine_checks.run_checks(m, library_for(db, company_id))
        a.model = serialize.model_to_dict(m)
        a.version += 1
        was_approved = _back_to_review(a)
        _snapshot(db, a, user_id, "edit", f"{label}: took {len(taken)} change(s)"[:500])
        p.status = "applied"
        p.applied_version = a.version
        p.applied_by_id, p.applied_at = user_id, datetime.now(UTC)
    else:
        was_approved = False
        p.status = "applied" if p.status == "applied" else "reviewed"
    kept = [diffs[k]["title"] for k, v in choices.items() if v == "design"]
    _note(
        db,
        reservation,
        user_id,
        f"**{label} reviewed.**"
        + (
            f" Took the protocol's {', '.join(diffs[k]['title'] for k in take)} (study model version {a.version})."
            if take
            else ""
        )
        + (f" Kept the design's {', '.join(kept)}." if kept else "")
        + (
            " Approval withdrawn; the study model needs approving again."
            if was_approved
            else ""
        ),
    )
    safe_commit(db)
    return {
        "protocols": list_protocols(
            db, company_id=company_id, reservation_id=reservation.id
        ),
        "plan": get_plan(db, company_id=company_id, reservation_id=reservation.id),
    }


def protocol_file(
    db: Session, *, company_id: UUID, reservation_id: UUID, protocol_id: UUID
) -> tuple[FacilityStudyProtocol, bytes]:
    reservation = _reservation(db, reservation_id, company_id)
    p = _protocol(db, reservation.id, protocol_id)
    try:
        handle = open_stored(p.file_backend, p.file_key)
    except FileNotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="The protocol file is missing from storage.",
        ) from exc
    try:
        data = handle.read()
    finally:
        handle.close()
    if hashlib.sha256(data).hexdigest() != p.checksum:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="The stored protocol doesn't match its checksum.",
        )
    return p, data
