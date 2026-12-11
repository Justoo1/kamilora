"""Report builders (spec 7, 9.6).

Each builder is a plain function with the signature::

    build(db, *, company_id, params) -> ReportData

and that signature is the reproducibility guarantee. A builder receives the
database and the parameters and nothing else; in particular it has no access to
the clock. ``params["as_of_date"]`` is where "now" comes from, and
``services/report_runs.py`` refuses to queue a run without it.

That is spec 9.6 enforced structurally rather than by review. The legacy reports
called ``fields.Date.today()`` inside the query, so the same report run twice on
the same data could disagree -- and did, across a midnight boundary or a month
end, which is exactly when finance was running them.
"""

from __future__ import annotations

from .base import ReportData, Sheet
from .registry import BUILDERS, builder_for

__all__ = ["BUILDERS", "ReportData", "Sheet", "builder_for"]
