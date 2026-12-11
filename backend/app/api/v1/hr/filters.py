from dataclasses import dataclass
from uuid import UUID

from fastapi import Query

from .models import EmployeeStatus, EmploymentType


@dataclass
class EmployeeFilter:
    status: EmployeeStatus | None = Query(default=None)
    department_id: UUID | None = Query(default=None)
    employment_type: EmploymentType | None = Query(default=None)
    manager_id: UUID | None = Query(default=None)
    q: str | None = Query(default=None, max_length=255)
    # Column key from services.EMPLOYEE_SORT_COLUMNS, "-"-prefixed for descending.
    sort: str | None = Query(default=None, max_length=64)
    # Archived (inactive) employees are hidden from the register unless asked
    # for; an explicit `status` filter always wins.
    include_inactive: bool = Query(default=True)
    # The register's custom-filter builder, JSON-encoded (see
    # services._custom_filter_clause).
    filter: str | None = Query(default=None, max_length=4000)
    # department | status | employment_type — orders by the group first.
    group_by: str | None = Query(default=None, max_length=32)
