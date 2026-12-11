"""Field-combination rules that apply regardless of entry point (schema
validation on create, merged-row validation on update) — kept out of
``schemas.py`` so ``services/deviations.py`` isn't reaching into another
module's private names to reuse the same rule on PATCH.
"""

from __future__ import annotations

from .state_machine import DeviationSecondaryClassification


class FieldRuleError(ValueError):
    """A rule failure that belongs to one field. Duck-types
    ``core.validators.FieldValueError`` (the 422 handler reads ``.field``)
    without importing it — nothing under ``domain/`` pulls in FastAPI."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


#: Field labels for the plain-language message below (CB-18).
FIELD_LABELS: dict[str, str] = {
    "sop_number": "SOP Number",
    "sop_section": "SOP Section",
    "sop_section_title": "SOP Section Title",
    "protocol_section": "Protocol Section",
    "protocol_section_title": "Protocol Section Title",
    "method_number": "Method Number",
    "method_section": "Method Section",
    "method_section_title": "Method Section Title",
    "method_sequence": "Method Sequence",
    "external_study_director": "External Study Director",
    "study_contributor_id": "Study Contributor",
    "glp_subsection_id": "GLP Subsection",
}

_SECONDARY_LABELS = {
    DeviationSecondaryClassification.sop: "SOP",
    DeviationSecondaryClassification.protocol: "Protocol",
    DeviationSecondaryClassification.glp: "GLP Subsection",
    DeviationSecondaryClassification.method: "Method",
}

#: secondary_classification -> the Deviation fields it's allowed to pair with.
#:
#: As legacy's form: a protocol deviation carries the SOP fields too (its view
#: shows SOP Number / Section Number / Section Title under both sop and
#: protocol). Kamilora once scoped protocol to its own two fields; restored
#: 2026-11-26 to match legacy, since imported protocol deviations hold SOP
#: numbers and would otherwise refuse every later edit.
_SOP_FIELDS = {"sop_number", "sop_section", "sop_section_title"}
SECONDARY_FIELD_MAP: dict[DeviationSecondaryClassification, set[str]] = {
    DeviationSecondaryClassification.sop: set(_SOP_FIELDS),
    DeviationSecondaryClassification.protocol: {
        *_SOP_FIELDS,
        "protocol_section",
        "protocol_section_title",
    },
    DeviationSecondaryClassification.method: {
        "method_number",
        "method_section",
        "method_section_title",
        "method_sequence",
        "external_study_director",
        "study_contributor_id",
    },
    DeviationSecondaryClassification.glp: {"glp_subsection_id"},
}
ALL_SECONDARY_FIELDS: set[str] = set.union(*SECONDARY_FIELD_MAP.values())


def check_secondary_classification_fields(values: dict) -> None:
    """Raise ``FieldRuleError`` (a ``ValueError``) if any conditional sub-field is set without its
    matching ``secondary_classification``. Called from both
    ``DeviationCreate``'s validator (the payload as given) and
    ``services.py::update_deviation`` (the payload merged onto the existing
    row, so a PATCH is checked against the *resulting* record)."""
    secondary = values.get("secondary_classification")
    set_fields = {f for f in ALL_SECONDARY_FIELDS if values.get(f) is not None}
    if not set_fields:
        return
    allowed = SECONDARY_FIELD_MAP.get(secondary, set()) if secondary else set()
    conflicting = set_fields - allowed
    if conflicting:
        field = sorted(conflicting)[0]
        owners = " or ".join(
            _SECONDARY_LABELS[k] for k, v in SECONDARY_FIELD_MAP.items() if field in v
        )
        raise FieldRuleError(
            field,
            f"{FIELD_LABELS.get(field, field)} can only be filled in when "
            f"Secondary Classification is {owners}.",
        )
