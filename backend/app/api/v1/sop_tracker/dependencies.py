from uuid import UUID

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from api.v1.auth.dependencies import get_current_user, require_permission
from api.v1.auth.schemas import TokenData
from api.v1.hr.dependencies import can_print_employee_reports
from api.v1.users.models import User
from core.db import get_db
from core.dependencies import CurrentCompany

# One app, one set of guards. See permissions.py for the group/verb model.
#
# Two things these guards deliberately do NOT do, because the service layer
# already does them better:
#
#   * Row scoping. Which documents (and therefore which versions, procedures
#     and signatures) a caller may see is decided by
#     services/documents.py::_doc_row_scope, because it depends on the row, not
#     just the verb. Read endpoints take `require_sop_any` and let the service
#     narrow or 404.
#   * Ownership. Approve/reject/lock/unlock/reassign are owner-based — the
#     DOCUMENT owner acts, not a group. Those take `require_sop_read` (enough to
#     be a staff member at all) and the service enforces the ownership.

# "Holds any SOP group." The floor for anything the service itself scopes:
# document reads, version/procedure reads, and a caller's own readings.
# Empty perm list = "user must hold ANY group on this app".
require_sop_any = require_permission("sop_tracker", [])

# Broad reader — every document in the tenant. The two scoped-reader groups do
# NOT have this; that is exactly what makes them scoped.
require_sop_read = require_permission("sop_tracker", ["read"])

require_sop_create = require_permission("sop_tracker", ["create"])
require_sop_update = require_permission("sop_tracker", ["update"])
require_sop_delete = require_permission("sop_tracker", ["delete"])

# Archive/unarchive. Weaker than `delete` so the Archivist role can retire an
# old revision without being able to destroy records.
require_sop_archive = require_permission("sop_tracker", ["archive"])

# Authoring: create/edit a version and its procedures, and submit for approval.
require_sop_submit = require_permission("sop_tracker", ["submit"])

# Document types + word exceptions.
require_sop_configure = require_permission("sop_tracker", ["configure"])

# Reading groups, other people's readings and read-status grids, and the
# tenant-wide compliance report.
require_sop_manage_readings = require_permission("sop_tracker", ["manage_readings"])

# SOP index snapshots (Reports > SOP index > Snapshots) — generate/regenerate/
# delete are admin-only; viewing the list/detail only needs require_sop_read.
require_sop_manage_index_snapshots = require_permission(
    "sop_tracker", ["manage_index_snapshots"]
)

# Reviewer add-on. Meaningful only when FEATURE_SOP_REVIEWER is enabled for
# this region — review_version() in services/versions.py 404s if the flag is
# off even though this dependency itself doesn't check it (a caller must
# still hold the verb; the flag is a separate, region-level gate).
require_sop_review = require_permission("sop_tracker", ["review"])


async def require_sop_read_report_access(
    employee_id: UUID,
    company_id: CurrentCompany,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """The "SOPs Read" PDF, linked from the Employees kanban card.

    Deliberately NOT an SOP Tracker group check: it follows the card's own rule
    (hr.dependencies.can_print_employee_reports — staff linked to an employee
    record, or an External User), so it works with no SOP group at all. Beyond
    that, a Reading Admin / Document Admin (`manage_readings`) may open anyone's,
    and an employee always their own. 404 for an employee outside the tenant.
    """
    from .services.read_status import _load_employee_for_tenant, _user_can_see_any_grid

    emp = _load_employee_for_tenant(db, employee_id=employee_id, company_id=company_id)
    if emp.user_id == current_user.user_id:
        return
    user = db.query(User).filter(User.id == current_user.user_id).first()
    if user and can_print_employee_reports(db, user, company_id):
        return
    if _user_can_see_any_grid(db, current_user.user_id):
        return
    raise HTTPException(status_code=403, detail="You can only view your own SOP record")
