"""Templates: upload, replace, list, delete, and the one function every export
calls to get its file rendered.

An upload is checked three ways before it is stored — it must be a real
`.docx` (by its bytes), under the size limit, and its tags are read and
compared with the key contract. Every tag the export cannot fill as written
— an unknown name, or one that does not parse — must be mapped on the
template form's Variables panel before it is saved (Nii, 2026-10-16): to a
field, or to nothing for text that only looks like a tag. The Odoo importer
keeps the older rule through `store_template`: unknown tags are stored as a
warning and only an unparseable one is refused.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, UploadFile
from fastapi import status as http_status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from api.v1.users.models import User
from core.db import safe_commit
from core.file_validation import validate_file_size
from core.storage import delete_stored, open_stored, store_bytes

from . import engine
from .domain import contract
from .models import DocumentTemplate, TemplateEntity

TEMPLATE_MAX_BYTES = 20 * 1024 * 1024  # 20 MB, the same ceiling as app guides

_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9 ._()-]+")


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def user_display_name(user: User | None) -> str | None:
    if user is None:
        return None
    if user.profile and user.profile.full_name:
        return user.profile.full_name
    return user.email


def safe_download_name(name: str, ext: str = "docx") -> str:
    """A filename a browser will accept and a reader will recognise: the
    study number or deviation number plus the document kind, nothing from
    the client."""
    # The en dash in "Study – SOP" is not a header-safe character; a hyphen
    # keeps the name readable instead of printing an underscore.
    cleaned = (
        _UNSAFE_FILENAME.sub("_", name.replace("–", "-")).strip(" ._") or "document"
    )
    return f"{cleaned[:120]}.{ext}"


def resolve_binding(entity: str, discriminator: str) -> contract.Discriminator:
    try:
        entity_value = TemplateEntity(entity)
    except ValueError:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.entity_unknown",
            f"'{entity}' is not a kind of record this app exports.",
        ) from None
    spec = contract.get_discriminator(discriminator)
    if spec is None or spec.entity != entity_value.value:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.discriminator_unknown",
            f"'{discriminator}' is not a document kind for {entity_value.value}.",
        )
    return spec


# ── Reads ─────────────────────────────────────────────────────────────────


def _query(db: Session, company_id: UUID):
    return (
        db.query(DocumentTemplate)
        .options(joinedload(DocumentTemplate.uploaded_by).joinedload(User.profile))
        .filter(DocumentTemplate.company_id == company_id)
    )


def list_templates(
    db: Session, *, company_id: UUID, entity: TemplateEntity | None = None
) -> list[DocumentTemplate]:
    query = _query(db, company_id)
    if entity is not None:
        query = query.filter(DocumentTemplate.entity == entity)
    # Each document's default first, then its records' own templates.
    return query.order_by(
        DocumentTemplate.entity,
        DocumentTemplate.discriminator,
        DocumentTemplate.sample_record_id.is_(None).desc(),
        DocumentTemplate.name,
        DocumentTemplate.id,
    ).all()


def get_template(
    db: Session, template_id: UUID, *, company_id: UUID
) -> DocumentTemplate:
    template = _query(db, company_id).filter(DocumentTemplate.id == template_id).first()
    if template is None:
        raise _error(
            http_status.HTTP_404_NOT_FOUND, "template.not_found", "Template not found"
        )
    return template


# One template per document per record, plus an optional default — a template
# with no Record — for every other record (Nii, 2026-10-17). A study's Change
# Order is made from that study's own Change Order template if it has one,
# else from the default.


def template_for(
    db: Session, *, company_id: UUID, discriminator: str, record_id: UUID | None = None
) -> DocumentTemplate | None:
    """The template `record_id`'s document is made from: its own, else the
    document's default. Without a record, the default."""
    query = _query(db, company_id).filter(
        DocumentTemplate.discriminator == discriminator
    )
    if record_id is not None:
        own = query.filter(DocumentTemplate.sample_record_id == record_id).first()
        if own is not None:
            return own
    return query.filter(DocumentTemplate.sample_record_id.is_(None)).first()


def binding_holder(
    db: Session, *, company_id: UUID, discriminator: str, record_id: UUID | None
) -> DocumentTemplate | None:
    """The template already bound to (document, record); `record_id` None is
    the document's default."""
    query = _query(db, company_id).filter(
        DocumentTemplate.discriminator == discriminator
    )
    if record_id is None:
        return query.filter(DocumentTemplate.sample_record_id.is_(None)).first()
    return query.filter(DocumentTemplate.sample_record_id == record_id).first()


def default_discriminators(db: Session, *, company_id: UUID) -> set[str]:
    """Documents with a default template (no Record): what the Odoo import
    fills."""
    rows = (
        db.query(DocumentTemplate.discriminator)
        .filter(
            DocumentTemplate.company_id == company_id,
            DocumentTemplate.sample_record_id.is_(None),
        )
        .all()
    )
    return {row.discriminator for row in rows}


def record_template_flags(
    db: Session, *, company_id: UUID, record_id: UUID
) -> dict[str, set[str]]:
    """For a study's or deviation's export summary, by document:
    `uploaded` — a template applies (its own or the default); `ready` — that
    template has every variable matched or mapped; `on_record` — it is the
    record's own and ready, so the record's page shows its export button."""
    templates = (
        db.query(DocumentTemplate)
        .filter(
            DocumentTemplate.company_id == company_id,
            or_(
                DocumentTemplate.sample_record_id == record_id,
                DocumentTemplate.sample_record_id.is_(None),
            ),
        )
        .all()
    )
    applying: dict[str, DocumentTemplate] = {}
    for template in templates:
        if template.sample_record_id is None:
            applying.setdefault(template.discriminator, template)
    for template in templates:
        if template.sample_record_id == record_id:
            applying[template.discriminator] = template
    ready = {code for code, t in applying.items() if not unresolved_tags(t)}
    return {
        "uploaded": set(applying),
        "ready": ready,
        "on_record": {
            code
            for code, t in applying.items()
            if code in ready and t.sample_record_id == record_id
        },
    }


def unresolved_tags(template: DocumentTemplate) -> list[str]:
    """The stored file's open tags the map does not answer: what a template
    saved before mapping existed still prints blank or cannot fill."""
    tag_map = template.tag_map or {}
    open_tags = list(template.unknown_tags or []) + [
        t for t in template.invalid_tags or [] if t not in (template.unknown_tags or [])
    ]
    return [t for t in open_tags if t not in tag_map]


def to_response_dict(template: DocumentTemplate) -> dict:
    spec = contract.get_discriminator(template.discriminator)
    return {
        "id": template.id,
        "entity": template.entity,
        "discriminator": template.discriminator,
        "discriminator_label": spec.label if spec else template.discriminator,
        "name": template.name,
        "file_name": template.file_name,
        "size_bytes": template.size_bytes,
        "sha256": template.sha256,
        "tags": list(template.tags or []),
        "unknown_tags": list(template.unknown_tags or []),
        "invalid_tags": list(template.invalid_tags or []),
        "tag_map": dict(template.tag_map or {}),
        "unresolved_tags": unresolved_tags(template),
        "sample_record_id": template.sample_record_id,
        "uploaded_by_name": user_display_name(template.uploaded_by),
        "uploaded_at": template.uploaded_at,
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


# ── Checking and storing ──────────────────────────────────────────────────


def read_upload(file: UploadFile) -> bytes:
    validate_file_size(file, TEMPLATE_MAX_BYTES)
    data = file.file.read()
    file.file.seek(0)
    if not engine.is_docx(data):
        raise _error(
            http_status.HTTP_400_BAD_REQUEST,
            "template.not_docx",
            "The file is not a Word .docx document.",
        )
    return data


def check_template(spec: contract.Discriminator, data: bytes) -> contract.TagCheck:
    tags = engine.read_tags(data)
    return contract.check_tags(spec, tags.expressions, tags.statements)


def check_only(entity: str, discriminator: str, file: UploadFile) -> dict:
    spec = resolve_binding(entity, discriminator)
    data = read_upload(file)
    check = check_template(spec, data)
    return {
        "entity": TemplateEntity(entity),
        "discriminator": spec.code,
        "discriminator_label": spec.label,
        "file_name": (file.filename or "template.docx")[:255],
        "size_bytes": len(data),
        "tags": check.tags,
        "known": check.known,
        "unknown": check.unknown,
        "invalid": check.invalid,
        "loop_sources": check.loop_sources,
        "suggestions": suggestions(spec, check),
        "snippets": engine.tag_snippets(data, check.open),
        "known_fields": known_fields(spec, check),
        "ok": check.ok,
    }


_BASE = re.compile(r"[A-Za-z_]\w*")


def known_fields(spec: contract.Discriminator, check: contract.TagCheck) -> dict:
    """{matching tag: the field it shows, key and label}, numbered fields
    included. A word a list fills for each of its items (`co.name`) is not
    a field and is left out: the panel has nothing to say about it."""
    return _fields_of(spec, check.known)


def stored_known_fields(template: DocumentTemplate) -> dict:
    """The same for a saved template, from the tags stored with it, so the
    panel counts a reopened template as it counted the upload."""
    spec = contract.get_discriminator(template.discriminator)
    if spec is None:
        return {}
    open_tags = set(template.unknown_tags or []) | set(template.invalid_tags or [])
    return _fields_of(spec, [t for t in template.tags or [] if t not in open_tags])


def _fields_of(spec: contract.Discriminator, tags) -> dict:
    out = {}
    for tag in tags:
        match = _BASE.match(tag)
        if match and spec.known(match.group(0)):
            key = match.group(0)
            out[tag] = {"key": key, "label": contract.field_label(key)}
    return out


def suggestions(spec: contract.Discriminator, check: contract.TagCheck) -> dict:
    """{open tag: the field it most likely means}, for the Variables panel to
    preselect; the person still confirms each one."""
    out = {}
    for tag in check.open:
        key = contract.suggest(spec, tag, loop_source=tag in check.loop_sources)
        if key:
            out[tag] = key
    return out


def settle_map(
    spec: contract.Discriminator, check: contract.TagCheck, tag_map: dict
) -> dict:
    """The map to store for this file, or a 422: every open tag mapped, each
    to a field the document has (a list for a loop) or to nothing."""
    result = contract.resolve_map(spec, check, tag_map)
    if result.problems:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.bad_mapping",
            " ".join(result.problems),
        )
    if result.unresolved:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.unmapped_tags",
            "Map every variable before saving: "
            + ", ".join("{{" + t + "}}" for t in result.unresolved)
            + ". Choose the field each one shows, or Leave empty.",
        )
    return result.kept


def _refuse_invalid(check: contract.TagCheck) -> None:
    if check.invalid:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.invalid_tags",
            "The template has tags that cannot be filled: "
            + ", ".join("{{" + t + "}}" for t in check.invalid)
            + ". Retype them as plain names, e.g. {{Study_Days}}.",
        )


def _refuse_taken(
    db: Session,
    *,
    company_id: UUID,
    spec: contract.Discriminator,
    record_id: UUID | None = None,
    except_id: UUID | None = None,
) -> None:
    """One template per document per record, and one default per document:
    say which one already holds the place."""
    taken = binding_holder(
        db, company_id=company_id, discriminator=spec.code, record_id=record_id
    )
    if taken is None or taken.id == except_id:
        return
    what = "study" if spec.entity == contract.ENTITY_STUDY else "deviation"
    if record_id is None:
        raise _error(
            http_status.HTTP_409_CONFLICT,
            "template.kind_taken",
            f"There is already a default {spec.label} template, “{taken.name}”. "
            f"Open it to replace its file, or pick a Record to make one for a "
            f"single {what}.",
        )
    from . import samples  # the contexts it reads import this module

    option = samples.record_option(
        db, company_id=company_id, entity=spec.entity, record_id=record_id
    )
    raise _error(
        http_status.HTTP_409_CONFLICT,
        "template.kind_taken",
        f"There is already a {spec.label} template for "
        f"{option['label'] if option else f'this {what}'}, “{taken.name}”. "
        "Open it to replace its file.",
    )


def store_template(
    db: Session,
    *,
    company_id: UUID,
    entity: str,
    discriminator: str,
    data: bytes,
    file_name: str,
    name: str | None,
    uploaded_by_id: UUID | None,
    uploaded_at: datetime | None = None,
    tag_map: dict | None = None,
    sample_record_id: UUID | None = None,
) -> DocumentTemplate:
    """Create or replace the template bound to (entity, discriminator).

    With a `tag_map` (the template form), every open tag must be mapped
    (`settle_map`). Without one (the Odoo importer), a file whose tags do not
    parse is refused, unknown tags are stored as a warning, and a replaced
    file keeps the mappings that still apply.
    """
    spec = resolve_binding(entity, discriminator)
    check = check_template(spec, data)
    if tag_map is None:
        _refuse_invalid(check)
        kept = None
    else:
        kept = settle_map(spec, check, tag_map)

    backend, key = store_bytes(
        data,
        subdir=f"document_management/{company_id}",
        filename=f"{uuid.uuid4()}.docx",
        mime_type=engine.DOCX_MIME,
    )

    # The place this file takes: the record's own template, or (the importer)
    # the document's default.
    existing = binding_holder(
        db,
        company_id=company_id,
        discriminator=spec.code,
        record_id=sample_record_id,
    )
    previous = (existing.storage_backend, existing.storage_key) if existing else None
    template = existing or DocumentTemplate(
        company_id=company_id, entity=TemplateEntity(entity), discriminator=spec.code
    )
    template.name = (name or spec.label)[:255]
    template.storage_backend = backend
    template.storage_key = key
    template.file_name = (file_name or f"{spec.code}.docx")[:255]
    template.size_bytes = len(data)
    template.sha256 = hashlib.sha256(data).hexdigest()
    template.tags = check.tags
    template.unknown_tags = check.unknown
    template.invalid_tags = check.invalid
    template.tag_map = (
        kept
        if kept is not None
        else contract.resolve_map(spec, check, template.tag_map or {}).kept
    )
    if sample_record_id is not None:
        template.sample_record_id = sample_record_id
    template.uploaded_by_id = uploaded_by_id
    template.uploaded_at = uploaded_at or datetime.now(UTC)
    if existing is None:
        db.add(template)
    db.commit()
    db.refresh(template)
    if previous:
        delete_stored(*previous)
    return get_template(db, template.id, company_id=company_id)


def create_template(
    db: Session,
    *,
    company_id: UUID,
    entity: str,
    discriminator: str,
    file: UploadFile,
    name: str | None,
    uploaded_by_id: UUID | None,
    tag_map: dict | None = None,
    sample_record_id: UUID | None = None,
) -> DocumentTemplate:
    """The Templates page's Create: a new record, as in Odoo.

    With a Record it is that study's or deviation's own template; without,
    the document's default for every other record. A second template for the
    same document and record (or a second default) is refused, naming the one
    that holds the place — Odoo accepted any duplicate and then crashed at
    export. Replacing a file is an edit of the existing record
    (`update_template`). The Odoo importer replaces the default through
    `store_template`.
    """
    spec = resolve_binding(entity, discriminator)
    if sample_record_id is not None:
        from . import samples  # the contexts it reads import this module

        samples.check_record(
            db, company_id=company_id, spec=spec, record_id=sample_record_id
        )
    _refuse_taken(db, company_id=company_id, spec=spec, record_id=sample_record_id)
    data = read_upload(file)
    return store_template(
        db,
        company_id=company_id,
        entity=entity,
        discriminator=discriminator,
        data=data,
        file_name=file.filename or "template.docx",
        name=name,
        uploaded_by_id=uploaded_by_id,
        tag_map=tag_map if tag_map is not None else {},
        sample_record_id=sample_record_id,
    )


#: `update_template`'s "the record was not sent": None clears it.
UNCHANGED = object()


def update_template(
    db: Session,
    template_id: UUID,
    *,
    company_id: UUID,
    name: str | None,
    entity: str | None,
    discriminator: str | None,
    file: UploadFile | None,
    uploaded_by_id: UUID | None,
    tag_map: dict | None = None,
    sample_record_id=UNCHANGED,
) -> DocumentTemplate:
    """Edit a template from its form: rename it, bind it to another document
    kind, upload a new file, map its variables or pick its record. Only what
    is sent changes.

    A new file, another kind or a new map re-checks the tags, and every open
    tag must then be mapped (`settle_map`); a map not sent is the one already
    stored, less the tags the file no longer has. A kept record that does not
    fit a new kind is dropped.
    """
    from . import samples  # the contexts it reads import this module

    template = get_template(db, template_id, company_id=company_id)
    spec = resolve_binding(
        entity or template.entity.value, discriminator or template.discriminator
    )
    kind_changed = spec.code != template.discriminator

    if sample_record_id is not UNCHANGED:
        record = sample_record_id
        if record is not None:
            samples.check_record(db, company_id=company_id, spec=spec, record_id=record)
    else:
        record = template.sample_record_id
        if record is not None and kind_changed:
            try:
                samples.check_record(
                    db, company_id=company_id, spec=spec, record_id=record
                )
            except HTTPException:
                record = None
    if kind_changed or record != template.sample_record_id:
        # Moving to another document or another record (or to the default):
        # the place must be free.
        _refuse_taken(
            db,
            company_id=company_id,
            spec=spec,
            record_id=record,
            except_id=template.id,
        )

    data = read_upload(file) if file is not None else None
    if data is not None:
        check = check_template(spec, data)
    elif kind_changed or tag_map is not None:
        check = check_template(spec, template_bytes(template))
    else:
        check = None
    if check is not None:
        kept = settle_map(
            spec, check, tag_map if tag_map is not None else template.tag_map or {}
        )

    previous = None
    if data is not None:
        backend, key = store_bytes(
            data,
            subdir=f"document_management/{company_id}",
            filename=f"{uuid.uuid4()}.docx",
            mime_type=engine.DOCX_MIME,
        )
        previous = (template.storage_backend, template.storage_key)
        template.storage_backend = backend
        template.storage_key = key
        template.file_name = (file.filename or f"{spec.code}.docx")[:255]
        template.size_bytes = len(data)
        template.sha256 = hashlib.sha256(data).hexdigest()
        template.uploaded_by_id = uploaded_by_id
        template.uploaded_at = datetime.now(UTC)

    if check is not None:
        template.tags = check.tags
        template.unknown_tags = check.unknown
        template.invalid_tags = check.invalid
        template.tag_map = kept
    template.sample_record_id = record
    template.entity = TemplateEntity(spec.entity)
    template.discriminator = spec.code
    if name is not None:
        template.name = (name.strip() or spec.label)[:255]
    db.commit()
    if previous:
        delete_stored(*previous)
    return get_template(db, template.id, company_id=company_id)


def delete_template(db: Session, template_id: UUID, *, company_id: UUID) -> None:
    template = get_template(db, template_id, company_id=company_id)
    backend, key = template.storage_backend, template.storage_key
    db.delete(template)
    safe_commit(db)
    delete_stored(backend, key)


def bulk_delete(db: Session, ids: list[UUID], *, company_id: UUID) -> dict:
    done = 0
    skipped = []
    for template_id in ids:
        template = (
            _query(db, company_id).filter(DocumentTemplate.id == template_id).first()
        )
        if template is None:
            skipped.append({"id": template_id, "reason": "not found"})
            continue
        backend, key = template.storage_backend, template.storage_key
        db.delete(template)
        safe_commit(db)
        delete_stored(backend, key)
        done += 1
    return {"done": done, "skipped": skipped}


def template_bytes(template: DocumentTemplate) -> bytes:
    with open_stored(template.storage_backend, template.storage_key) as fh:
        return fh.read()


# ── Rendering for an export ──────────────────────────────────────────────


def render_document(
    db: Session,
    *,
    company_id: UUID,
    discriminator: str,
    context: dict,
    record_id: UUID | None = None,
) -> bytes:
    """The export's one call: find the template for `discriminator` — the
    record's own, else the default — and fill it.

    A missing template is a 404 that names the document kind, so the Exports
    page can say "upload a Change Order template" rather than "not found".
    """
    spec = contract.get_discriminator(discriminator)
    if spec is None:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.discriminator_unknown",
            f"'{discriminator}' is not a document kind.",
        )
    template = template_for(
        db, company_id=company_id, discriminator=spec.code, record_id=record_id
    )
    if template is None:
        raise _error(
            http_status.HTTP_404_NOT_FOUND,
            "template.missing",
            f"No {spec.label} template has been uploaded yet.",
        )
    try:
        return engine.render(
            template_bytes(template),
            context,
            html_keys=spec.html_keys,
            image_keys=spec.image_keys,
            tag_map=template.tag_map or {},
        )
    except engine.TemplateError as exc:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY, "template.unreadable", str(exc)
        ) from exc
    except engine.RenderError as exc:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.render_failed",
            str(exc),
        ) from exc
