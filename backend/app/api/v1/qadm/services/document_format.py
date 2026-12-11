"""Document Format: config catalog, CRUD, checklist, and lifecycle (Phase 3).

Fixes the legacy's known weak point — ``study.document.format``'s DM/QA/SD
transition guards were commented out over time until the workflow was
effectively wide open. Every transition here is enforced from day one; see
``tests/api/v1/qadm/test_document_format.py`` for the regression test
proving ``qa_action -> sd_action`` 403s without ``report_qa_action``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.sequences import services as sequence_services
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_today, field_error, name_taken

from .. import document_links
from ..domain.errors import DomainError
from ..domain.labels import label
from ..domain.state_machine import (
    DOCUMENT_FORMAT_TERMINAL_STATES,
    DocumentFormatActionState,
    DocumentFormatState,
    DocumentFormatTransitionContext,
    FormatTaskState,
    validate_document_format_transition,
    validate_format_task_transition,
)
from ..models import (
    DocumentFormat,
    DocumentFormatAction,
    DocumentFormatTask,
    DocumentFormatTaskTemplate,
    DocumentFormatType,
    LifecycleAction,
)
from . import chatter_log, esignature, lifecycle_history
from .rules import read_only
from .tenant_refs import require_study_in_company, require_user_in_company

ENTITY_TYPE = "qadm_report_production"
SEQUENCE_CODE = "qadm_report_production"


def _signed_document_format_content(db: Session, production_id: UUID) -> dict:
    production = (
        db.query(DocumentFormat).filter(DocumentFormat.id == production_id).one()
    )
    tasks = (
        db.query(DocumentFormatTask)
        .filter(DocumentFormatTask.production_id == production_id)
        .order_by(DocumentFormatTask.sequence.asc())
        .all()
    )
    return {
        "production_number": production.production_number,
        "format_type_id": str(production.format_type_id),
        "study_id": str(production.study_id) if production.study_id else None,
        "tasks": [
            {"id": str(t.id), "name": t.name, "state": t.state.value} for t in tasks
        ],
    }


esignature.register_content_builder(ENTITY_TYPE, _signed_document_format_content)


# ── Config: Document Format Types + Task Templates ───────────────────────────


def list_format_types(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
):
    query = db.query(DocumentFormatType).filter(
        DocumentFormatType.company_id == company_id
    )
    if not include_inactive:
        query = query.filter(DocumentFormatType.is_active.is_(True))
    cond = ilike_any(q, DocumentFormatType.name)
    if cond is not None:
        query = query.filter(cond)
    return query.order_by(
        func.lower(DocumentFormatType.name).asc(), DocumentFormatType.id
    ).all()


def _check_format_type_name(
    db: Session, name: str, *, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    """Names differing only by case or spacing are the same name (CB-13,
    QADM-BUG-15)."""
    if name_taken(
        db,
        DocumentFormatType.name,
        name,
        scope=(DocumentFormatType.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=DocumentFormatType.id,
    ):
        raise field_error(
            "name", f"A document format type named '{name}' already exists.", 409
        )


def _check_task_template_name(
    db: Session,
    name: str,
    *,
    format_type_id: UUID,
    exclude_id: UUID | None = None,
) -> None:
    if name_taken(
        db,
        DocumentFormatTaskTemplate.name,
        name,
        scope=(DocumentFormatTaskTemplate.format_type_id == format_type_id,),
        exclude_id=exclude_id,
        id_column=DocumentFormatTaskTemplate.id,
    ):
        raise field_error(
            "name", f"This format type already has a task named '{name}'.", 409
        )


def get_format_type(
    db: Session, format_type_id: UUID, *, company_id: UUID
) -> DocumentFormatType:
    row = (
        db.query(DocumentFormatType)
        .filter(
            DocumentFormatType.id == format_type_id,
            DocumentFormatType.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Document format type not found")
    return row


def create_format_type(
    db: Session, *, company_id: UUID, name: str, standard_time_frame_days: int
) -> DocumentFormatType:
    _check_format_type_name(db, name, company_id=company_id)
    row = DocumentFormatType(
        company_id=company_id,
        name=name,
        standard_time_frame_days=standard_time_frame_days,
    )
    db.add(row)
    safe_commit(db)
    return row


def update_format_type(
    db: Session,
    format_type_id: UUID,
    *,
    company_id: UUID,
    name: str | None = None,
    standard_time_frame_days: int | None = None,
    is_active: bool | None = None,
) -> DocumentFormatType:
    row = get_format_type(db, format_type_id, company_id=company_id)
    if name is not None:
        _check_format_type_name(db, name, company_id=company_id, exclude_id=row.id)
        row.name = name
    if standard_time_frame_days is not None:
        row.standard_time_frame_days = standard_time_frame_days
    if is_active is not None:
        row.is_active = is_active
    safe_commit(db)
    return row


def create_task_template(
    db: Session,
    format_type_id: UUID,
    *,
    company_id: UUID,
    name: str,
    sequence: int,
    is_required: bool,
    actor_id: UUID | None = None,
) -> DocumentFormatTaskTemplate:
    get_format_type(db, format_type_id, company_id=company_id)
    _check_task_template_name(db, name, format_type_id=format_type_id)
    row = DocumentFormatTaskTemplate(
        company_id=company_id,
        format_type_id=format_type_id,
        name=name,
        sequence=sequence,
        is_required=is_required,
    )
    db.add(row)
    db.flush()
    sync_open_documents(db, format_type_id, company_id=company_id, actor_id=actor_id)
    safe_commit(db)
    return row


def update_task_template(
    db: Session,
    template_id: UUID,
    *,
    company_id: UUID,
    name: str | None = None,
    sequence: int | None = None,
    is_required: bool | None = None,
    is_active: bool | None = None,
    actor_id: UUID | None = None,
) -> DocumentFormatTaskTemplate:
    row = (
        db.query(DocumentFormatTaskTemplate)
        .filter(
            DocumentFormatTaskTemplate.id == template_id,
            DocumentFormatTaskTemplate.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Task template not found")
    if name is not None:
        _check_task_template_name(
            db, name, format_type_id=row.format_type_id, exclude_id=row.id
        )
        row.name = name
    if sequence is not None:
        row.sequence = sequence
    if is_required is not None:
        row.is_required = is_required
    if is_active is not None:
        row.is_active = is_active
    db.flush()
    sync_open_documents(
        db, row.format_type_id, company_id=company_id, actor_id=actor_id
    )
    safe_commit(db)
    return row


# ── Checklist sync: format type → open documents ─────────────────────────
#
# A document's checklist is copied from its format type's templates when the
# document is created. Without this, a template later deactivated or made
# optional stayed on — and stayed *required* on — every open document, and a
# task added to the format type never reached them. The rule (agreed
# 2026-10-19):
#
# - Open documents (anything not Completed/Cancelled) follow the format type.
# - A task not yet started (Pending) follows its template: removed when the
#   template is deactivated, its Required flag / name / order kept in step.
# - A task already worked (In Progress, Completed, Waived) is never removed —
#   it is the record of work done. If its template is deactivated it stays,
#   no longer required, and the API marks it ``on_format_type = False``.
# - An active template missing from an open document is added as Pending.
# - Completed/Cancelled documents are never touched.
#
# Every change is noted in the document's history, one note per document.

_UNSTARTED = FormatTaskState.pending


def sync_document_checklist(
    db: Session,
    production: DocumentFormat,
    *,
    templates: list[DocumentFormatTaskTemplate] | None = None,
    actor_id: UUID | None = None,
) -> bool:
    """Bring one open document's checklist in line with its format type.

    Flushes, never commits. Returns True when anything changed. ``templates``
    = every template of the format type (active and inactive) when the caller
    already has them.
    """
    if production.state in DOCUMENT_FORMAT_TERMINAL_STATES:
        return False
    if templates is None:
        templates = (
            db.query(DocumentFormatTaskTemplate)
            .filter(
                DocumentFormatTaskTemplate.format_type_id == production.format_type_id
            )
            .all()
        )
    by_id = {t.id: t for t in templates}
    tasks = (
        db.query(DocumentFormatTask)
        .filter(DocumentFormatTask.production_id == production.id)
        .all()
    )
    on_document = {t.template_task_id for t in tasks if t.template_task_id}

    added: list[str] = []
    removed: list[str] = []
    now_required: list[str] = []
    now_optional: list[str] = []

    for task in tasks:
        template = by_id.get(task.template_task_id) if task.template_task_id else None
        if template is None:
            continue  # ad-hoc row or template gone: nothing to follow
        if not template.is_active:
            if task.state == _UNSTARTED:
                removed.append(task.name)
                db.delete(task)
            elif task.is_required:
                task.is_required = False
                now_optional.append(task.name)
            continue
        if task.is_required != template.is_required:
            task.is_required = template.is_required
            (now_required if template.is_required else now_optional).append(task.name)
        task.sequence = template.sequence
        if task.state == _UNSTARTED and task.name != template.name:
            task.name = template.name

    for template in sorted(templates, key=lambda t: (t.sequence, str(t.id))):
        if template.is_active and template.id not in on_document:
            db.add(
                DocumentFormatTask(
                    company_id=production.company_id,
                    production_id=production.id,
                    template_task_id=template.id,
                    name=template.name,
                    sequence=template.sequence,
                    is_required=template.is_required,
                    state=FormatTaskState.pending,
                )
            )
            added.append(template.name)

    if not (added or removed or now_required or now_optional):
        return False
    db.flush()
    parts = []
    if added:
        parts.append("added " + ", ".join(f"'{n}'" for n in added))
    if removed:
        parts.append("removed " + ", ".join(f"'{n}'" for n in removed))
    if now_required:
        parts.append("now required: " + ", ".join(f"'{n}'" for n in now_required))
    if now_optional:
        parts.append("now optional: " + ", ".join(f"'{n}'" for n in now_optional))
    chatter_log.log(
        db,
        company_id=production.company_id,
        res_model=ENTITY_TYPE,
        res_id=production.id,
        actor_id=actor_id,
        body="Checklist updated to match the format type — " + "; ".join(parts) + ".",
    )
    return True


def sync_open_documents(
    db: Session, format_type_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> int:
    """Apply ``sync_document_checklist`` to every open document of a format
    type. Flushes, never commits. Returns how many documents changed."""
    templates = (
        db.query(DocumentFormatTaskTemplate)
        .filter(DocumentFormatTaskTemplate.format_type_id == format_type_id)
        .all()
    )
    open_documents = (
        db.query(DocumentFormat)
        .filter(
            DocumentFormat.company_id == company_id,
            DocumentFormat.format_type_id == format_type_id,
            ~DocumentFormat.state.in_(DOCUMENT_FORMAT_TERMINAL_STATES),
        )
        .all()
    )
    return sum(
        sync_document_checklist(db, doc, templates=templates, actor_id=actor_id)
        for doc in open_documents
    )


def inactive_template_ids(db: Session, tasks: list[DocumentFormatTask]) -> set[UUID]:
    """Which of these tasks' templates are deactivated — drives the API's
    ``on_format_type`` flag on a kept, already-worked task."""
    ids = {t.template_task_id for t in tasks if t.template_task_id}
    if not ids:
        return set()
    rows = (
        db.query(DocumentFormatTaskTemplate.id)
        .filter(
            DocumentFormatTaskTemplate.id.in_(ids),
            DocumentFormatTaskTemplate.is_active.is_(False),
        )
        .all()
    )
    return {r[0] for r in rows}


# ── Document Format ──────────────────────────────────────────────────────


DOCUMENT_FORMAT_SORT_COLUMNS = {
    "production_number": DocumentFormat.production_number,
    "format_type": func.lower(DocumentFormatType.name),
    "state": DocumentFormat.state,
    "due_date": DocumentFormat.due_date,
    "created_at": DocumentFormat.created_at,
}


def list_document_formats_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: DocumentFormatState | None = None,
    sort: str | None = None,
):
    from api.v1.study_radar.models import Study

    query = (
        db.query(DocumentFormat)
        .outerjoin(
            DocumentFormatType, DocumentFormatType.id == DocumentFormat.format_type_id
        )
        .outerjoin(Study, Study.id == DocumentFormat.study_id)
        .filter(DocumentFormat.company_id == company_id)
    )
    cond = ilike_any(
        q,
        DocumentFormat.production_number,
        DocumentFormatType.name,
        Study.study_number,
        Study.title,
    )
    if cond is not None:
        query = query.filter(cond)
    if state is not None:
        query = query.filter(DocumentFormat.state == state)
    return apply_sort(
        query,
        sort,
        DOCUMENT_FORMAT_SORT_COLUMNS,
        default=DocumentFormat.created_at.desc(),
        tiebreak=DocumentFormat.id.desc(),
    )


def _checklist_templates(
    db: Session,
    format_type: DocumentFormatType,
    task_template_ids: list[UUID] | None,
) -> list[DocumentFormatTaskTemplate]:
    """The templates a new (or re-typed) record's checklist is built from.

    A caller may drop *optional* templates, never required ones — a record
    created without its required tasks then passed review with nothing to
    check (QADM-BUG-01). A format type with no active tasks at all can't
    produce a record: there would be no checklist to review against."""
    templates = (
        db.query(DocumentFormatTaskTemplate)
        .filter(
            DocumentFormatTaskTemplate.format_type_id == format_type.id,
            DocumentFormatTaskTemplate.is_active.is_(True),
        )
        .order_by(
            DocumentFormatTaskTemplate.sequence.asc(), DocumentFormatTaskTemplate.id
        )
        .all()
    )
    if task_template_ids is not None:
        wanted = set(task_template_ids)
        templates = [t for t in templates if t.is_required or t.id in wanted]
    if not templates:
        raise field_error(
            "format_type_id",
            f"'{format_type.name}' has no checklist tasks. Add tasks to this "
            "format type before creating a record with it.",
        )
    return templates


def get_document_format(
    db: Session, production_id: UUID, *, company_id: UUID
) -> DocumentFormat:
    row = (
        db.query(DocumentFormat)
        .filter(
            DocumentFormat.id == production_id,
            DocumentFormat.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Document format not found")
    return row


#: Study/Format Type/Owners define what the production *is*, not how its
#: review is going — unlike ``file_location``, changing any of them needs a
#: review verb, and only while still in Draft. Format Type specifically
#: drives ``due_date`` and the checklist template set, and a checklist task
#: can only ever be worked once the production leaves Draft for DM review
#: (see ``transition_format_task``) — so "still Draft" also guarantees every
#: checklist row on this production is still untouched ``pending``, which is
#: what makes wiping and regenerating it safe below.
_SCOPE_FIELDS = frozenset(
    {"study_id", "format_type_id", "dm_owner_id", "qa_owner_id", "sd_owner_id"}
)


def update_document_format(
    db: Session,
    production_id: UUID,
    *,
    company_id: UUID,
    held_permissions: frozenset[str],
    **fields,
) -> DocumentFormat:
    """``fields`` is expected to already be
    ``DocumentFormatUpdate.model_dump(exclude_unset=True)`` from the
    controller. ``state`` only ever moves through ``/transition``."""
    production = get_document_format(db, production_id, company_id=company_id)
    if production.state in DOCUMENT_FORMAT_TERMINAL_STATES:
        raise read_only("document format", label(production.state).lower())
    if "format_type_id" in fields and fields["format_type_id"] is None:
        fields.pop("format_type_id")

    if _SCOPE_FIELDS & fields.keys():
        if not (held_permissions & _PRODUCTION_ACTION_VERBS):
            raise HTTPException(
                status_code=403,
                detail="You do not hold a document format review permission.",
            )
        if production.state != DocumentFormatState.draft:
            raise HTTPException(
                status_code=409,
                detail="Study, Format Type, and Owners can only be changed while "
                "the production is in Draft.",
            )

    new_format_type_id = fields.get("format_type_id")
    format_type_changed = (
        new_format_type_id is not None
        and new_format_type_id != production.format_type_id
    )

    if "study_id" in fields:
        require_study_in_company(db, fields["study_id"], company_id=company_id)
    if "dm_owner_id" in fields:
        require_user_in_company(db, fields["dm_owner_id"], company_id=company_id)
    if "qa_owner_id" in fields:
        require_user_in_company(db, fields["qa_owner_id"], company_id=company_id)
    if "sd_owner_id" in fields:
        require_user_in_company(db, fields["sd_owner_id"], company_id=company_id)

    templates: list[DocumentFormatTaskTemplate] = []
    format_type = None
    if format_type_changed:
        format_type = get_format_type(db, new_format_type_id, company_id=company_id)
        templates = _checklist_templates(db, format_type, None)

    before = chatter_log.snapshot(production, DocumentFormat.TRACKED_FIELDS)
    old_study_id = production.study_id
    for key, value in fields.items():
        setattr(production, key, value)

    if format_type is not None:
        production.due_date = company_today(db, company_id) + timedelta(
            days=format_type.standard_time_frame_days
        )

        db.query(DocumentFormatTask).filter(
            DocumentFormatTask.production_id == production.id
        ).delete()
        for template in templates:
            db.add(
                DocumentFormatTask(
                    company_id=company_id,
                    production_id=production.id,
                    template_task_id=template.id,
                    name=template.name,
                    sequence=template.sequence,
                    is_required=template.is_required,
                    state=FormatTaskState.pending,
                )
            )
    db.flush()
    if production.study_id != old_study_id:
        document_links.on_study_changed(
            db, company_id=company_id, res_model=ENTITY_TYPE, res_id=production.id
        )
    chatter_log.record_changes(
        db,
        obj=production,
        before=before,
        fields=DocumentFormat.TRACKED_FIELDS,
        res_model=ENTITY_TYPE,
        company_id=company_id,
    )
    safe_commit(db)
    return production


def list_format_tasks(
    db: Session, production_id: UUID, *, company_id: UUID
) -> list[DocumentFormatTask]:
    return (
        db.query(DocumentFormatTask)
        .filter(
            DocumentFormatTask.production_id == production_id,
            DocumentFormatTask.company_id == company_id,
        )
        .order_by(DocumentFormatTask.sequence.asc())
        .all()
    )


def checklist_for_display(
    db: Session, production_id: UUID, *, company_id: UUID
) -> list[DocumentFormatTask]:
    """The checklist the document page shows.

    Brings an open document in line with its format type first, so a
    document created before a template change (or before the sync existed)
    corrects itself the next time it is opened — logged as a system note.
    Each task carries ``on_format_type``: False for a kept, already-worked
    task whose template has since been deactivated.
    """
    production = get_document_format(db, production_id, company_id=company_id)
    if sync_document_checklist(db, production):
        safe_commit(db)
    tasks = list_format_tasks(db, production_id, company_id=company_id)
    retired = inactive_template_ids(db, tasks)
    for task in tasks:
        task.on_format_type = task.template_task_id not in retired  # type: ignore[attr-defined]
    return tasks


def create_document_format(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    study_id: UUID | None,
    format_type_id: UUID,
    dm_owner_id: UUID | None,
    qa_owner_id: UUID | None,
    sd_owner_id: UUID | None,
    task_template_ids: list[UUID] | None = None,
) -> DocumentFormat:
    format_type = get_format_type(db, format_type_id, company_id=company_id)

    draw = sequence_services.next_by_code(db, company_id, SEQUENCE_CODE)
    if draw is None:
        raise HTTPException(
            status_code=500,
            detail=f"No '{SEQUENCE_CODE}' sequence configured for this company",
        )

    templates = _checklist_templates(db, format_type, task_template_ids)
    due_date = company_today(db, company_id) + timedelta(
        days=format_type.standard_time_frame_days
    )

    require_study_in_company(db, study_id, company_id=company_id)
    require_user_in_company(db, dm_owner_id, company_id=company_id)
    require_user_in_company(db, qa_owner_id, company_id=company_id)
    require_user_in_company(db, sd_owner_id, company_id=company_id)

    production = DocumentFormat(
        company_id=company_id,
        production_number=draw.formatted,
        study_id=study_id,
        format_type_id=format_type_id,
        dm_owner_id=dm_owner_id,
        qa_owner_id=qa_owner_id,
        sd_owner_id=sd_owner_id,
        due_date=due_date,
        state=DocumentFormatState.draft,
        created_by_id=actor_id,
    )
    db.add(production)
    db.flush()

    for template in templates:
        db.add(
            DocumentFormatTask(
                company_id=company_id,
                production_id=production.id,
                template_task_id=template.id,
                name=template.name,
                sequence=template.sequence,
                is_required=template.is_required,
                state=FormatTaskState.pending,
            )
        )
    db.flush()

    chatter_log.log_creation(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=production.id,
        actor_id=actor_id,
        what=f"Document format {production.production_number}",
    )
    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=production.id,
        action=LifecycleAction.transition,
        to_state=DocumentFormatState.draft.value,
        actor_id=actor_id,
    )
    safe_commit(db)
    return production


def _build_context(
    db: Session, production: DocumentFormat
) -> DocumentFormatTransitionContext:
    tasks = list_format_tasks(db, production.id, company_id=production.company_id)
    required_unfinished = [
        t
        for t in tasks
        if t.is_required
        and t.state not in (FormatTaskState.completed, FormatTaskState.waived)
    ]
    return DocumentFormatTransitionContext(
        all_required_tasks_done=not required_unfinished,
        has_tasks=bool(tasks),
    )


def transition_document_format(
    db: Session,
    production_id: UUID,
    *,
    company_id: UUID,
    target: DocumentFormatState,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
    pin: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    signature_image_base64: str | None = None,
) -> DocumentFormat:
    production = get_document_format(db, production_id, company_id=company_id)
    source = production.state

    context = _build_context(db, production)
    try:
        transition = validate_document_format_transition(
            source, target, context, held_permissions
        )
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_hint,
            detail={"code": exc.code, "message": exc.message, **exc.details},
        ) from exc

    if transition.requires_reason and not (reason or "").strip():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "transition.reason_required",
                "message": f"Moving to {label(target)} needs a recorded reason.",
                "fields": {"reason": "Reason is required."},
            },
        )

    if target is DocumentFormatState.on_hold:
        production.state_before_hold = source.value
        production.on_hold_reason = reason
    elif source is DocumentFormatState.on_hold:
        production.state_before_hold = None

    if target is DocumentFormatState.cancelled:
        production.cancelled_reason = reason

    if target is DocumentFormatState.completed:
        production.completed_at = datetime.now(UTC)

    production.state = target
    db.flush()

    signature_id = None
    if transition.required_signature is not None:
        if not pin:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "signature.pin_required",
                    "message": "Enter your signature PIN to sign.",
                    "fields": {"pin": "PIN is required."},
                },
            )
        if not signature_image_base64:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "signature.image_required",
                    "message": "Draw or type your signature to sign.",
                    "fields": {"signature_image": "Signature is required."},
                },
            )
        signature = esignature.sign(
            db,
            company_id=company_id,
            entity_type=ENTITY_TYPE,
            entity_id=production.id,
            meaning=transition.required_signature,
            signer_id=actor_id,
            pin=pin,
            reason=reason,
            ip_address=ip_address,
            user_agent=user_agent,
            signature_image_base64=signature_image_base64,
        )
        signature_id = signature.id

    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type=ENTITY_TYPE,
        entity_id=production.id,
        action=LifecycleAction.transition,
        from_state=source.value,
        to_state=target.value,
        reason=reason,
        signature_id=signature_id,
        actor_id=actor_id,
    )
    chatter_log.log_transition(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=production.id,
        actor_id=actor_id,
        from_state=label(source),
        to_state=label(target),
        reason=reason,
    )
    safe_commit(db)
    return production


def resume_document_format(
    db: Session,
    production_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
) -> DocumentFormat:
    production = get_document_format(db, production_id, company_id=company_id)
    if (
        production.state != DocumentFormatState.on_hold
        or not production.state_before_hold
    ):
        raise HTTPException(
            status_code=409, detail="This document format is not on hold."
        )
    target = DocumentFormatState(production.state_before_hold)
    return transition_document_format(
        db,
        production_id,
        company_id=company_id,
        target=target,
        actor_id=actor_id,
        held_permissions=held_permissions,
    )


# ── Format Task checklist ──────────────────────────────────────────────────


def get_format_task(
    db: Session, production_id: UUID, task_id: UUID, *, company_id: UUID
) -> DocumentFormatTask:
    row = (
        db.query(DocumentFormatTask)
        .filter(
            DocumentFormatTask.id == task_id,
            DocumentFormatTask.production_id == production_id,
            DocumentFormatTask.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Checklist task not found")
    return row


def transition_format_task(
    db: Session,
    production_id: UUID,
    task_id: UUID,
    *,
    company_id: UUID,
    target: FormatTaskState,
    actor_id: UUID,
    held_permissions: frozenset[str],
    reason: str | None = None,
) -> DocumentFormatTask:
    production = get_document_format(db, production_id, company_id=company_id)
    if production.state != DocumentFormatState.dm_action:
        raise HTTPException(
            status_code=409,
            detail="Checklist tasks can only be worked while the production is in Document "
            "Management review.",
        )

    task = get_format_task(db, production_id, task_id, company_id=company_id)
    source = task.state

    try:
        transition = validate_format_task_transition(source, target, held_permissions)
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.status_hint,
            detail={"code": exc.code, "message": exc.message, **exc.details},
        ) from exc

    if transition.requires_reason and not (reason or "").strip():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "transition.reason_required",
                "message": f"Moving to {label(target)} needs a recorded reason.",
                "fields": {"reason": "Reason is required."},
            },
        )

    task.state = target
    if target is FormatTaskState.completed:
        task.completed_at = datetime.now(UTC)
    if target is FormatTaskState.waived:
        task.waived_reason = reason
    db.flush()

    lifecycle_history.record(
        db,
        company_id=company_id,
        entity_type="qadm_report_format_task",
        entity_id=task.id,
        action=LifecycleAction.transition,
        from_state=source.value,
        to_state=target.value,
        reason=reason,
        actor_id=actor_id,
    )
    body = f"Checklist task '{task.name}': {label(source)} → {label(target)}."
    if reason:
        body += f"\nReason: {reason}"
    chatter_log.log(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=production.id,
        actor_id=actor_id,
        body=body,
    )
    safe_commit(db)
    return task


def update_format_task_assignee(
    db: Session,
    production_id: UUID,
    task_id: UUID,
    *,
    company_id: UUID,
    held_permissions: frozenset[str],
    assignee_id: UUID | None,
) -> DocumentFormatTask:
    """Who a checklist task is assigned to — gated the same as every other
    document-format edit: any of the three review verbs. Kept separate
    from ``transition_format_task`` since reassigning a task is not itself a
    state move."""
    if not (held_permissions & _PRODUCTION_ACTION_VERBS):
        raise HTTPException(
            status_code=403,
            detail="You do not hold a document format review permission.",
        )
    production = get_document_format(db, production_id, company_id=company_id)
    if production.state in DOCUMENT_FORMAT_TERMINAL_STATES:
        raise read_only("document format", label(production.state).lower())
    task = get_format_task(db, production_id, task_id, company_id=company_id)
    require_user_in_company(db, assignee_id, company_id=company_id)
    if assignee_id != task.assignee_id:
        chatter_log.log_changes(
            db,
            company_id=company_id,
            res_model=ENTITY_TYPE,
            res_id=production.id,
            changes={
                "Assignee": (
                    _user_label(db, task.assignee_id),
                    _user_label(db, assignee_id),
                )
            },
            actor_id=_actor(),
            what=f"Checklist task '{task.name}'",
        )
    task.assignee_id = assignee_id
    safe_commit(db)
    return task


def _actor() -> UUID | None:
    from core.context import current_actor_id

    return current_actor_id.get()


def _user_label(db: Session, user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    from api.v1.chatter.tracking import _display_name
    from api.v1.users.models import User

    return _display_name(db, User, user_id)


# ── Document Format Action (ad-hoc follow-up items) ──────────────────────
#
# Row-scoped the same way CapaAction is: a holder of any DM/QA/SD review verb
# may raise or manage any row; otherwise only the row's own assignee may
# update it. No signature, no lifecycle-history entry — see
# domain/state_machine.py::DocumentFormatActionState for why.

_PRODUCTION_ACTION_VERBS = frozenset(
    {"report_dm_action", "report_qa_action", "report_sd_action"}
)


def list_production_actions(
    db: Session, production_id: UUID, *, company_id: UUID
) -> list[DocumentFormatAction]:
    return (
        db.query(DocumentFormatAction)
        .filter(
            DocumentFormatAction.production_id == production_id,
            DocumentFormatAction.company_id == company_id,
        )
        .order_by(DocumentFormatAction.created_at.asc())
        .all()
    )


def get_production_action(
    db: Session, production_id: UUID, action_id: UUID, *, company_id: UUID
) -> DocumentFormatAction:
    action = (
        db.query(DocumentFormatAction)
        .filter(
            DocumentFormatAction.id == action_id,
            DocumentFormatAction.production_id == production_id,
            DocumentFormatAction.company_id == company_id,
        )
        .first()
    )
    if action is None:
        raise HTTPException(status_code=404, detail="Follow-up action not found")
    return action


def create_production_action(
    db: Session,
    production_id: UUID,
    *,
    company_id: UUID,
    held_permissions: frozenset[str],
    title: str,
    description: str | None,
    assignee_id: UUID | None,
    due_date,
) -> DocumentFormatAction:
    if not (held_permissions & _PRODUCTION_ACTION_VERBS):
        raise HTTPException(
            status_code=403,
            detail="Raising a follow-up action requires a DM, QA, or SD review "
            "permission on document format.",
        )
    production = get_document_format(db, production_id, company_id=company_id)
    if production.state in DOCUMENT_FORMAT_TERMINAL_STATES:
        raise read_only("document format", label(production.state).lower())
    require_user_in_company(db, assignee_id, company_id=company_id)

    action = DocumentFormatAction(
        company_id=company_id,
        production_id=production_id,
        title=title,
        description=description,
        assignee_id=assignee_id,
        due_date=due_date,
        state=DocumentFormatActionState.draft,
    )
    db.add(action)
    db.flush()
    chatter_log.log(
        db,
        company_id=company_id,
        res_model=ENTITY_TYPE,
        res_id=production_id,
        actor_id=_actor(),
        body=f"Follow-up action added: {title}",
    )
    safe_commit(db)
    return action


def update_production_action(
    db: Session,
    production_id: UUID,
    action_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID,
    held_permissions: frozenset[str],
    title: str | None = None,
    description: str | None = None,
    assignee_id: UUID | None = None,
    due_date=None,
    state: DocumentFormatActionState | None = None,
) -> DocumentFormatAction:
    """Row-scoped: a caller with no DM/QA/SD review verb may only update a
    row they're assigned to — holders of any of those verbs may update any
    row. Mirrors ``services/capa.py::update_capa_action``."""
    action = get_production_action(db, production_id, action_id, company_id=company_id)

    if (
        not (held_permissions & _PRODUCTION_ACTION_VERBS)
        and action.assignee_id != actor_id
    ):
        raise HTTPException(
            status_code=403,
            detail="You can only update follow-up actions assigned to you.",
        )

    production = get_document_format(db, production_id, company_id=company_id)
    if production.state in DOCUMENT_FORMAT_TERMINAL_STATES:
        raise read_only("document format", label(production.state).lower())

    changes: dict[str, tuple] = {}
    if title is not None and title != action.title:
        changes["Title"] = (action.title, title)
        action.title = title
    if description is not None and description != action.description:
        changes["Description"] = (action.description, description)
        action.description = description
    if assignee_id is not None and assignee_id != action.assignee_id:
        require_user_in_company(db, assignee_id, company_id=company_id)
        changes["Assignee"] = (
            _user_label(db, action.assignee_id),
            _user_label(db, assignee_id),
        )
        action.assignee_id = assignee_id
    if due_date is not None and due_date != action.due_date:
        changes["Due date"] = (action.due_date, due_date)
        action.due_date = due_date
    if state is not None and state != action.state:
        changes["State"] = (action.state, state)
        action.state = state
        action.completed_at = (
            datetime.now(UTC) if state is DocumentFormatActionState.completed else None
        )

    if changes:
        chatter_log.log_changes(
            db,
            company_id=company_id,
            res_model=ENTITY_TYPE,
            res_id=production_id,
            changes=changes,
            actor_id=actor_id,
            what=f"Follow-up action '{action.title}'",
        )
    safe_commit(db)
    return action
