"""QADM records in the Document Library (design §8).

Every audit, finding, CAPA, deviation and report production can hold
documents. This file tells the library, for each record type:

* who may change its documents — the QADM verbs that already let a user work
  the record;
* which study it belongs to — a document linked to a study record is kept
  until the study is released (retention);
* when it is closed — a record in a terminal state keeps its links as they
  are;
* where an upload from its panel is filed — grouped by study number, with a
  finding's files inside its audit's folder (team decision 2026-11-16):

      Quality Assurance/Studies/<study number>/Audits/AUD-2026-0001/Findings/
      Quality Assurance/Non-Study/Deviations/QDEV-2026-0003/

It also seeds the "Quality Assurance" root with its access, pins a record's
documents when it is signed (``on_signed``) and moves its folder when its
study changes (``on_study_changed``).

The dependency runs one way: QADM imports ``document_library``; the library
never imports QADM.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.attachments.registry import register_moved
from api.v1.document_library.registry import FolderSegment, register_link_target
from api.v1.study_radar.models import Study

from .domain.labels import label
from .domain.state_machine import (
    AUDIT_TERMINAL_STATES,
    CAPA_TERMINAL_STATES,
    DEVIATION_TERMINAL_STATES,
    DOCUMENT_FORMAT_TERMINAL_STATES,
    FINDING_TERMINAL_STATES,
    CapaSourceType,
)
from .models import Audit, Capa, Deviation, DocumentFormat, Finding

ROOT = "Quality Assurance"

#: The root's access when it is first created (design §6, decided
#: 2026-11-16): QA Lead and Quality Admin manage the tree, QA Auditors
#: upload into it, and the narrow add-on roles read it. Seeded once; after
#: that the folder's managers own it.
ROOT_ACCESS: list[tuple[str, str, str]] = [
    ("QA Lead", "qadm", "manage"),
    ("Quality Admin", "qadm", "manage"),
    ("QA Auditor", "qadm", "write"),
    ("Report Production DM", "qadm", "read"),
    ("Report Production QA", "qadm", "read"),
    ("Report Production SD", "qadm", "read"),
    ("CAPA Action Owner", "qadm", "read"),
    ("Deviation Reporter", "qadm", "read"),
]

AUDIT = "qadm_audit"
FINDING = "qadm_finding"
CAPA = "qadm_capa"
DEVIATION = "qadm_deviation"
REPORT = "qadm_report_production"


# ── Study ────────────────────────────────────────────────────────────────────


def _audit_study(db: Session, audit_id: UUID | None) -> UUID | None:
    if audit_id is None:
        return None
    return db.query(Audit.study_id).filter(Audit.id == audit_id).scalar()


def _finding_study(db: Session, finding_id: UUID) -> UUID | None:
    audit_id = db.query(Finding.audit_id).filter(Finding.id == finding_id).scalar()
    return _audit_study(db, audit_id)


def _capa_study(db: Session, capa_id: UUID) -> UUID | None:
    """A CAPA has no study of its own: it follows what raised it."""
    row = db.query(Capa.source_type, Capa.source_id).filter(Capa.id == capa_id).first()
    if row is None or row.source_id is None:
        return None
    if row.source_type == CapaSourceType.audit_finding:
        return _finding_study(db, row.source_id)
    if row.source_type in (CapaSourceType.deviation, CapaSourceType.ncr):
        return (
            db.query(Deviation.study_id).filter(Deviation.id == row.source_id).scalar()
        )
    return None


def _own_study(model):
    def study_of(db: Session, res_id: UUID) -> UUID | None:
        return db.query(model.study_id).filter(model.id == res_id).scalar()

    return study_of


def _study_label(db: Session, study_id: UUID) -> str:
    row = db.query(Study.study_number, Study.title).filter(Study.id == study_id).first()
    if row is None:
        return str(study_id)
    return (row.study_number or row.title or str(study_id))[:255]


# ── Closed ───────────────────────────────────────────────────────────────────


def _locked(model, terminal):
    def locked_reason(db: Session, res_id: UUID) -> str | None:
        state = db.query(model.state).filter(model.id == res_id).scalar()
        return label(state).lower() if state in terminal else None

    return locked_reason


# ── Where uploads are filed ──────────────────────────────────────────────────


def _under_study(db: Session, study_id: UUID | None) -> list[FolderSegment]:
    if study_id is None:
        return [FolderSegment("name", "Non-Study")]
    return [
        FolderSegment("name", "Studies"),
        FolderSegment("study", _study_label(db, study_id), study_id=study_id),
    ]


def _record_path(
    db: Session,
    *,
    study_id: UUID | None,
    category: str,
    res_model: str,
    res_id: UUID,
    number: str,
) -> list[FolderSegment]:
    return [
        FolderSegment("name", ROOT),
        *_under_study(db, study_id),
        FolderSegment("name", category),
        FolderSegment("record", number, res_model=res_model, res_id=res_id),
    ]


def _audit_path(db: Session, audit_id: UUID) -> list[FolderSegment]:
    audit = db.get(Audit, audit_id)
    if audit is None:
        raise ValueError("audit not found")
    return _record_path(
        db,
        study_id=audit.study_id,
        category="Audits",
        res_model=AUDIT,
        res_id=audit.id,
        number=audit.audit_number,
    )


def _finding_path(db: Session, finding_id: UUID) -> list[FolderSegment]:
    """A finding has no folder of its own: its files live with its audit's."""
    audit_id = db.query(Finding.audit_id).filter(Finding.id == finding_id).scalar()
    if audit_id is None:
        raise ValueError("finding not found")
    return [*_audit_path(db, audit_id), FolderSegment("name", "Findings")]


def _capa_path(db: Session, capa_id: UUID) -> list[FolderSegment]:
    capa = db.get(Capa, capa_id)
    if capa is None:
        raise ValueError("CAPA not found")
    return _record_path(
        db,
        study_id=_capa_study(db, capa.id),
        category="CAPA",
        res_model=CAPA,
        res_id=capa.id,
        number=capa.capa_number,
    )


def _deviation_path(db: Session, deviation_id: UUID) -> list[FolderSegment]:
    deviation = db.get(Deviation, deviation_id)
    if deviation is None:
        raise ValueError("deviation not found")
    return _record_path(
        db,
        study_id=deviation.study_id,
        category="Deviations",
        res_model=DEVIATION,
        res_id=deviation.id,
        number=deviation.deviation_number,
    )


def _report_path(db: Session, production_id: UUID) -> list[FolderSegment]:
    production = db.get(DocumentFormat, production_id)
    if production is None:
        raise ValueError("report production not found")
    return _record_path(
        db,
        study_id=production.study_id,
        category="Report Production",
        res_model=REPORT,
        res_id=production.id,
        number=production.production_number,
    )


# ── Registration ─────────────────────────────────────────────────────────────

register_link_target(
    AUDIT,
    edit_actions=("create_audit", "update_audit", "qa_review", "sd_review"),
    study_of=_own_study(Audit),
    locked_reason=_locked(Audit, AUDIT_TERMINAL_STATES),
    folder_path=_audit_path,
)
register_link_target(
    FINDING,
    edit_actions=("manage_findings", "dispose_finding"),
    study_of=_finding_study,
    locked_reason=_locked(Finding, FINDING_TERMINAL_STATES),
    folder_path=_finding_path,
)
register_link_target(
    CAPA,
    edit_actions=("capa_manage", "capa_close", "capa_action_update"),
    study_of=_capa_study,
    locked_reason=_locked(Capa, CAPA_TERMINAL_STATES),
    folder_path=_capa_path,
)
register_link_target(
    DEVIATION,
    edit_actions=("deviation_report", "deviation_investigate", "deviation_disposition"),
    study_of=_own_study(Deviation),
    locked_reason=_locked(Deviation, DEVIATION_TERMINAL_STATES),
    folder_path=_deviation_path,
)
register_link_target(
    REPORT,
    edit_actions=("report_dm_action", "report_qa_action", "report_sd_action"),
    study_of=_own_study(DocumentFormat),
    locked_reason=_locked(DocumentFormat, DOCUMENT_FORMAT_TERMINAL_STATES),
    folder_path=_report_path,
)


# QADM files now live in the Document Library (team decision 2026-11-16:
# migrate, then hide Attachments). The Attachments API keeps the old rows
# read-only and takes no new ones for these records.
QADM_RECORD_MODELS = (AUDIT, FINDING, CAPA, DEVIATION, REPORT)
for _res_model in QADM_RECORD_MODELS:
    register_moved(
        _res_model,
        "QADM files are kept in the Document Library now — add them under "
        "Linked documents on the record.",
    )


# ── Hooks QADM calls ─────────────────────────────────────────────────────────


def seed_quality_assurance_folder(db: Session, company_id: UUID) -> None:
    from api.v1.document_library.services.integration import seed_root_folder

    seed_root_folder(
        db,
        company_id=company_id,
        name=ROOT,
        access=ROOT_ACCESS,
        description="QA audits, findings, CAPA, deviations and report production.",
    )


def seed_quality_assurance_folders(db: Session) -> None:
    """Every company's root, at startup. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_quality_assurance_folder(db, company.id)
    db.commit()


def migrate_qadm_attachments(db: Session):
    """Move every QADM record's attachments into its folder in the library.
    Safe on every start: what is already moved is skipped."""
    from api.v1.document_library.services.attachment_migration import (
        migrate_attachments,
    )

    return migrate_attachments(db, res_models=QADM_RECORD_MODELS)


def on_signed(
    db: Session,
    *,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    actor_id: UUID | None,
) -> None:
    """A record was signed: fix its documents at the versions it was signed with."""
    from api.v1.document_library.services.integration import pin_links_for_record

    pin_links_for_record(
        db, company_id=company_id, res_model=res_model, res_id=res_id, actor_id=actor_id
    )


def on_study_changed(
    db: Session, *, company_id: UUID, res_model: str, res_id: UUID
) -> None:
    """A record's study changed while it is open: its folder follows. CAPAs
    raised from it keep their own folder (their study comes from the source
    and is read again on their next upload)."""
    from api.v1.document_library.services.integration import refile_record_folder
    from core.context import current_actor_id

    refile_record_folder(
        db,
        company_id=company_id,
        res_model=res_model,
        res_id=res_id,
        actor_id=current_actor_id.get(),
    )


def signed_documents(db: Session, res_model: str, res_id: UUID) -> dict:
    """What a signature fixes about the record's documents: the ones pinned
    to it (``on_signed`` pins every link just before the content is taken).
    Empty when there are none, so a signature made before documents could be
    linked — or a record that gained a link after signing — keeps exactly
    the content it was signed with."""
    from api.v1.document_library.services.integration import linked_documents_snapshot

    docs = linked_documents_snapshot(
        db, res_model=res_model, res_id=res_id, pinned_only=True
    )
    return {"linked_documents": docs} if docs else {}
