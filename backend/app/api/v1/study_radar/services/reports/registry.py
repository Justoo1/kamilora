"""Which builder runs for which report type.

A dict rather than a chain of ``if`` statements, and checked for completeness at
import: a ``ReportType`` with no builder would otherwise queue happily and fail
only when the worker picked it up, minutes later and in a log nobody reads.
"""

from __future__ import annotations

from collections.abc import Callable

from ...models import ReportType
from . import not_on_prior, schedule_and_pipeline, wip_deferred
from .base import ReportData

#: Report type -> builder. Every builder has the same signature, which is what
#: makes `services/report_runs.py` able to execute any of them without knowing
#: which it has (spec 9.6).
BUILDERS: dict[ReportType, Callable[..., ReportData]] = {
    ReportType.wip_deferred_revenue: wip_deferred.build,
    ReportType.not_on_prior_run: not_on_prior.build,
    ReportType.master_study_schedule: (
        schedule_and_pipeline.build_master_study_schedule
    ),
    ReportType.predicted_revenue: schedule_and_pipeline.build_predicted_revenue,
    ReportType.predicted_quotation_sent: (
        schedule_and_pipeline.build_predicted_quotation_sent
    ),
    ReportType.study_financial: schedule_and_pipeline.build_study_financial,
}

#: Reports that file recognition snapshots (spec 9.2). Only WIP does today, and
#: the delta report reads what it filed.
SNAPSHOT_WRITERS: dict[ReportType, Callable[..., int]] = {
    ReportType.wip_deferred_revenue: wip_deferred.file_snapshots,
}

_missing = set(ReportType) - set(BUILDERS)
if _missing:
    raise RuntimeError(
        "study_radar: no report builder for "
        f"{sorted(t.value for t in _missing)}. Every ReportType needs one, or "
        "a caller can queue a run that can never succeed."
    )


def builder_for(report_type: ReportType) -> Callable[..., ReportData]:
    return BUILDERS[report_type]
