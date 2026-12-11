"""Display labels for every Deviation Tracker enum (QA common bug CB-17).

The frontend keeps the same maps in ``lib/deviation-tracker.ts``; this copy is
what the server writes into audit-trail entries, PDF reports, exports and
error messages, so none of them shows a system code like ``in_progress`` or
``five_whys``. Keep the two in step when an enum gains a value.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from .state_machine import (
    CapaActionState,
    CapaPriority,
    CapaState,
    CapaType,
    DeviationClassification,
    DeviationDepartment,
    DeviationDispositionOutcome,
    DeviationFunctionalArea,
    DeviationRecordType,
    DeviationSecondaryClassification,
    DeviationSeverity,
    DeviationState,
    RootCauseMethod,
)

LABELS: dict[type[Enum], dict[str, str]] = {
    DeviationRecordType: {
        "deviation": "Deviation",
        "non_conformance": "Non-Conformance",
    },
    DeviationClassification: {"study": "Study", "facility": "Facility"},
    DeviationSecondaryClassification: {
        "sop": "SOP",
        "protocol": "Protocol",
        "glp": "GLP Subsection",
        "method": "Method",
    },
    DeviationFunctionalArea: {
        "animal_care": "Animal Care",
        "analytical": "Analytical",
        "clinical_lab": "Clinical Lab",
        "histology_necropsy": "Histology / Necropsy",
        "in_life": "In-Life",
        "surgery": "Surgery",
        "formulation": "Formulation",
        "facility": "Facility",
    },
    DeviationDepartment: {
        "pharmacology": "Pharmacology",
        "pharmacokinetics": "Pharmacokinetics",
        "toxicology": "Toxicology",
        "analytical": "Analytical",
        "facility": "Facility",
    },
    DeviationSeverity: {
        "none": "None",
        "minor": "Minor",
        "major": "Major",
        "critical": "Critical",
    },
    DeviationDispositionOutcome: {
        "capa_required": "CAPA Required",
        "closed_no_capa": "Closed, No CAPA",
        "risk_accepted": "Risk Accepted",
        "rejected_not_a_deviation": "Rejected — Not a Deviation",
    },
    DeviationState: {
        "draft": "Draft",
        "in_progress": "In Progress",
        "reviewed": "Reviewed",
        "author_signed": "Author Signed",
        "completed": "Completed",
        "cancelled": "Cancelled",
    },
    CapaType: {
        "corrective": "Corrective",
        "preventive": "Preventive",
        "both": "Corrective & Preventive",
    },
    RootCauseMethod: {
        "five_whys": "5 Whys",
        "fishbone_ishikawa": "Fishbone / Ishikawa",
        "fmea": "FMEA",
        "other": "Other",
    },
    CapaPriority: {
        "low": "Low",
        "medium": "Medium",
        "high": "High",
        "urgent": "Urgent",
    },
    CapaState: {
        "draft": "Draft",
        "approved": "Approved",
        "in_progress": "In Progress",
        "completed": "Completed",
        "verified": "Verified",
        "closed": "Closed",
        "cancelled": "Cancelled",
    },
    CapaActionState: {
        "pending": "Pending",
        "in_progress": "In Progress",
        "completed": "Completed",
    },
}


def label(value: Any, default: str = "—") -> str:
    """The display label of an enum member (``None`` → ``default``). Typed
    ``Any`` because the models' legacy ``Column`` attributes type-check as
    ``Column[...]`` rather than the enum they hold at runtime."""
    if value is None:
        return default
    if not isinstance(value, Enum):
        return _humanize(str(value))
    return LABELS.get(type(value), {}).get(value.value) or _humanize(value.value)


def state_label(enum_type: type[Enum], raw: Any, default: str = "—") -> str:
    """Label for a state stored as a plain string (lifecycle history rows)."""
    if not raw:
        return default
    return LABELS.get(enum_type, {}).get(str(raw)) or _humanize(str(raw))


def _humanize(raw: str) -> str:
    text = raw.replace("_", " ").strip()
    return text[:1].upper() + text[1:]
