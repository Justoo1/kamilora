from collections.abc import Sequence
from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session, aliased, joinedload
from sqlalchemy.orm.attributes import flag_modified

from api.v1.hr.models import Employee
from api.v1.partners.models import Partner
from api.v1.sop_tracker.services.pin import verify_user_pin
from api.v1.user_profiles.utils import delete_old_file, save_profile_picture
from api.v1.users.models import User
from core.context import current_actor_id
from core.db import register_constraint_message, safe_commit, safe_flush
from core.loggers import logger
from core.org_chart_layout import (
    OrgChartLayoutMode,
    OrgChartSettings,
    apply_layout_rules,
    dump_rules,
    load_settings,
)
from core.org_chart_notify import notify_org_chart_needs_resign
from core.search import ilike_any
from core.signer_identity import resolve_signer_identity
from core.sorting import apply_sort
from core.validators import (
    FieldValueError,
    field_error,
    name_taken,
)

from .filters import ConsultantFilter
from .models import (
    Consultant,
    ConsultantCvCourse,
    ConsultantCvEducation,
    ConsultantCvExperience,
    ConsultantCvProfessionalOrg,
    ConsultantCvPublication,
    ConsultantOrgChartData,
    ConsultantOrgChartSignature,
    ConsultantStatus,
    ConsultantTag,
    ConsultantTagLink,
)
from .schemas import (
    CONTRACT_END_LABEL,
    CONTRACT_START_LABEL,
    BulkDeleteFailure,
    BulkDeleteResult,
    ConsultantCreate,
    ConsultantOrgChartNode,
    ConsultantOrgChartVariant,
    ConsultantUpdate,
    check_experience_dates,
)
from .utils import validate_signature_data_url

CHART_LABEL = "Consultant Management"

_CONTRACT_DATE_MESSAGE = (
    f"{CONTRACT_END_LABEL} must be on or after {CONTRACT_START_LABEL}."
)

# Backstops for anything that slips past the service checks below (CB-19) —
# never the generic "A conflicting record already exists."
register_constraint_message("ck_consultant_end_after_start", _CONTRACT_DATE_MESSAGE)
register_constraint_message(
    "ck_consultant_single_manager_type",
    "A consultant can report to only one manager — an employee or another "
    "consultant, not both.",
)
register_constraint_message(
    "uq_consultant_tag_name_per_company", "A tag with this name already exists."
)

# One label per enum value — the audit trail shows these, never the raw codes
# (CB-17). Mirrors CONSULTANT_STATUS_LABELS in frontend/lib/consultant-management.ts.
STATUS_LABELS: dict[ConsultantStatus, str] = {
    ConsultantStatus.onboarding: "Onboarding",
    ConsultantStatus.active: "Active",
    ConsultantStatus.on_leave: "On Leave",
    ConsultantStatus.contract_ended: "Contract Ended",
    ConsultantStatus.terminated: "Terminated",
}


# ── Audit trail ────────────────────────────────────────────────────────────────
# Consultant changes are logged to the record's Chatter thread as system
# ("tracking") entries, which the API never lets anyone delete (CB-26). The
# module writes them itself rather than through __chatter_track__ so that one
# save is one entry, and every value reads the way the screen shows it — status
# labels, manager/partner names, tag names, CV lines — not codes or ids (CB-24).

# Fields compared on create/update, in form order, with their on-screen labels.
_AUDITED_FIELDS: dict[str, str] = {
    "name": "Name",
    "job_title": "Job Title",
    "work_email": "Work Email",
    "work_phone": "Work Phone",
    "manager_id": "Manager (Employee)",
    "consultant_manager_id": "Manager (Consultant)",
    "partner_id": "Vendor/Partner",
    "user_id": "Linked User",
    "employee_id": "Linked Employee",
    "status": "Status",
    "start_date": "Contract Start Date",
    "end_date": "Contract End Date",
    "currency": "Currency",
    "hourly_rate": "Hourly Rate",
    "daily_rate": "Daily Rate",
    "notes": "Notes",
}


def _employee_display_name(emp: Employee) -> str:
    return (emp.preferred_name or f"{emp.first_name} {emp.last_name}").strip()


def _audit_value(db: Session, field: str, value) -> str | None:
    if value is None or value == "":
        return None
    if field == "status":
        return STATUS_LABELS.get(ConsultantStatus(value), str(value))
    if field == "manager_id":
        emp = db.get(Employee, value)
        return _employee_display_name(emp) if emp else str(value)
    if field == "consultant_manager_id":
        row = db.get(Consultant, value)
        return str(row.name) if row else str(value)
    if field == "partner_id":
        partner = db.get(Partner, value)
        return str(partner.name) if partner else str(value)
    if field == "employee_id":
        emp = db.get(Employee, value)
        return _employee_display_name(emp) if emp else str(value)
    if field == "user_id":
        user = db.get(User, value)
        if user is None:
            return str(value)
        return str((user.profile.full_name if user.profile else None) or user.email)
    if field in ("hourly_rate", "daily_rate"):
        return f"{float(value):,.2f}"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _record_audit(
    db: Session,
    consultant: Consultant,
    changes: Sequence[tuple[str, str, str | None, str | None]],
) -> None:
    """Add one tracking entry for ``changes`` ((field, label, old, new) tuples)
    to the pending transaction; the caller's commit persists it. Best-effort —
    a logging failure never blocks the user's own save."""
    real = [c for c in changes if c[2] != c[3]]
    if not real:
        return
    from api.v1.chatter.services import record_field_tracking

    try:
        with db.no_autoflush:
            record_field_tracking(
                db,
                res_model="consultants",  # Consultant.__chatter_model__
                res_id=consultant.id,  # pyright: ignore[reportArgumentType]
                company_id=consultant.company_id,  # pyright: ignore[reportArgumentType]
                changes=[
                    {
                        "field_name": field,
                        "field_label": label,
                        "old_value": old,
                        "new_value": new,
                        "field_type": "char",
                    }
                    for field, label, old, new in real
                ],
                actor_id=current_actor_id.get(),
            )
    except Exception:
        logger.warning(
            "Consultant audit entry failed for %s", consultant.id, exc_info=True
        )


# ── Validation helpers ─────────────────────────────────────────────────────────


def _validate_manager_id(
    db: Session, *, manager_id: UUID | None, company_id: UUID
) -> None:
    if manager_id is None:
        return
    manager = (
        db.query(Employee)
        .filter(Employee.id == manager_id, Employee.company_id == company_id)
        .first()
    )
    if not manager:
        raise field_error("manager_id", "The selected manager doesn't exist.")


def _validate_consultant_manager_id(
    db: Session,
    *,
    consultant_manager_id: UUID | None,
    consultant_id: UUID | None,
    company_id: UUID,
) -> None:
    """consultant_id is None on create — there's no existing record yet to
    cycle-check against, just self-reference (impossible before creation)."""
    if consultant_manager_id is None:
        return
    if consultant_id is not None and consultant_manager_id == consultant_id:
        raise field_error(
            "consultant_manager_id", "A consultant cannot be their own manager."
        )
    manager = (
        db.query(Consultant)
        .filter(
            Consultant.id == consultant_manager_id, Consultant.company_id == company_id
        )
        .first()
    )
    if not manager:
        raise field_error(
            "consultant_manager_id", "The selected consultant manager doesn't exist."
        )
    if consultant_id is None:
        return

    # Walk up the proposed manager's own consultant-manager chain — if it
    # ever reaches consultant_id, this assignment would create a cycle.
    seen = {consultant_manager_id}
    current = manager
    while current.consultant_manager_id is not None:
        if current.consultant_manager_id == consultant_id:
            raise field_error(
                "consultant_manager_id",
                f"{manager.name} already reports to this consultant, so this "
                "assignment would create a management cycle.",
            )
        if current.consultant_manager_id in seen:
            break  # defensive: a pre-existing cycle in the data, don't loop forever
        seen.add(current.consultant_manager_id)
        current = (
            db.query(Consultant)
            .filter(
                Consultant.id == current.consultant_manager_id,
                Consultant.company_id == company_id,
            )
            .first()
        )
        if current is None:
            break


def _validate_single_manager_type(
    manager_id: UUID | None, consultant_manager_id: UUID | None
) -> None:
    if manager_id and consultant_manager_id:
        raise field_error(
            "consultant_manager_id",
            "A consultant can report to only one manager — either an "
            "employee or another consultant, not both.",
        )


def _validate_partner_id(
    db: Session, *, partner_id: UUID | None, company_id: UUID
) -> None:
    if partner_id is None:
        return
    partner = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if not partner:
        raise field_error("partner_id", "The selected vendor/partner doesn't exist.")


def _validate_user_id(
    db: Session, *, user_id: UUID | None, consultant_id: UUID | None, company_id: UUID
) -> None:
    """A linked user is an account in this company, linked to one consultant
    only (CB-14 — the message names the consultant already holding it)."""
    if user_id is None:
        return
    user = (
        db.query(User).filter(User.id == user_id, User.company_id == company_id).first()
    )
    if not user:
        raise field_error("user_id", "The selected user doesn't exist.")
    holders = db.query(Consultant).filter(
        Consultant.company_id == company_id, Consultant.user_id == user_id
    )
    if consultant_id is not None:
        holders = holders.filter(Consultant.id != consultant_id)
    holder = holders.first()
    if holder:
        raise field_error(
            "user_id", f"This user is already linked to consultant {holder.name}."
        )


def _validate_employee_id(
    db: Session,
    *,
    employee_id: UUID | None,
    consultant_id: UUID | None,
    company_id: UUID,
) -> None:
    """Same rules as the user link, for an HR employee record."""
    if employee_id is None:
        return
    emp = (
        db.query(Employee)
        .filter(Employee.id == employee_id, Employee.company_id == company_id)
        .first()
    )
    if not emp:
        raise field_error("employee_id", "The selected employee doesn't exist.")
    holders = db.query(Consultant).filter(
        Consultant.company_id == company_id, Consultant.employee_id == employee_id
    )
    if consultant_id is not None:
        holders = holders.filter(Consultant.id != consultant_id)
    holder = holders.first()
    if holder:
        raise field_error(
            "employee_id",
            f"This employee is already linked to consultant {holder.name}.",
        )


def _validate_date_range(start_date, end_date) -> None:
    """Contract end ≥ start (CB-01) — a 422 under the end-date field, never a
    409. Create checks this in the schema too; update needs the merged values."""
    if start_date is not None and end_date is not None and end_date < start_date:
        raise field_error("end_date", _CONTRACT_DATE_MESSAGE)


# ── Consultant CRUD ────────────────────────────────────────────────────────────


def create_consultant(
    db: Session, data: ConsultantCreate, *, company_id: UUID
) -> Consultant:
    _validate_manager_id(db, manager_id=data.manager_id, company_id=company_id)
    _validate_consultant_manager_id(
        db,
        consultant_manager_id=data.consultant_manager_id,
        consultant_id=None,
        company_id=company_id,
    )
    _validate_single_manager_type(data.manager_id, data.consultant_manager_id)
    _validate_partner_id(db, partner_id=data.partner_id, company_id=company_id)
    _validate_user_id(
        db, user_id=data.user_id, consultant_id=None, company_id=company_id
    )
    _validate_employee_id(
        db, employee_id=data.employee_id, consultant_id=None, company_id=company_id
    )
    _validate_date_range(data.start_date, data.end_date)

    consultant = Consultant(company_id=company_id, **data.model_dump())
    db.add(consultant)
    safe_flush(db)
    _record_audit(
        db,
        consultant,
        [("record", "Consultant", None, f"Created {consultant.name}")]
        + [
            (field, label, None, _audit_value(db, field, getattr(consultant, field)))
            for field, label in _AUDITED_FIELDS.items()
            if field != "name"
        ],
    )
    safe_commit(db)
    db.refresh(consultant)

    if consultant.manager_id or consultant.consultant_manager_id:
        # No org-chart cache patching needed — get_org_chart_data reconciles
        # the saved layout against the live consultant/manager roster on
        # every read, merging in any new consultant automatically.
        invalidate_consultant_org_chart_signature(db, company_id=company_id)

    return get_consultant(db, consultant.id, company_id=company_id)


def _attach_manager_display_name(consultant: Consultant) -> Consultant:
    # ManagerSummary.name has no backing column on Employee (which only stores
    # first_name/last_name) — stash a transient display name on the loaded
    # relationship object so ManagerSummary.model_validate(..., from_attributes=True)
    # can read `.name` directly, the same trick Partner uses for children_count.
    if consultant.manager is not None:
        consultant.manager.name = _employee_display_name(consultant.manager)
    return consultant


def get_consultant(db: Session, consultant_id: UUID, *, company_id: UUID) -> Consultant:
    consultant = (
        db.query(Consultant)
        .options(
            joinedload(Consultant.manager),
            joinedload(Consultant.consultant_manager),
            joinedload(Consultant.partner),
            joinedload(Consultant.linked_user).joinedload(User.profile),
            joinedload(Consultant.linked_employee)
            .joinedload(Employee.user)
            .joinedload(User.profile),
            joinedload(Consultant.tags),
            joinedload(Consultant.experience),
            joinedload(Consultant.education),
            joinedload(Consultant.professional_orgs),
            joinedload(Consultant.publications),
            joinedload(Consultant.courses),
        )
        .filter(Consultant.id == consultant_id, Consultant.company_id == company_id)
        .first()
    )
    if not consultant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Consultant not found"
        )
    return _attach_manager_display_name(consultant)


# Sort keys the list page's column headings send (`sort=name` / `sort=-name`).
# "manager" sorts by whichever manager the row shows — employee or consultant.
_SortEmployee = aliased(Employee, name="sort_manager_employee")
_SortConsultantManager = aliased(Consultant, name="sort_manager_consultant")

CONSULTANT_SORT_COLUMNS = {
    "name": func.lower(Consultant.name),
    "job_title": func.lower(Consultant.job_title),
    "manager": func.lower(
        # NULLIF: concat() of two NULLs is " ", not NULL, and a blank
        # preferred name shouldn't win over the real one.
        func.coalesce(
            func.nullif(func.trim(_SortEmployee.preferred_name), ""),
            func.nullif(
                func.trim(
                    func.concat(_SortEmployee.first_name, " ", _SortEmployee.last_name)
                ),
                "",
            ),
            _SortConsultantManager.name,
        )
    ),
    "status": cast(Consultant.status, String),
    "work_email": func.lower(Consultant.work_email),
    "start_date": Consultant.start_date,
    "end_date": Consultant.end_date,
    "created_at": Consultant.created_at,
}


def list_consultants(
    db: Session, *, company_id: UUID, filter: ConsultantFilter
) -> list[Consultant]:
    query = (
        db.query(Consultant)
        .options(
            joinedload(Consultant.manager),
            joinedload(Consultant.consultant_manager),
            joinedload(Consultant.partner),
            joinedload(Consultant.linked_user).joinedload(User.profile),
            joinedload(Consultant.linked_employee)
            .joinedload(Employee.user)
            .joinedload(User.profile),
            joinedload(Consultant.tags),
        )
        .outerjoin(_SortEmployee, _SortEmployee.id == Consultant.manager_id)
        .outerjoin(
            _SortConsultantManager,
            _SortConsultantManager.id == Consultant.consultant_manager_id,
        )
        .filter(Consultant.company_id == company_id)
    )

    if filter.status is not None:
        query = query.filter(Consultant.status == filter.status)
    if filter.manager_id is not None:
        query = query.filter(Consultant.manager_id == filter.manager_id)
    if filter.partner_id is not None:
        query = query.filter(Consultant.partner_id == filter.partner_id)
    if filter.tag_id is not None:
        query = query.join(
            ConsultantTagLink, ConsultantTagLink.consultant_id == Consultant.id
        ).filter(ConsultantTagLink.tag_id == filter.tag_id)
    search = ilike_any(
        filter.q,
        Consultant.name,
        Consultant.work_email,
        Consultant.job_title,
        Consultant.work_phone,
    )
    if search is not None:
        query = query.filter(search)

    query = apply_sort(
        query,
        filter.sort,
        CONSULTANT_SORT_COLUMNS,
        default=func.lower(Consultant.name).asc(),
        tiebreak=Consultant.id,
    )
    return [_attach_manager_display_name(c) for c in query.all()]


def update_consultant(
    db: Session, consultant_id: UUID, data: ConsultantUpdate, *, company_id: UUID
) -> Consultant:
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)

    manager_provided = "manager_id" in payload
    consultant_manager_provided = "consultant_manager_id" in payload
    new_manager_id = payload.get("manager_id") if manager_provided else None
    new_consultant_manager_id = (
        payload.get("consultant_manager_id") if consultant_manager_provided else None
    )
    _validate_single_manager_type(new_manager_id, new_consultant_manager_id)

    # These two are mutually exclusive "reports to" fields — assigning one
    # replaces the other, it doesn't add a second manager alongside it.
    if manager_provided:
        _validate_manager_id(db, manager_id=new_manager_id, company_id=company_id)
        if new_manager_id:
            payload["consultant_manager_id"] = None
    if consultant_manager_provided:
        _validate_consultant_manager_id(
            db,
            consultant_manager_id=new_consultant_manager_id,
            consultant_id=consultant_id,
            company_id=company_id,
        )
        if new_consultant_manager_id:
            payload["manager_id"] = None

    if "user_id" in payload:
        _validate_user_id(
            db,
            user_id=payload["user_id"],
            consultant_id=consultant_id,
            company_id=company_id,
        )
    if "employee_id" in payload:
        _validate_employee_id(
            db,
            employee_id=payload["employee_id"],
            consultant_id=consultant_id,
            company_id=company_id,
        )

    # CB-01 on edit: compare the merged values (payload over the stored row),
    # since a PATCH may move only one side of the pair.
    new_start_date = payload.get("start_date", consultant.start_date)
    new_end_date = payload.get("end_date", consultant.end_date)
    _validate_date_range(new_start_date, new_end_date)

    before = {field: getattr(consultant, field) for field in _AUDITED_FIELDS}
    for field, value in payload.items():
        setattr(consultant, field, value)
    _record_audit(
        db,
        consultant,
        [
            (
                field,
                label,
                _audit_value(db, field, before[field]),
                _audit_value(db, field, getattr(consultant, field)),
            )
            for field, label in _AUDITED_FIELDS.items()
            if field in payload
        ],
    )
    safe_commit(db)

    if manager_provided or consultant_manager_provided:
        # No org-chart cache patching needed — reconciliation on read always
        # recomputes edges fresh from the current manager_id/
        # consultant_manager_id, so this always takes effect on the next
        # chart load.
        invalidate_consultant_org_chart_signature(db, company_id=company_id)

    return get_consultant(db, consultant_id, company_id=company_id)


def delete_consultant(db: Session, consultant_id: UUID, *, company_id: UUID) -> None:
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    # Structurally significant if this consultant has a manager of their own,
    # OR if anyone else reports to them (their removal reshapes the tree
    # either way).
    is_structurally_significant = (
        consultant.manager_id is not None
        or consultant.consultant_manager_id is not None
        or db.query(Consultant)
        .filter(Consultant.consultant_manager_id == consultant_id)
        .first()
        is not None
    )
    uploaded_photo = consultant.photo_upload
    db.delete(consultant)  # cascades CV sections + tag links
    safe_commit(db)
    if uploaded_photo:
        delete_old_file(uploaded_photo)
    # No org-chart cache patching needed — get_consultant_org_chart_nodes only
    # considers existing consultants, so reconciliation on read already
    # excludes this one from the saved layout.
    if is_structurally_significant:
        invalidate_consultant_org_chart_signature(db, company_id=company_id)


# ── Photo ──────────────────────────────────────────────────────────────────────


def upload_consultant_photo(
    db: Session, consultant_id: UUID, picture: UploadFile, *, company_id: UUID
) -> Consultant:
    """Store an uploaded photo — only when no linked user/employee supplies
    one (theirs is the consultant's photo then; see Consultant.photo)."""
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    if consultant.linked_photo:
        source = "user" if consultant.photo_source == "user" else "employee"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This consultant uses their linked {source}'s photo. "
                f"Unlink the {source} to upload one here."
            ),
        )
    old = consultant.photo_upload
    consultant.photo_upload = save_profile_picture(picture)
    _record_audit(
        db,
        consultant,
        [("photo", "Photo", "Uploaded" if old else None, "New photo uploaded")],
    )
    safe_commit(db)
    if old:
        delete_old_file(old)
    return get_consultant(db, consultant_id, company_id=company_id)


def remove_consultant_photo(
    db: Session, consultant_id: UUID, *, company_id: UUID
) -> Consultant:
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    old = consultant.photo_upload
    if not old:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This consultant has no uploaded photo.",
        )
    consultant.photo_upload = None
    _record_audit(db, consultant, [("photo", "Photo", "Uploaded", "Removed")])
    safe_commit(db)
    delete_old_file(old)
    return get_consultant(db, consultant_id, company_id=company_id)


def list_linkable_users(db: Session, *, company_id: UUID) -> list[dict]:
    """Active accounts in this company for the "Linked user" picker — a
    purpose-built list so consultant editors needn't hold the `users` app
    (same reason as HR's get_linkable_users)."""
    users = (
        db.query(User)
        .options(joinedload(User.profile))
        .filter(User.company_id == company_id, User.active.is_(True))
        .all()
    )
    rows = [
        {
            "id": u.id,
            "name": (u.profile.full_name if u.profile else None) or u.email,
            "email": u.email,
        }
        for u in users
    ]
    return sorted(rows, key=lambda r: str(r["name"]).lower())


def _exception_reason(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        return str(detail.get("message") or "Failed to delete")
    return detail if isinstance(detail, str) else "Failed to delete"


def bulk_delete_consultants(
    db: Session, consultant_ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    deleted_ids: list[UUID] = []
    failed: list[BulkDeleteFailure] = []
    for consultant_id in consultant_ids:
        try:
            delete_consultant(db, consultant_id, company_id=company_id)
            deleted_ids.append(consultant_id)
        except HTTPException as exc:
            db.rollback()
            failed.append(
                BulkDeleteFailure(id=consultant_id, reason=_exception_reason(exc))
            )
    return BulkDeleteResult(deleted_ids=deleted_ids, failed=failed)


def link_partner(
    db: Session, consultant_id: UUID, partner_id: UUID, *, company_id: UUID
) -> Consultant:
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    _validate_partner_id(db, partner_id=partner_id, company_id=company_id)
    old = _audit_value(db, "partner_id", consultant.partner_id)
    consultant.partner_id = partner_id
    _record_audit(
        db,
        consultant,
        [
            (
                "partner_id",
                "Vendor/Partner",
                old,
                _audit_value(db, "partner_id", partner_id),
            )
        ],
    )
    safe_commit(db)
    return get_consultant(db, consultant_id, company_id=company_id)


def unlink_partner(db: Session, consultant_id: UUID, *, company_id: UUID) -> Consultant:
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    old = _audit_value(db, "partner_id", consultant.partner_id)
    consultant.partner_id = None
    _record_audit(db, consultant, [("partner_id", "Vendor/Partner", old, None)])
    safe_commit(db)
    return get_consultant(db, consultant_id, company_id=company_id)


# ── CV sections ────────────────────────────────────────────────────────────────
# Experience/Education keep their own richer field sets; professional orgs,
# publications, and courses share one generic (name, sequence) shape and are
# driven through the same helper functions, parameterized by model class.

_CV_SECTION_LABELS = {
    ConsultantCvExperience: "Experience",
    ConsultantCvEducation: "Education",
    ConsultantCvProfessionalOrg: "Professional Organisation",
    ConsultantCvPublication: "Publication / Presentation",
    ConsultantCvCourse: "External Course / Meeting",
}


_CV_SUMMARY_FIELDS = {
    ConsultantCvEducation: ("certificate", "institution", "year"),
}


def _cv_summary(item) -> str:
    """One readable line for an audit entry about a CV row."""
    if isinstance(item, ConsultantCvExperience):
        role = " @ ".join(
            str(v) for v in (item.job_position, item.company_name) if v is not None
        )
        span = " – ".join(
            str(v) for v in (item.date_from, item.date_to) if v is not None
        )
        values = [role, getattr(item, "location", None), span]
    else:
        fields = _CV_SUMMARY_FIELDS.get(type(item), ("name",))
        values = [getattr(item, f, None) for f in fields]
    return ", ".join(str(v) for v in values if v) or "(blank entry)"


def _cv_audit_field(model_cls) -> tuple[str, str]:
    return model_cls.__tablename__, _CV_SECTION_LABELS.get(model_cls, "CV")


def _check_cv_lengths(model_cls, payload: dict) -> None:
    """The simple CV sections share one schema, but a professional
    organisation's name is a String(255) column while publications/courses are
    Text — so the length limit is read off the column itself (CB-10)."""
    for field, value in payload.items():
        column = model_cls.__table__.c.get(field)
        length = getattr(getattr(column, "type", None), "length", None)
        if isinstance(value, str) and length and len(value) > length:
            label = field.replace("_", " ").capitalize()
            raise field_error(field, f"{label} must be {length} characters or fewer.")


def add_cv_item(db: Session, consultant_id: UUID, model_cls, data, *, company_id: UUID):
    consultant = get_consultant(db, consultant_id, company_id=company_id)  # 404 guard
    _check_cv_lengths(model_cls, data.model_dump())
    item = model_cls(
        consultant_id=consultant_id, company_id=company_id, **data.model_dump()
    )
    db.add(item)
    field, label = _cv_audit_field(model_cls)
    _record_audit(db, consultant, [(field, label, None, _cv_summary(item))])
    safe_commit(db)
    db.refresh(item)
    return item


def _get_cv_item(
    db: Session, consultant_id: UUID, item_id: UUID, model_cls, company_id
):
    item = (
        db.query(model_cls)
        .filter(
            model_cls.id == item_id,
            model_cls.consultant_id == consultant_id,
            model_cls.company_id == company_id,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return item


def update_cv_item(
    db: Session,
    consultant_id: UUID,
    item_id: UUID,
    model_cls,
    data,
    *,
    company_id: UUID,
):
    item = _get_cv_item(db, consultant_id, item_id, model_cls, company_id)
    payload = data.model_dump(exclude_unset=True)
    _check_cv_lengths(model_cls, payload)
    if model_cls is ConsultantCvExperience:
        # CB-01 on edit — the merged From/To, not just the payload.
        try:
            check_experience_dates(
                payload.get("date_from", item.date_from),
                payload.get("date_to", item.date_to),
            )
        except FieldValueError as exc:
            raise field_error(exc.field, str(exc)) from exc
    before = _cv_summary(item)
    for field, value in payload.items():
        setattr(item, field, value)
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    field, label = _cv_audit_field(model_cls)
    _record_audit(db, consultant, [(field, label, before, _cv_summary(item))])
    safe_commit(db)
    db.refresh(item)
    return item


def delete_cv_item(
    db: Session, consultant_id: UUID, item_id: UUID, model_cls, *, company_id: UUID
) -> None:
    item = _get_cv_item(db, consultant_id, item_id, model_cls, company_id)
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    field, label = _cv_audit_field(model_cls)
    _record_audit(db, consultant, [(field, label, _cv_summary(item), None)])
    db.delete(item)
    safe_commit(db)


# ── Tag CRUD ───────────────────────────────────────────────────────────────────


def _attach_tag_consultant_count(db: Session, tag: ConsultantTag) -> ConsultantTag:
    count = (
        db.query(func.count(ConsultantTagLink.consultant_id))
        .join(Consultant, Consultant.id == ConsultantTagLink.consultant_id)
        .filter(ConsultantTagLink.tag_id == tag.id)
        .scalar()
    )
    tag.consultant_count = count or 0
    return tag


def list_tags(db: Session, *, company_id: UUID, q: str | None = None):
    query = db.query(ConsultantTag).filter(ConsultantTag.company_id == company_id)
    search = ilike_any(q, ConsultantTag.name)
    if search is not None:
        query = query.filter(search)
    tags = query.order_by(func.lower(ConsultantTag.name).asc(), ConsultantTag.id).all()
    return [_attach_tag_consultant_count(db, t) for t in tags]


def _check_tag_name_free(
    db: Session, name: str, *, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    """Tag names are unique ignoring case and extra spaces (CB-13)."""
    if name_taken(
        db,
        ConsultantTag.name,
        name,
        scope=(ConsultantTag.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=ConsultantTag.id,
    ):
        raise field_error(
            "name",
            f"A tag named '{name}' already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )


def create_tag(db: Session, data, *, company_id: UUID):
    _check_tag_name_free(db, data.name, company_id=company_id)
    tag = ConsultantTag(company_id=company_id, **data.model_dump())
    db.add(tag)
    safe_commit(db)
    db.refresh(tag)
    return _attach_tag_consultant_count(db, tag)


def update_tag(db: Session, tag_id: UUID, data, *, company_id: UUID):
    tag = (
        db.query(ConsultantTag)
        .filter(ConsultantTag.id == tag_id, ConsultantTag.company_id == company_id)
        .first()
    )
    if not tag:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tag not found"
        )
    payload = data.model_dump(exclude_unset=True)
    if "name" in payload:
        _check_tag_name_free(
            db, payload["name"], company_id=company_id, exclude_id=tag_id
        )
    for k, v in payload.items():
        setattr(tag, k, v)
    safe_commit(db)
    db.refresh(tag)
    return _attach_tag_consultant_count(db, tag)


def delete_tag(db: Session, tag_id: UUID, *, company_id: UUID) -> None:
    tag = (
        db.query(ConsultantTag)
        .filter(ConsultantTag.id == tag_id, ConsultantTag.company_id == company_id)
        .first()
    )
    if not tag:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tag not found"
        )
    # Odoo parity: deleting a tag just removes the label from its consultants
    # (the links cascade). The confirm dialog names how many it is on.
    db.delete(tag)  # cascades consultant_tag_links
    safe_commit(db)


def set_consultant_tags(
    db: Session, consultant_id: UUID, tag_ids: list[UUID], *, company_id: UUID
) -> Consultant:
    consultant = get_consultant(db, consultant_id, company_id=company_id)
    unique_ids = list({tid for tid in tag_ids}) if tag_ids else []
    new_names: list[str] = []
    if unique_ids:
        rows = (
            db.query(ConsultantTag.id, ConsultantTag.name)
            .filter(
                ConsultantTag.id.in_(unique_ids), ConsultantTag.company_id == company_id
            )
            .all()
        )
        valid_ids = {row[0] for row in rows}
        new_names = [row[1] for row in rows]
        missing = set(unique_ids) - valid_ids
        if missing:
            raise field_error(
                "tag_ids", "One or more of the selected tags no longer exist."
            )
    old_names = sorted(t.name for t in consultant.tags)
    db.query(ConsultantTagLink).filter(
        ConsultantTagLink.consultant_id == consultant.id
    ).delete()
    for tid in unique_ids:
        db.add(ConsultantTagLink(consultant_id=consultant.id, tag_id=tid))
    _record_audit(
        db,
        consultant,
        [
            (
                "tags",
                "Tags",
                ", ".join(old_names) or None,
                ", ".join(sorted(new_names)) or None,
            )
        ],
    )
    safe_commit(db)
    db.expire(consultant)
    return get_consultant(db, consultant_id, company_id=company_id)


# ── Org Chart ──────────────────────────────────────────────────────────────────
# A consultant reports to either an HR employee OR another consultant (e.g. a
# lead consultant managing a small team). The chart walks each assigned
# consultant's manager chain up — which may pass through any number of other
# consultants — until it either reaches a consultant with no manager at all
# (a root within this sub-tree) or hands off to the employee chain, same
# overall shape as the old Odoo module's fetch_consultant_data. Node ids are
# prefixed (`c-`/`e-`) so the two tables' UUIDs can never collide in one
# diagram.


def get_consultant_org_chart_nodes(
    db: Session, *, company_id: UUID
) -> list[ConsultantOrgChartNode]:
    assigned_consultants = (
        db.query(Consultant)
        .filter(
            Consultant.company_id == company_id,
            or_(
                Consultant.manager_id.isnot(None),
                Consultant.consultant_manager_id.isnot(None),
            ),
        )
        .all()
    )

    nodes: dict[str, ConsultantOrgChartNode] = {}
    visited_employee_ids: set[str] = set()
    visited_consultant_ids: set[str] = set()

    def employee_node_id(emp_id) -> str:
        return f"e-{emp_id}"

    def consultant_node_id(c_id) -> str:
        return f"c-{c_id}"

    def add_employee_chain(employee: Employee | None) -> None:
        current = employee
        while current is not None and str(current.id) not in visited_employee_ids:
            visited_employee_ids.add(str(current.id))
            nodes[employee_node_id(current.id)] = ConsultantOrgChartNode(
                id=employee_node_id(current.id),
                name=_employee_display_name(current),
                job_title=current.job_title,
                avatar=current.avatar,
                manager_id=employee_node_id(current.manager_id)
                if current.manager_id
                else None,
            )
            if current.manager_id is None:
                break
            current = (
                db.query(Employee)
                .filter(
                    Employee.id == current.manager_id, Employee.company_id == company_id
                )
                .first()
            )

    def add_consultant_chain(consultant: Consultant) -> None:
        current: Consultant | None = consultant
        while current is not None and str(current.id) not in visited_consultant_ids:
            visited_consultant_ids.add(str(current.id))
            manager_ref: str | None = None
            next_consultant: Consultant | None = None

            if current.consultant_manager_id:
                manager_ref = consultant_node_id(current.consultant_manager_id)
                next_consultant = (
                    db.query(Consultant)
                    .filter(
                        Consultant.id == current.consultant_manager_id,
                        Consultant.company_id == company_id,
                    )
                    .first()
                )
            elif current.manager_id:
                manager_ref = employee_node_id(current.manager_id)
                manager_emp = (
                    db.query(Employee)
                    .filter(
                        Employee.id == current.manager_id,
                        Employee.company_id == company_id,
                    )
                    .first()
                )
                if manager_emp:
                    add_employee_chain(manager_emp)

            nodes[consultant_node_id(current.id)] = ConsultantOrgChartNode(
                id=consultant_node_id(current.id),
                name=current.name,
                job_title=current.job_title,
                avatar=current.photo,
                manager_id=manager_ref,
            )
            current = next_consultant

    for consultant in assigned_consultants:
        add_consultant_chain(consultant)

    return list(nodes.values())


_VARIANT_FIELD_MAP = {
    ConsultantOrgChartVariant.standard: "data",
    ConsultantOrgChartVariant.with_images: "data_img",
    ConsultantOrgChartVariant.redacted: "redacted_data",
}


def _make_org_node(
    node: ConsultantOrgChartNode, variant: ConsultantOrgChartVariant
) -> dict:
    if variant == ConsultantOrgChartVariant.with_images:
        return {
            "id": node.id,
            "text": node.job_title or "",
            "title": node.name,
            "img": node.avatar or "",
        }
    if variant == ConsultantOrgChartVariant.redacted:
        return {"id": node.id, "text": node.job_title or "", "title": ""}
    return {"id": node.id, "text": f"{node.name}\n{node.job_title or ''}"}


_NODE_HEIGHT = 90
_HORIZONTAL_NUDGE = 40
_VERTICAL_GAP = 40


def _fallback_position(
    sibling_positions: list[dict], parent_position: dict | None
) -> dict | None:
    """Where to place a node with no saved x/y — mirrors
    api/v1/hr/services.py::_fallback_position. Once any node in the saved
    layout has been through "Edit Layout" -> "Apply", DHTMLX stops
    auto-arranging the whole tree, and a coordinate-less node can land far
    outside the manually-arranged area. Anchoring on the rightmost
    already-positioned sibling (or the parent, if this is its first
    positioned child) keeps new nodes visually near the existing layout —
    a small horizontal nudge plus a full row down — rather than off in open
    canvas space. Returns None when nothing nearby has a position yet, in
    which case the node is left coordinate-less for DHTMLX to auto-arrange."""
    if sibling_positions:
        anchor = max(sibling_positions, key=lambda p: p["x"])
        return {
            "x": anchor["x"] + _HORIZONTAL_NUDGE,
            "y": anchor["y"] + anchor.get("height", _NODE_HEIGHT) + _VERTICAL_GAP,
        }
    if parent_position:
        return {
            "x": parent_position["x"],
            "y": parent_position["y"]
            + parent_position.get("height", _NODE_HEIGHT)
            + _VERTICAL_GAP,
        }
    return None


def _reconcile_saved_layout(
    records: list,
    live_nodes: list[ConsultantOrgChartNode],
    variant: ConsultantOrgChartVariant,
) -> list:
    """Self-healing reconciliation, run on every read (get_org_chart_data) —
    same approach as HR's (see api/v1/hr/services.py::_reconcile_saved_layout).
    A node already in the saved layout keeps its position (including any
    manually-dragged x/y) but has its display text/title/img refreshed from
    the live record, so a rename always shows up without losing the manual
    layout; a live consultant/employee-chain node missing from it is merged
    in — anchored near a positioned neighbor when one exists (see
    _fallback_position), otherwise left coordinate-less; anyone no longer
    live is dropped. Edges are always recomputed fresh from the live
    manager_id chain rather than carried forward from the saved blob, so a
    manager reassignment can never silently fail to take effect."""
    live_ids = {n.id for n in live_nodes}
    existing_by_id = {
        r["id"]: r for r in records if "from" not in r and r.get("id") in live_ids
    }

    positioned_by_parent: dict[str | None, list[dict]] = {}
    for n in live_nodes:
        existing = existing_by_id.get(n.id)
        if existing and "x" in existing and "y" in existing:
            positioned_by_parent.setdefault(n.manager_id, []).append(existing)

    nodes = []
    for n in live_nodes:
        existing = existing_by_id.get(n.id)
        fresh = _make_org_node(n, variant)
        node = {**existing, **fresh} if existing else fresh
        if "x" not in node:
            parent_node = existing_by_id.get(n.manager_id) if n.manager_id else None
            if parent_node and ("x" not in parent_node or "y" not in parent_node):
                parent_node = None
            position = _fallback_position(
                positioned_by_parent.get(n.manager_id, []), parent_node
            )
            if position:
                node = {**node, **position}
                positioned_by_parent.setdefault(n.manager_id, []).append(node)
        nodes.append(node)
    node_ids = {n["id"] for n in nodes}
    edges = [
        {
            "id": f"{n.manager_id}-{n.id}",
            "from": n.manager_id,
            "to": n.id,
            "type": "line",
        }
        for n in live_nodes
        if n.id in node_ids and n.manager_id and n.manager_id in node_ids
    ]

    # Same multi-root handling as HR: keep only the root with the most
    # descendants (the real top of the chain) and its whole reporting tree;
    # any other disconnected root — and anyone hanging off it — is left off
    # the board until it connects into the main tree.
    has_incoming = {e["to"] for e in edges}
    roots = [n["id"] for n in nodes if n["id"] not in has_incoming]
    if len(roots) > 1:
        children_by_parent: dict[str, list[str]] = {}
        for e in edges:
            children_by_parent.setdefault(e["from"], []).append(e["to"])

        def _reachable_from(root_id: str) -> set[str]:
            seen = {root_id}
            stack = [root_id]
            while stack:
                current = stack.pop()
                for child in children_by_parent.get(current, []):
                    if child not in seen:
                        seen.add(child)
                        stack.append(child)
            return seen

        visible_ids = max(
            (_reachable_from(root) for root in roots), key=len, default=node_ids
        )
        nodes = [n for n in nodes if n["id"] in visible_ids]
        edges = [
            e for e in edges if e["from"] in visible_ids and e["to"] in visible_ids
        ]

    return nodes + edges


def get_org_chart_data(
    db: Session, *, company_id: UUID, variant: ConsultantOrgChartVariant
):
    from .schemas import ConsultantOrgChartDataResponse

    row = (
        db.query(ConsultantOrgChartData)
        .filter(ConsultantOrgChartData.company_id == company_id)
        .first()
    )
    if not row:
        return ConsultantOrgChartDataResponse(variant=variant, records=None)
    if row.layout_mode == OrgChartLayoutMode.rules:
        # Built fresh from the live chain on every read and never stored, as
        # HR's (api/v1/hr/services.py::get_org_chart_data).
        settings = load_settings(row.layout_mode, row.layout_rules)
        live_nodes = get_consultant_org_chart_nodes(db, company_id=company_id)
        records = apply_layout_rules(
            _reconcile_saved_layout([], live_nodes, variant),
            settings.rules,
            names={n.id: n.name for n in live_nodes},
        )
        return ConsultantOrgChartDataResponse(
            variant=variant, records=records, layout_mode=OrgChartLayoutMode.rules
        )
    field = _VARIANT_FIELD_MAP[variant]
    records = getattr(row, field)
    if records:
        live_nodes = get_consultant_org_chart_nodes(db, company_id=company_id)
        reconciled = _reconcile_saved_layout(records, live_nodes, variant)
        if reconciled != records:
            setattr(row, field, reconciled)
            flag_modified(row, field)
            safe_commit(db)
            records = reconciled
    return ConsultantOrgChartDataResponse(variant=variant, records=records)


def save_org_chart_data(
    db: Session, *, company_id: UUID, variant: ConsultantOrgChartVariant, records: list
) -> None:
    row = (
        db.query(ConsultantOrgChartData)
        .filter(ConsultantOrgChartData.company_id == company_id)
        .first()
    )
    if not row:
        row = ConsultantOrgChartData(company_id=company_id)
        db.add(row)
    field = _VARIANT_FIELD_MAP[variant]
    setattr(row, field, records)
    flag_modified(row, field)
    safe_commit(db)


def get_org_chart_settings(db: Session, *, company_id: UUID) -> OrgChartSettings:
    row = (
        db.query(ConsultantOrgChartData)
        .filter(ConsultantOrgChartData.company_id == company_id)
        .first()
    )
    if not row:
        return OrgChartSettings()
    return load_settings(row.layout_mode, row.layout_rules)


def save_org_chart_settings(
    db: Session, *, company_id: UUID, settings: OrgChartSettings
) -> OrgChartSettings:
    """One setting for all three views; the saved manual layouts are left as
    they are, so switching back to manual brings them back."""
    row = (
        db.query(ConsultantOrgChartData)
        .filter(ConsultantOrgChartData.company_id == company_id)
        .first()
    )
    if not row:
        row = ConsultantOrgChartData(company_id=company_id)
        db.add(row)
    row.layout_mode = settings.layout_mode.value
    row.layout_rules = dump_rules(settings.rules)
    flag_modified(row, "layout_rules")
    safe_commit(db)
    return load_settings(row.layout_mode, row.layout_rules)


# ── Signature sign-off ─────────────────────────────────────────────────────────


def get_consultant_org_chart_signature(db: Session, *, company_id: UUID):
    from .schemas import ConsultantOrgChartSignatureResponse

    row = (
        db.query(ConsultantOrgChartSignature)
        .filter(ConsultantOrgChartSignature.company_id == company_id)
        .first()
    )
    if not row or not row.signed_at:
        return ConsultantOrgChartSignatureResponse(signed=False)
    name, title = resolve_signer_identity(
        db, user_id=row.signed_by_id, company_id=company_id
    )
    return ConsultantOrgChartSignatureResponse(
        signed=True,
        signed_by_name=name,
        signed_by_title=title,
        signed_at=row.signed_at,
        signature=row.signature,
    )


def sign_consultant_org_chart(
    db: Session, *, company_id: UUID, user_id: UUID, signature: str, pin: str
):
    validate_signature_data_url(signature)
    verify_user_pin(db, user_id, pin)

    row = (
        db.query(ConsultantOrgChartSignature)
        .filter(ConsultantOrgChartSignature.company_id == company_id)
        .first()
    )
    if not row:
        row = ConsultantOrgChartSignature(company_id=company_id)
        db.add(row)
    row.signed_by_id = user_id
    row.signed_at = datetime.now(UTC)
    row.signature = signature
    safe_commit(db)
    return get_consultant_org_chart_signature(db, company_id=company_id)


def invalidate_consultant_org_chart_signature(db: Session, *, company_id: UUID) -> None:
    row = (
        db.query(ConsultantOrgChartSignature)
        .filter(ConsultantOrgChartSignature.company_id == company_id)
        .first()
    )
    if not row or not row.signed_at:
        return  # already unsigned — no-op, don't spam a re-sign email
    row.signed_by_id = None
    row.signed_at = None
    row.signature = None
    safe_commit(db)
    notify_org_chart_needs_resign(
        db,
        company_id=company_id,
        app_name="consultant_management",
        chart_label=CHART_LABEL,
    )
