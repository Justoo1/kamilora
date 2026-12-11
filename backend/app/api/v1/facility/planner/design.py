"""Study planner, phase 1: a reservation's study design → study model → review.

Ported from Alf Botchway's Study Scheduler v2 services (lab-scheduling
hand-over of 2026-11-27), re-homed on a Facility reservation:

* the design comes from an upload or from the confirmed sales order of the
  reservation's Study Radar study (Additional info and/or chosen lines; the
  order's terms and conditions are never read);
* the engine reads it into a study model with questions;
* questions are answered (count-check answers change the model; other answers
  are recorded and the model is adjusted in the editor, as in Alf's version),
  the model can be edited, and it is approved by someone with ``approve_plan``;
* every version of the model is kept, and every step is noted on the
  reservation's Chatter.

docs/FACILITY_STUDY_PLANNER_DESIGN.md is the design.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import re
import unicodedata
import zipfile
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.storage import open_stored, store_bytes
from core.validators import field_error

from ..models import FacilityReservation, ReservationState
from .engine import checks as engine_checks
from .engine import describe, reader, serialize
from .engine.blocks import DocumentTooLarge
from .engine.library import DEFAULT
from .models import (
    ANALYSIS_APPROVED,
    ANALYSIS_REVIEW,
    DESIGN_SOURCE_FILE,
    DESIGN_SOURCE_SALE_ORDER,
    FacilityDesignAnalysis,
    FacilityDesignAnalysisVersion,
    FacilityProcedureLibraryEntry,
    FacilityStudyDesign,
)

logger = logging.getLogger(__name__)

ENGINE_VERSION = reader.READER_VERSION
OPEN_SEVERITIES = ("error", "decision")
MAX_DESIGN_BYTES = 10 * 1024 * 1024
ANSWER_MAX = 500
NOTE_MAX = 500
#: File types the engine reads, and the type each is stored and sent back as.
DESIGN_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".html": "text/html",
    ".htm": "text/html",
    ".txt": "text/plain",
}
LIBRARY_KEY = re.compile(r"^[a-z0-9_]{1,64}$")
REASON_LABELS = {
    "read": "Read",
    "reread": "Read again",
    "edit": "Model edited",
    "answer": "Question answered",
    "approve": "Approved",
}


# ── Helpers ─────────────────────────────────────────────────────────────────


def _user_name(db: Session, user_id: UUID | None) -> str:
    from api.v1.sop_tracker.services.sop_chatter import user_display_name
    from api.v1.users.models import User

    if user_id is None:
        return "System"
    return user_display_name(db.query(User).filter(User.id == user_id).first())


def _reservation(
    db: Session, reservation_id: UUID, company_id: UUID
) -> FacilityReservation:
    reservation = (
        db.query(FacilityReservation)
        .filter(
            FacilityReservation.id == reservation_id,
            FacilityReservation.company_id == company_id,
        )
        .first()
    )
    if reservation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Reservation not found")
    return reservation


_STATE_LABELS = {ReservationState.done: "done", ReservationState.cancel: "cancelled"}


def _assert_plannable(reservation: FacilityReservation) -> None:
    """A done or cancelled reservation is read-only (CB-27), its plan included."""
    if reservation.state in _STATE_LABELS:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Reservation {reservation.reservation_no} is "
                f"{_STATE_LABELS[reservation.state]}; its study plan can't be changed."
            ),
        )


def _note(
    db: Session, reservation: FacilityReservation, user_id: UUID | None, body: str
) -> None:
    """A system note on the reservation's Chatter (not deletable, CB-26)."""
    from api.v1.chatter.schemas import MessageCreate, MessageType
    from api.v1.chatter.services import post_message

    post_message(
        db,
        res_model="facility.reservation",
        res_id=reservation.id,
        company_id=reservation.company_id,
        author_id=user_id,
        auto_follow=False,
        notify_followers=False,
        is_system=True,
        data=MessageCreate(body=body, message_type=MessageType.note, is_internal=True),
    )


# ── Procedure library ───────────────────────────────────────────────────────


def _library_rows(db: Session, company_id: UUID) -> list[FacilityProcedureLibraryEntry]:
    return (
        db.query(FacilityProcedureLibraryEntry)
        .filter(FacilityProcedureLibraryEntry.company_id == company_id)
        .all()
    )


def library_for(db: Session, company_id: UUID):
    """The built-in library with the company's own entries laid over it."""
    return serialize.library_from_rows(
        [r.entry for r in _library_rows(db, company_id) if r.active]
    )


def list_library(db: Session, company_id: UUID) -> list[dict[str, Any]]:
    stored = {r.key: r for r in _library_rows(db, company_id)}
    built_in = {d.key for d in DEFAULT}
    return [
        {
            **serialize.entry_to_dict(e),
            "customised": e.key in stored,
            "built_in": e.key in built_in,
        }
        for e in library_for(db, company_id).entries
    ]


def put_library_entry(
    db: Session, company_id: UUID, user_id: UUID, key: str, entry: dict[str, Any]
) -> dict[str, Any]:
    if not LIBRARY_KEY.match(key):
        raise field_error(
            "key", "Key may use lower-case letters, digits and _ only (up to 64)."
        )
    entry = {**entry, "key": key}
    try:
        # Validates the shape and that every heading pattern compiles.
        serialize.library_from_rows([entry])
    except Exception as exc:  # noqa: BLE001 - shown to the user as a plain message
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"This library entry can't be used: {exc}",
        ) from exc
    row = next((r for r in _library_rows(db, company_id) if r.key == key), None)
    if row is None:
        row = FacilityProcedureLibraryEntry(
            company_id=company_id, key=key, entry=entry, updated_by_id=user_id
        )
        db.add(row)
    else:
        row.entry, row.updated_by_id, row.active = entry, user_id, True
    safe_commit(db)
    logger.info("procedure library entry %s saved by %s", key, user_id)
    return next(x for x in list_library(db, company_id) if x["key"] == key)


def set_library_kind(
    db: Session, company_id: UUID, user_id: UUID, keys: list[str], kind: str
) -> list[str]:
    """Make ``kind`` the kind of work of the procedures ``keys`` (as editing
    each in the Procedure Library would). Returns their names. Does not commit."""
    entries = {e.key: e for e in library_for(db, company_id).entries}
    unknown = [k for k in keys if k not in entries]
    if unknown:
        raise field_error(
            "procedure_keys", "Choose procedures from the Procedure Library only."
        )
    rows = {r.key: r for r in _library_rows(db, company_id)}
    names = []
    for key in dict.fromkeys(keys):
        entry = {**serialize.entry_to_dict(entries[key]), "skill": kind, "key": key}
        row = rows.get(key)
        if row is None:
            db.add(
                FacilityProcedureLibraryEntry(
                    company_id=company_id, key=key, entry=entry, updated_by_id=user_id
                )
            )
        else:
            row.entry, row.updated_by_id, row.active = entry, user_id, True
        names.append(entries[key].name)
    return names


def reset_library_entry(db: Session, company_id: UUID, key: str) -> None:
    row = next((r for r in _library_rows(db, company_id) if r.key == key), None)
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="This entry has no saved changes."
        )
    db.delete(row)
    safe_commit(db)


# ── Designs ─────────────────────────────────────────────────────────────────


def _current_design(db: Session, reservation_id: UUID) -> FacilityStudyDesign | None:
    return (
        db.query(FacilityStudyDesign)
        .filter(
            FacilityStudyDesign.reservation_id == reservation_id,
            FacilityStudyDesign.superseded_at.is_(None),
        )
        .first()
    )


_SPACES = re.compile(r"[   -​  　]+")
_BLANK_RUNS = re.compile(r"\n{3,}")


def normalize_design_text(raw: str | None) -> str:
    """One form for design text whatever it came from (Alf's sources.py):
    NFKC, one line ending, runs of spaces collapsed (tabs kept), at most one
    blank line in a row. The checksum is taken over this."""
    if not raw:
        return ""
    text_ = unicodedata.normalize("NFKC", raw).replace("\r\n", "\n").replace("\r", "\n")
    text_ = "\n".join(_SPACES.sub(" ", line).rstrip() for line in text_.split("\n"))
    return _BLANK_RUNS.sub("\n\n", text_).strip()


def _read(content: bytes | str, filename: str, library) -> tuple[str, Any]:
    """Run the engine, turning a file it can't read into a plain message."""
    try:
        return reader.read(content, filename, library)
    except DocumentTooLarge as exc:
        raise field_error("file", str(exc)) from exc
    except (zipfile.BadZipFile, KeyError) as exc:
        raise field_error(
            "file", "This file can't be read as a Word document (.docx)."
        ) from exc
    except Exception as exc:  # noqa: BLE001 - a malformed file must not be a 500
        logger.warning("study design %s could not be read: %r", filename, exc)
        raise field_error(
            "file",
            "This design couldn't be read. Save it as .docx, PDF, HTML or text and try again.",
        ) from exc


def _design_content(design: FacilityStudyDesign) -> tuple[bytes | str, str]:
    if design.source_kind == DESIGN_SOURCE_FILE:
        handle = open_stored(design.file_backend, design.file_key)
        try:
            data = handle.read()
        finally:
            handle.close()
        if hashlib.sha256(data).hexdigest() != design.checksum:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="The stored design file doesn't match its checksum. Upload it again.",
            )
        return data, design.filename or "design"
    return design.design_text or "", "design.html"


def _derive_title(model_title: str | None, fallback: str | None) -> str | None:
    title = (model_title or "").strip() or (fallback or "").strip()
    return title[:255] or None


def _snapshot(
    db: Session,
    a: FacilityDesignAnalysis,
    user_id: UUID | None,
    reason: str,
    note: str | None = None,
) -> None:
    db.add(
        FacilityDesignAnalysisVersion(
            company_id=a.company_id,
            analysis_id=a.id,
            design_id=a.design_id,
            version=a.version,
            reason=reason,
            note=note,
            model=copy.deepcopy(a.model),
            answers=copy.deepcopy(a.answers or {}),
            changed_by_id=user_id,
        )
    )


def _analysis(db: Session, reservation_id: UUID) -> FacilityDesignAnalysis | None:
    return (
        db.query(FacilityDesignAnalysis)
        .filter(FacilityDesignAnalysis.reservation_id == reservation_id)
        .first()
    )


def _read_into_analysis(
    db: Session,
    reservation: FacilityReservation,
    design: FacilityStudyDesign,
    user_id: UUID,
    parsed: tuple[str, Any] | None = None,
) -> FacilityDesignAnalysis:
    """Read ``design`` into the reservation's analysis: a first read creates
    it; a later one replaces the model and keeps the answers to questions that
    still exist. Either way the model goes (back) to review. ``parsed`` is the
    engine's result when the caller has just read the design itself."""
    if parsed is None:
        content, filename = _design_content(design)
        parsed = _read(content, filename, library_for(db, reservation.company_id))
    html, m = parsed
    data = serialize.model_to_dict(m)
    design.title = _derive_title(m.title, design.title)
    a = _analysis(db, reservation.id)
    if a is None:
        a = FacilityDesignAnalysis(
            company_id=reservation.company_id,
            reservation_id=reservation.id,
            design_id=design.id,
            status=ANALYSIS_REVIEW,
            engine_version=ENGINE_VERSION,
            design_html=html,
            model=data,
            answers={},
            version=1,
        )
        db.add(a)
        safe_flush(db)
        reason = "read"
    else:
        keep = {q["id"] for q in data["questions"]}
        a.answers = {k: v for k, v in (a.answers or {}).items() if k in keep}
        a.design_id = design.id
        a.model, a.design_html, a.engine_version = data, html, ENGINE_VERSION
        a.version += 1
        a.status = ANALYSIS_REVIEW
        a.approved_by_id = a.approved_at = None
        reason = "reread"
    _snapshot(db, a, user_id, reason)
    return a


def _questions_line(a: FacilityDesignAnalysis) -> str:
    open_q = _open(a)
    errors = sum(1 for q in open_q if q["severity"] == "error")
    decisions = len(open_q) - errors
    return f"{errors} problem(s) and {decisions} decision(s) to answer."


def _supersede(db: Session, reservation_id: UUID) -> FacilityStudyDesign | None:
    old = _current_design(db, reservation_id)
    if old is not None:
        old.superseded_at = datetime.now(UTC)
        safe_flush(db)
    return old


def import_upload(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    filename: str,
    data: bytes,
) -> dict[str, Any]:
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    name = PurePath(filename or "design").name[:255] or "design"
    ext = PurePath(name).suffix.lower()
    if ext not in DESIGN_TYPES:
        raise field_error(
            "file", "Upload the design as a Word (.docx), PDF, HTML or text file."
        )
    if not data:
        raise field_error("file", "This file is empty.")
    if len(data) > MAX_DESIGN_BYTES:
        raise field_error(
            "file",
            f"This file is larger than {MAX_DESIGN_BYTES // (1024 * 1024)} MB.",
        )
    checksum = hashlib.sha256(data).hexdigest()
    current = _current_design(db, reservation.id)
    if current is not None and current.checksum == checksum:
        raise field_error("file", "This is the design already in use.")
    # Read before storing anything: a file the engine can't read changes nothing.
    parsed = _read(data, name, library_for(db, company_id))
    backend, key = store_bytes(
        data,
        subdir=f"facility/study-designs/{company_id}",
        filename=f"{uuid4()}{ext}",
        mime_type=DESIGN_TYPES[ext],
    )
    old = _supersede(db, reservation.id)
    design = FacilityStudyDesign(
        company_id=company_id,
        reservation_id=reservation.id,
        source_kind=DESIGN_SOURCE_FILE,
        filename=name,
        mime_type=DESIGN_TYPES[ext],
        file_backend=backend,
        file_key=key,
        file_size=len(data),
        checksum=checksum,
        imported_by_id=user_id,
    )
    db.add(design)
    safe_flush(db)
    a = _read_into_analysis(db, reservation, design, user_id, parsed)
    verb = "replaced" if old is not None else "uploaded"
    _note(
        db,
        reservation,
        user_id,
        f"**Study design {verb}:** {name}. Read into study model version "
        f"{a.version}: {_questions_line(a)}",
    )
    safe_commit(db)
    return get_plan(db, company_id=company_id, reservation_id=reservation.id)


# ── The study's sales order ─────────────────────────────────────────────────


def _study_sale_order(db: Session, reservation: FacilityReservation):
    """The confirmed sales order of the reservation's Study Radar study, or a
    409 saying why there is none."""
    from api.v1.sales.models import SaleOrder, SaleOrderState
    from api.v1.study_radar.models import Study

    if reservation.study_reference_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="Link this reservation to its study in Projects first.",
        )
    study = (
        db.query(Study)
        .filter(
            Study.id == reservation.study_reference_id,
            Study.company_id == reservation.company_id,
        )
        .first()
    )
    if study is None or study.sale_order_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="The reservation's study has no sales order in Projects.",
        )
    order = (
        db.query(SaleOrder)
        .filter(
            SaleOrder.id == study.sale_order_id,
            SaleOrder.company_id == reservation.company_id,
        )
        .first()
    )
    if order is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="The study's sales order no longer exists.",
        )
    if order.state != SaleOrderState.sale:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Sales order {order.name or ''} isn't confirmed yet; only a "
                "confirmed order's design can be used."
            ).replace("  ", " "),
        )
    return order


def _order_lines(db: Session, order_id: UUID):
    from api.v1.sales.models import SaleOrderLine

    return (
        db.query(SaleOrderLine)
        .filter(SaleOrderLine.order_id == order_id)
        .order_by(SaleOrderLine.sequence, SaleOrderLine.id)
        .all()
    )


def get_sale_order_source(
    db: Session, *, company_id: UUID, reservation_id: UUID
) -> dict[str, Any]:
    """The parts of the study's sales order that can be the design."""
    reservation = _reservation(db, reservation_id, company_id)
    order = _study_sale_order(db, reservation)
    return {
        "order_id": order.id,
        "order_name": order.name,
        "client_reference": order.client_reference,
        "additional_info": normalize_design_text(order.additional_info),
        "lines": [
            {
                "id": ln.id,
                "sequence": ln.sequence,
                "description": normalize_design_text(ln.description),
            }
            for ln in _order_lines(db, order.id)
            if normalize_design_text(ln.description)
        ],
    }


def import_sale_order(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    additional_info: bool,
    line_ids: list[UUID] | None,
) -> dict[str, Any]:
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    order = _study_sale_order(db, reservation)
    lines = _order_lines(db, order.id)
    if line_ids is None:
        picked = lines
    else:
        known = {ln.id for ln in lines}
        unknown = [str(x) for x in line_ids if x not in known]
        if unknown:
            raise field_error("line_ids", "Choose lines of this sales order only.")
        wanted = set(line_ids)
        picked = [ln for ln in lines if ln.id in wanted]
    parts = [normalize_design_text(order.additional_info)] if additional_info else []
    parts += [normalize_design_text(ln.description) for ln in picked]
    design_text = normalize_design_text("\n\n".join(p for p in parts if p))
    if not design_text:
        raise field_error(
            "line_ids",
            "The parts chosen have no text. Choose the parts that hold the design.",
        )
    checksum = hashlib.sha256(design_text.encode("utf-8")).hexdigest()
    current = _current_design(db, reservation.id)
    if current is not None and current.checksum == checksum:
        raise field_error("line_ids", "This is the design already in use.")
    parsed = _read(design_text, "design.html", library_for(db, company_id))
    old = _supersede(db, reservation.id)
    choice = None
    if not (additional_info and line_ids is None):
        choice = {
            "additional_info": additional_info,
            "line_ids": None if line_ids is None else [str(x) for x in line_ids],
        }
    design = FacilityStudyDesign(
        company_id=company_id,
        reservation_id=reservation.id,
        source_kind=DESIGN_SOURCE_SALE_ORDER,
        sale_order_id=order.id,
        source_choice=choice,
        design_text=design_text,
        checksum=checksum,
        title=None,
        imported_by_id=user_id,
    )
    db.add(design)
    safe_flush(db)
    a = _read_into_analysis(db, reservation, design, user_id, parsed)
    verb = "replaced" if old is not None else "taken"
    _note(
        db,
        reservation,
        user_id,
        f"**Study design {verb}** from sales order {order.name or ''}. Read into "
        f"study model version {a.version}: {_questions_line(a)}",
    )
    safe_commit(db)
    return get_plan(db, company_id=company_id, reservation_id=reservation.id)


def design_file(
    db: Session, *, company_id: UUID, reservation_id: UUID
) -> tuple[FacilityStudyDesign, bytes]:
    reservation = _reservation(db, reservation_id, company_id)
    design = _current_design(db, reservation.id)
    if design is None or design.source_kind != DESIGN_SOURCE_FILE:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="No design file is stored for this reservation.",
        )
    try:
        data, _ = _design_content(design)
    except FileNotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="The design file is missing from storage."
        ) from exc
    # A file design is always bytes; text designs are refused above.
    return design, data if isinstance(data, bytes) else data.encode("utf-8")


def reread(
    db: Session, *, company_id: UUID, user_id: UUID, reservation_id: UUID
) -> dict[str, Any]:
    """Read the current design again (after a library change, or a newer engine)."""
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    design = _current_design(db, reservation.id)
    if design is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Import the study design first."
        )
    a = _read_into_analysis(db, reservation, design, user_id)
    _note(
        db,
        reservation,
        user_id,
        f"**Study design read again** into study model version {a.version}: "
        f"{_questions_line(a)}",
    )
    safe_commit(db)
    return get_plan(db, company_id=company_id, reservation_id=reservation.id)


# ── The study model ─────────────────────────────────────────────────────────


def _open(a: FacilityDesignAnalysis) -> list[dict[str, Any]]:
    answers = a.answers or {}
    return [
        q
        for q in (a.model or {}).get("questions", [])
        if q["severity"] in OPEN_SEVERITIES and q["id"] not in answers
    ]


def _design_out(db: Session, design: FacilityStudyDesign) -> dict[str, Any]:
    order_name = None
    if design.sale_order_id is not None:
        from api.v1.sales.models import SaleOrder

        order = db.query(SaleOrder).filter(SaleOrder.id == design.sale_order_id).first()
        order_name = order.name if order else None
    return {
        "id": design.id,
        "source_kind": design.source_kind,
        "filename": design.filename,
        "file_size": design.file_size,
        "sale_order_id": design.sale_order_id,
        "sale_order_name": order_name,
        "source_choice": design.source_choice,
        "title": design.title,
        "imported_by": _user_name(db, design.imported_by_id),
        "imported_at": design.created_at,
    }


def get_plan(db: Session, *, company_id: UUID, reservation_id: UUID) -> dict[str, Any]:
    """The reservation's study plan: its design, study model and questions."""
    reservation = _reservation(db, reservation_id, company_id)
    design = _current_design(db, reservation.id)
    a = _analysis(db, reservation.id)
    out: dict[str, Any] = {
        "reservation_id": reservation.id,
        "reservation_no": reservation.reservation_no,
        "editable": reservation.state not in _STATE_LABELS,
        # Made by New Planning: dates, rooms and numbers are set when applied.
        "dates_from_plan": bool(reservation.dates_from_plan),
        "design": _design_out(db, design) if design else None,
        "analysis": None,
        "applied": None,
    }
    from .apply import latest_applied, plan_out  # apply imports this module

    applied = latest_applied(db, reservation.id)
    if applied is not None:
        out["applied"] = plan_out(db, applied)
    if a is None:
        return out
    m = serialize.model_from_dict(a.model)
    view = describe.model_json(m, [])
    answers = a.answers or {}
    view["questions"] = [
        {**q, "answer": answers.get(q["id"])} for q in view["questions"]
    ]
    open_q = _open(a)
    out["analysis"] = {
        "id": a.id,
        "status": a.status,
        "version": a.version,
        "engine_version": a.engine_version,
        "engine_current": a.engine_version == ENGINE_VERSION,
        "design_html": a.design_html,
        "model": a.model,
        "view": view,
        "open_errors": sum(1 for q in open_q if q["severity"] == "error"),
        "open_decisions": sum(1 for q in open_q if q["severity"] == "decision"),
        "can_approve": not open_q and a.status != ANALYSIS_APPROVED,
        "approved_by": _user_name(db, a.approved_by_id) if a.approved_by_id else None,
        "approved_at": a.approved_at,
    }
    if out["applied"] is not None:
        # The model changed since the plan was applied: apply it again.
        out["applied"]["outdated"] = out["applied"]["analysis_version"] != a.version
    return out


def _analysis_or_404(
    db: Session, reservation: FacilityReservation
) -> FacilityDesignAnalysis:
    a = _analysis(db, reservation.id)
    if a is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="This reservation's study design hasn't been read yet.",
        )
    return a


def _expect(a: FacilityDesignAnalysis, version: int | None) -> None:
    if version is not None and version != a.version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Someone saved this study model meanwhile (now version {a.version}). "
                "Reload it."
            ),
        )


def _back_to_review(a: FacilityDesignAnalysis) -> bool:
    was_approved = a.status == ANALYSIS_APPROVED
    a.status, a.approved_by_id, a.approved_at = ANALYSIS_REVIEW, None, None
    return was_approved


def save_model(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    model: dict[str, Any],
    version: int | None,
    note: str | None,
) -> dict[str, Any]:
    """Save an edited model: validated, count checks recalculated, back to review."""
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    a = _analysis_or_404(db, reservation)
    _expect(a, version)
    try:
        m = serialize.model_from_dict(model)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"The study model can't be read: {exc}",
        ) from exc
    m.questions = [q for q in m.questions if not q.id.startswith("check_")]
    engine_checks.run_checks(m, library_for(db, company_id))
    a.model = serialize.model_to_dict(m)
    a.version += 1
    was_approved = _back_to_review(a)
    note = (note or "").strip()[:NOTE_MAX] or None
    _snapshot(db, a, user_id, "edit", note)
    _note(
        db,
        reservation,
        user_id,
        f"**Study model edited** (version {a.version})"
        + (f": {note}" if note else ".")
        + (" Approval withdrawn; it needs approving again." if was_approved else ""),
    )
    safe_commit(db)
    return get_plan(db, company_id=company_id, reservation_id=reservation.id)


def _apply_fixes(
    db: Session,
    company_id: UUID,
    a: FacilityDesignAnalysis,
    chosen: list[tuple[dict[str, Any], str]],
) -> list[dict[str, Any]]:
    """Answers that change the model (a reading chosen for a count check):
    change it and recalculate the checks so the count then matches."""
    fixes = [(q, opt, (q.get("fixes") or {}).get(opt)) for q, opt in chosen]
    fixes = [(q, opt, fx) for q, opt, fx in fixes if fx]
    if not fixes:
        return []
    m = serialize.model_from_dict(a.model)
    applied = [
        {"question": q["id"], "answer": opt}
        for q, opt, fx in fixes
        if engine_checks.apply_fix(m, fx)
    ]
    if applied:
        m.questions = [x for x in m.questions if not x.id.startswith("check_")]
        engine_checks.run_checks(m, library_for(db, company_id))
        a.model = serialize.model_to_dict(m)
    return applied


def answer(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    question_id: str,
    text_: str,
    version: int | None,
) -> dict[str, Any]:
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    a = _analysis_or_404(db, reservation)
    _expect(a, version)
    q = next((x for x in a.model.get("questions", []) if x["id"] == question_id), None)
    if q is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="This question isn't on the study model."
        )
    text_ = (text_ or "").strip()
    if not text_:
        raise field_error("answer", "Answer is required.")
    if len(text_) > ANSWER_MAX:
        raise field_error("answer", f"Answer must be {ANSWER_MAX} characters or fewer.")
    previous = (a.answers or {}).get(question_id, {}).get("answer")
    answers = dict(a.answers or {})
    answers[question_id] = {
        "answer": text_,
        "by": _user_name(db, user_id),
        "at": datetime.now(UTC).isoformat(),
    }
    a.answers = answers
    applied = _apply_fixes(db, company_id, a, [(q, text_)])
    a.version += 1
    was_approved = _back_to_review(a)
    _snapshot(db, a, user_id, "answer")
    change = f"{previous} → {text_}" if previous else text_
    _note(
        db,
        reservation,
        user_id,
        f"**Question answered** (study model version {a.version}): {q['text']} "
        f"Answer: {change}."
        + (" The study model was changed to match." if applied else "")
        + (" Approval withdrawn; it needs approving again." if was_approved else ""),
    )
    safe_commit(db)
    return get_plan(db, company_id=company_id, reservation_id=reservation.id)


def accept_defaults(
    db: Session, *, company_id: UUID, user_id: UUID, reservation_id: UUID
) -> dict[str, Any]:
    """Accept the reader's default for every open decision that has one
    (problems still need an answer)."""
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    a = _analysis_or_404(db, reservation)
    answers = dict(a.answers or {})
    who, now = _user_name(db, user_id), datetime.now(UTC).isoformat()
    chosen = []
    for q in _open(a):
        if q["severity"] == "decision" and q.get("default"):
            answers[q["id"]] = {
                "answer": q["default"],
                "by": who,
                "at": now,
                "default": True,
            }
            chosen.append((q, q["default"]))
    if not chosen:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="No open decision has a default to accept.",
        )
    a.answers = answers
    _apply_fixes(db, company_id, a, chosen)
    a.version += 1
    _snapshot(db, a, user_id, "answer", f"Accepted {len(chosen)} default(s)")
    listed = "; ".join(f"{q['text']} → {opt}" for q, opt in chosen[:20])
    more = f" …and {len(chosen) - 20} more." if len(chosen) > 20 else ""
    _note(
        db,
        reservation,
        user_id,
        f"**Defaults accepted** for {len(chosen)} question(s) (study model version "
        f"{a.version}): {listed}{more}",
    )
    safe_commit(db)
    return get_plan(db, company_id=company_id, reservation_id=reservation.id)


def approve(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID,
    reservation_id: UUID,
    version: int | None,
) -> dict[str, Any]:
    reservation = _reservation(db, reservation_id, company_id)
    _assert_plannable(reservation)
    a = _analysis_or_404(db, reservation)
    _expect(a, version)
    if a.status == ANALYSIS_APPROVED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="This study model is already approved."
        )
    open_q = _open(a)
    if open_q:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"{len(open_q)} question(s) still need an answer before approval.",
        )
    a.status, a.approved_by_id, a.approved_at = (
        ANALYSIS_APPROVED,
        user_id,
        datetime.now(UTC),
    )
    a.version += 1  # every history row has its own version number
    _snapshot(db, a, user_id, "approve")
    _note(
        db,
        reservation,
        user_id,
        f"**Study model approved** (version {a.version}).",
    )
    safe_commit(db)
    return get_plan(db, company_id=company_id, reservation_id=reservation.id)


def history(
    db: Session, *, company_id: UUID, reservation_id: UUID
) -> list[dict[str, Any]]:
    """Every version of the study model, newest first."""
    reservation = _reservation(db, reservation_id, company_id)
    a = _analysis(db, reservation.id)
    if a is None:
        return []
    rows = (
        db.query(FacilityDesignAnalysisVersion)
        .filter(FacilityDesignAnalysisVersion.analysis_id == a.id)
        .order_by(FacilityDesignAnalysisVersion.version.desc())
        .all()
    )
    names: dict[UUID | None, str] = {}
    out = []
    for r in rows:
        if r.changed_by_id not in names:
            names[r.changed_by_id] = _user_name(db, r.changed_by_id)
        out.append(
            {
                "version": r.version,
                "reason": r.reason,
                "reason_label": REASON_LABELS.get(r.reason, r.reason),
                "note": r.note,
                "changed_by": names[r.changed_by_id],
                "changed_at": r.created_at,
                "questions": len((r.model or {}).get("questions", [])),
                "answers": len(r.answers or {}),
            }
        )
    return out
