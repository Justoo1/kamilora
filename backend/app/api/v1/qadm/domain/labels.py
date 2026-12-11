"""Human labels for every QADM enum value (QA common bug CB-17).

State and outcome codes (``qa_action``, ``pending_effectiveness_check``,
``capa_required``…) reached users verbatim — in error messages, the History
panel and bulk-delete skip reasons. Every message the API writes for a person
goes through ``label()`` instead. The frontend keeps the same wording in its
own ``*_LABELS`` maps (``frontend/lib/qadm.ts``); keep the two in step.

Keyed by the enum *class name* so this module needs no imports — the pure
domain layer (``state_machine.py``) and the model-level enums
(``AuditPriority``, ``FindingSeverity`` …) can both use it without a cycle.
"""

from __future__ import annotations

from enum import Enum

LABELS: dict[str, dict[str, str]] = {
    "AuditState": {
        "draft": "Draft",
        "qa_action": "QA Review",
        "sd_action": "SD Review",
        "completed": "Completed",
        "on_hold": "On Hold",
        "cancelled": "Cancelled",
    },
    "AuditPriority": {
        "normal": "Normal",
        "low": "Low",
        "high": "High",
        "very_high": "Very High",
    },
    "FindingState": {
        "open": "Open",
        "in_progress": "In Progress",
        "disposition_pending": "Disposition Pending",
        "closed": "Closed",
    },
    "FindingSeverity": {
        "critical": "Critical",
        "major": "Major",
        "minor": "Minor",
        "observation": "Observation",
    },
    "FindingClassification": {
        "documentation": "Documentation",
        "procedural": "Procedural",
        "data_integrity": "Data Integrity",
        "equipment_facility": "Equipment/Facility",
        "training": "Training",
        "sop_deviation": "SOP Deviation",
        "other": "Other",
    },
    "FindingDispositionOutcome": {
        "no_action_required": "No Action Required",
        "capa_initiated": "CAPA Initiated",
        "risk_accepted": "Risk Accepted",
        "duplicate_rejected": "Duplicate/Rejected",
    },
    "DocumentFormatState": {
        "draft": "Draft",
        "dm_action": "DM Review",
        "qa_action": "QA Review",
        "sd_action": "SD Review",
        "completed": "Completed",
        "on_hold": "On Hold",
        "cancelled": "Cancelled",
    },
    "FormatTaskState": {
        "pending": "Pending",
        "in_progress": "In Progress",
        "completed": "Completed",
        "waived": "Waived",
    },
    "DocumentFormatActionState": {
        "draft": "Draft",
        "in_progress": "In Progress",
        "completed": "Completed",
        "cancelled": "Cancelled",
    },
    "CapaSourceType": {
        "audit_finding": "Audit Finding",
        "deviation": "Deviation",
        "ncr": "Non-Conformance",
        "management_review": "Management Review",
        "customer_complaint": "Customer Complaint",
        "trend_analysis": "Trend Analysis",
        "other": "Other",
    },
    "RootCauseMethod": {
        "five_whys": "5 Whys",
        "fishbone_ishikawa": "Fishbone/Ishikawa",
        "fmea": "FMEA",
        "other": "Other",
    },
    "EffectivenessOutcome": {
        "effective": "Effective",
        "not_effective": "Not Effective",
        "inconclusive": "Inconclusive",
    },
    "CapaState": {
        "draft": "Draft",
        "investigation": "Investigation",
        "action_planning": "Action Planning",
        "implementation": "Implementation",
        "pending_effectiveness_check": "Pending Effectiveness Check",
        "closed": "Closed",
        "cancelled": "Cancelled",
    },
    "CapaActionState": {
        "pending": "Pending",
        "in_progress": "In Progress",
        "completed": "Completed",
    },
    "DeviationRecordType": {
        "deviation": "Deviation",
        "non_conformance": "Non-Conformance",
    },
    "DeviationState": {
        "draft": "Draft",
        "investigation": "Investigation",
        "disposition_pending": "Disposition Pending",
        "closed": "Closed",
        "cancelled": "Cancelled",
    },
    "DeviationDispositionOutcome": {
        "capa_required": "CAPA Required",
        "closed_no_capa": "Closed, No CAPA",
        "risk_accepted": "Risk Accepted",
        "rejected_not_a_deviation": "Rejected — Not a Deviation",
    },
}


def humanize(code: str) -> str:
    """Fallback for a value no map names: ``on_hold`` → ``On hold``."""
    text = code.replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else code


def label(value: Enum | None) -> str:
    """The person-facing name of an enum member (``—`` for None)."""
    if value is None:
        return "—"
    raw = str(value.value)
    return LABELS.get(type(value).__name__, {}).get(raw) or humanize(raw)


def label_of(enum_name: str, raw: str | None) -> str:
    """Same, for a value stored as a plain string (``state_before_hold``,
    ``qadm_lifecycle_history.to_state``)."""
    if raw is None:
        return "—"
    return LABELS.get(enum_name, {}).get(raw) or humanize(raw)
