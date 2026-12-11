"""The template key contract: which Jinja tags each export hands its template.

Odoo never wrote this down. A template's tags were whatever the author typed
and the context was whatever the Python happened to build, and the two met
only at export time, where a mismatch rendered blank (or, for the four
unparsable tags in the shipped deviation templates, crashed). Here the
contract is data, so an upload can be checked against it and the Exports page
can show what a template will be filled with.

The key names are the Odoo ones, unchanged, so the uploaded templates keep
working. The additions (loop lists, `Facility_Director`, formatted dates) are
the bug fixes of decision 4 in the rebuild tracker.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ENTITY_STUDY = "study"
ENTITY_DEVIATION = "deviation"

CHANGE_ORDER = "change_order"
FORMULATION_SHEET = "formulation_sheet"


DEVIATION_CLASSIFICATIONS = ("study", "facility")
DEVIATION_SECONDARIES = ("sop", "protocol", "glp", "method")
_SECONDARY_LABELS = {
    "sop": "SOP",
    "protocol": "Protocol",
    "glp": "GLP",
    "method": "Method",
}


def deviation_discriminator(classification: str, secondary: str) -> str:
    return f"deviation_{classification}_{secondary}"


@dataclass(frozen=True)
class Discriminator:
    """One kind of document a template can be bound to."""

    entity: str
    code: str
    label: str
    #: Plain keys the context always carries.
    keys: frozenset[str]
    #: Regular expressions for numbered keys (`test_substance3`).
    patterns: tuple[str, ...] = ()
    #: Keys whose value is HTML, rendered as a Word sub-document.
    html_keys: frozenset[str] = frozenset()
    #: Keys whose value is an image (a drawn signature), placed inline.
    image_keys: frozenset[str] = frozenset()
    #: Keys whose value is a list, for `{% for %}` loops.
    list_keys: frozenset[str] = frozenset()
    #: Where the engine gets its data, for the Templates page.
    note: str = ""

    def known(self, name: str) -> bool:
        if name in self.keys or name in self.list_keys:
            return True
        return any(re.fullmatch(p, name) for p in self.patterns)


_CO_KEYS = frozenset(
    {
        "partner_id_name",
        "address",
        "city",
        "country",
        "date_of_msa",
        "study_number",
        "study_title",
        "order_number",
        "number_of_change_orders",
        "current_date",
        "study_value",
        "str_change_order_value",
        "total_value",
    }
)

_FORMULATION_KEYS = frozenset(
    {"study_number", "study_title", "Vehicle", "solution_id", "reagent_expiration_date"}
)

_DEVIATION_COMMON = frozenset(
    {
        "deviation_number",
        "Author",
        "Responsible_Party",
        "Date_of_Occurrence",
        "Author_Signed_Date",
        "Study_Director_Signed_Date",
        "SD_Acknowledgement_Date",
        "Description_of_Deviation_Event",
        "Directive_Deviated_From",
        "Impact_Assessment",
        "Secondary_Classification",
        "Severity",
        "Author_Signature",
        "Study_Director_Signature",
        "SD_Acknowledgement_Signature",
        # On every form: the study ones print it as such, and the shipped
        # Facility-Protocol form carries it too (found by the migration run).
        "Affected_Animals",
    }
)
_DEVIATION_STUDY = frozenset(
    {
        "Study_Deviation_Number",
        "Study_Number",
        "Study_Director_SD",
        "Study_Days",
    }
)
_DEVIATION_FACILITY = frozenset(
    {"Facility_Deviation_Number", "Functional_Area", "Facility_Director"}
)
_DEVIATION_SOP = frozenset({"SOP_Number", "SOP_Section_Number", "SOP_Section_Title"})
_DEVIATION_BY_SECONDARY = {
    "sop": _DEVIATION_SOP,
    # Protocol templates also carry the SOP cross-reference block.
    "protocol": frozenset({"Protocol_Section_Number", "Protocol_Section_Title"})
    | _DEVIATION_SOP,
    "glp": frozenset({"GLP_Subsection", "FDA_GLP_Subsection"}),
    "method": frozenset({"Method_Number", "Method_Section_Number", "Sequence"}),
}
DEVIATION_HTML_KEYS = frozenset(
    {"Description_of_Deviation_Event", "Directive_Deviated_From", "Impact_Assessment"}
)
DEVIATION_IMAGE_KEYS = frozenset(
    {"Author_Signature", "Study_Director_Signature", "SD_Acknowledgement_Signature"}
)


def _deviation_discriminators() -> list[Discriminator]:
    out = []
    for classification in DEVIATION_CLASSIFICATIONS:
        for secondary in DEVIATION_SECONDARIES:
            keys = (
                _DEVIATION_COMMON
                | (
                    _DEVIATION_STUDY
                    if classification == "study"
                    else _DEVIATION_FACILITY
                )
                | _DEVIATION_BY_SECONDARY[secondary]
            )
            out.append(
                Discriminator(
                    entity=ENTITY_DEVIATION,
                    code=deviation_discriminator(classification, secondary),
                    label=f"{classification.title()} – {_SECONDARY_LABELS[secondary]} deviation",
                    keys=keys,
                    html_keys=DEVIATION_HTML_KEYS,
                    image_keys=DEVIATION_IMAGE_KEYS,
                    note=(
                        "Filled from the Deviation Tracker: the deviation's fields, "
                        "its study, and the latest signature of each kind."
                    ),
                )
            )
    return out


DISCRIMINATORS: dict[str, Discriminator] = {
    d.code: d
    for d in [
        Discriminator(
            entity=ENTITY_STUDY,
            code=CHANGE_ORDER,
            label="Change Order",
            keys=_CO_KEYS,
            # Odoo's flat keys: change order N, line i, both single digits.
            patterns=(
                r"change_order_line_text[1-9][1-9]",
                r"change_order_price[1-9][1-9]",
            ),
            list_keys=frozenset({"change_orders"}),
            note=(
                "Filled from Projects: the study, its sponsor's address, its "
                "sales order and its change orders, drafts included. The MSA date is "
                "typed when exporting."
            ),
        ),
        Discriminator(
            entity=ENTITY_STUDY,
            code=FORMULATION_SHEET,
            label="Formulation Sheet",
            keys=_FORMULATION_KEYS,
            patterns=(
                r"test_substance[1-9]\d*",
                r"test_substance_batch[1-9]\d*",
                r"test_substance_exp_date[1-9]\d*",
            ),
            list_keys=frozenset({"test_substances", "reagents"}),
            note=(
                "Filled from the Substance Tracker: the study's test articles in "
                "number order, and its first reagent as the vehicle."
            ),
        ),
        *_deviation_discriminators(),
    ]
}

ENTITY_LABELS = {
    ENTITY_STUDY: "Study",
    ENTITY_DEVIATION: "Deviation",
}


def discriminators_for(entity: str) -> list[Discriminator]:
    return [d for d in DISCRIMINATORS.values() if d.entity == entity]


def get_discriminator(code: str) -> Discriminator | None:
    return DISCRIMINATORS.get(code)


# ── Tag checking ──────────────────────────────────────────────────────────

#: A Jinja expression this engine will fill: an identifier, optional
#: attribute / index access, optional filters. Anything else — a call, an
#: arithmetic expression, the stray bracket in the shipped Facility-SOP
#: template — is reported as invalid rather than left to crash at export.
_VALID_EXPR = re.compile(
    r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*|\[[^\]]+\])*"
    r"(?:\s*\|\s*[A-Za-z_]\w*(?:\([^()]*\))?)*"
)
_BASE_NAME = re.compile(r"[A-Za-z_]\w*")
_FOR_LOOP = re.compile(
    r"for\s+([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s+in\s+([A-Za-z_]\w*)"
)
#: docxtpl's paragraph / run / row / cell modifiers on a tag.
_MODIFIER = re.compile(r"^(?:p|r|tr|tc)\s+")


@dataclass
class TagCheck:
    """What a template asks for, against what the export will give it."""

    tags: list[str] = field(default_factory=list)
    known: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)
    #: The names `{% for … in name %}` loops over, known or not: one of these
    #: can only be mapped to a list.
    loop_sources: list[str] = field(default_factory=list)

    @property
    def open(self) -> list[str]:
        """The tags the export cannot fill as written, for the Variables
        panel to map: unknown names, then tags that do not parse."""
        return self.unknown + [t for t in self.invalid if t not in self.unknown]

    @property
    def ok(self) -> bool:
        return not self.unknown and not self.invalid


def check_tags(
    discriminator: Discriminator, expressions: list[str], statements: list[str]
) -> TagCheck:
    """`expressions` are the insides of `{{ }}` tags, `statements` of `{% %}`."""
    result = TagCheck()
    loop_vars: set[str] = set()
    for statement in statements:
        for match in _FOR_LOOP.finditer(statement):
            loop_vars.update(v.strip() for v in match.group(1).split(","))
            source = match.group(2)
            if not discriminator.known(source) and source not in loop_vars:
                result.unknown.append(source)
            result.tags.append(source)
            result.loop_sources.append(source)
    for raw in expressions:
        expr = _MODIFIER.sub("", raw.strip())
        result.tags.append(expr)
        if not _VALID_EXPR.fullmatch(expr):
            result.invalid.append(expr)
            continue
        base = _BASE_NAME.match(expr).group(0)
        if base in loop_vars or base == "loop" or discriminator.known(base):
            result.known.append(expr)
        else:
            result.unknown.append(expr)
    # Stable, de-duplicated, in order of first appearance.
    for attr in ("tags", "known", "unknown", "invalid", "loop_sources"):
        seen: list[str] = []
        for item in getattr(result, attr):
            if item not in seen:
                seen.append(item)
        setattr(result, attr, seen)
    return result


# ── Mapping a template's variables to fields ──────────────────────────────
#
# A template written for another system names its variables its own way
# ({{Client_Name}}, {{MSA Date}}). Nii, 2026-10-16: when the file does not
# match, the template form lists every variable beside the fields it can be
# filled from, and the person maps each one. The map is kept on the template
# and applied at export (`engine.apply_tag_map`); the file stays as uploaded.

#: What a person reads for each key. A key not listed is spelled out from its
#: own name, underscores to spaces.
FIELD_LABELS = {
    "partner_id_name": "Sponsor name",
    "address": "Sponsor address",
    "city": "Sponsor city",
    "country": "Sponsor country",
    "date_of_msa": "MSA date",
    "study_number": "Study number",
    "study_title": "Study title",
    "order_number": "Sales order number",
    "number_of_change_orders": "Number of change orders",
    "current_date": "Today’s date",
    "study_value": "Study value",
    "str_change_order_value": "Change order value",
    "total_value": "Total value",
    "change_orders": "Change orders (list)",
    "Vehicle": "Vehicle (first reagent)",
    "solution_id": "Vehicle substance number",
    "reagent_expiration_date": "Vehicle expiration date",
    "test_substances": "Test substances (list)",
    "reagents": "Reagents (list)",
    "deviation_number": "Deviation number",
    "Study_Director_SD": "Study director",
    "SD_Acknowledgement_Date": "Study director acknowledgement date",
    "SD_Acknowledgement_Signature": "Study director acknowledgement signature",
    "Study_Days": "Study day(s)",
    "GLP_Subsection": "GLP subsection",
    "FDA_GLP_Subsection": "FDA GLP subsection",
    "SOP_Number": "SOP number",
    "SOP_Section_Number": "SOP section number",
    "SOP_Section_Title": "SOP section title",
}

_NUMBERED_LABELS = (
    (r"change_order_line_text([1-9])([1-9])", "Change order {}, line {} – description"),
    (r"change_order_price([1-9])([1-9])", "Change order {}, line {} – price"),
    (r"test_substance([1-9]\d*)", "Test substance {} – name"),
    (r"test_substance_batch([1-9]\d*)", "Test substance {} – batch"),
    (r"test_substance_exp_date([1-9]\d*)", "Test substance {} – expiration date"),
)

#: The numbered keys the panel offers: the first few of each family. A
#: template may use any number; the export fills whatever the record has.
NUMBERED_FIELDS = {
    CHANGE_ORDER: [
        f"change_order_{kind}{n}{i}"
        for n in (1, 2, 3)
        for i in (1, 2, 3)
        for kind in ("line_text", "price")
    ],
    FORMULATION_SHEET: [
        f"test_substance{kind}{n}"
        for n in (1, 2, 3)
        for kind in ("", "_batch", "_exp_date")
    ],
}


def field_label(key: str) -> str:
    if key in FIELD_LABELS:
        return FIELD_LABELS[key]
    for pattern, label in _NUMBERED_LABELS:
        match = re.fullmatch(pattern, key)
        if match:
            return label.format(*match.groups())
    words = key.replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def field_kind(spec: Discriminator, key: str) -> str:
    """text, rich (HTML), image (a signature), list (for a loop) or numbered."""
    if key in spec.list_keys:
        return "list"
    if key in spec.image_keys:
        return "image"
    if key in spec.html_keys:
        return "rich"
    if key not in spec.keys:
        return "numbered"
    return "text"


def mappable_fields(spec: Discriminator) -> list[tuple[str, str, str]]:
    """(key, label, kind) for every field a variable can be mapped to: the
    plain and list keys by label, then the numbered examples in order."""
    plain = sorted(spec.keys | spec.list_keys, key=lambda k: field_label(k).lower())
    numbered = NUMBERED_FIELDS.get(spec.code, [])
    return [(k, field_label(k), field_kind(spec, k)) for k in [*plain, *numbered]]


_STOPWORDS = {"a", "an", "of", "the"}


def _words(name: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).lower()
    return [w for w in re.findall(r"[a-z0-9]+", spaced) if w not in _STOPWORDS]


def suggest(spec: Discriminator, tag: str, *, loop_source: bool = False) -> str | None:
    """The one field `tag` is close enough to: the same letters and digits
    (`Study_number`, `StudyDays`, `Study_Day(s)`) or the same words in another
    order (`MSA Date` for `date_of_msa`). None when nothing, or more than
    one field, is that close."""
    candidates = (
        sorted(spec.list_keys)
        if loop_source
        else sorted(spec.keys) + NUMBERED_FIELDS.get(spec.code, [])
    )
    words = _words(tag)
    for same in (
        lambda key: "".join(_words(key)) == "".join(words),
        lambda key: sorted(_words(key)) == sorted(words),
    ):
        hits = [key for key in candidates if same(key)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None
    return None


@dataclass
class MapResult:
    #: The map to keep: {tag: key}, or {tag: ""} to print nothing.
    kept: dict[str, str] = field(default_factory=dict)
    #: Open tags with no mapping yet.
    unresolved: list[str] = field(default_factory=list)
    #: Mappings refused, in words.
    problems: list[str] = field(default_factory=list)


def resolve_map(spec: Discriminator, check: TagCheck, tag_map: dict) -> MapResult:
    """Hold `tag_map` against the file's open tags. Entries for tags the file
    no longer has are dropped, so a replaced file keeps only the mappings
    that still apply."""
    result = MapResult()
    for tag in check.open:
        if tag not in tag_map or tag_map[tag] is None:
            result.unresolved.append(tag)
            continue
        key = str(tag_map[tag])
        if key == "":
            result.kept[tag] = ""
        elif tag in check.loop_sources:
            if key in spec.list_keys:
                result.kept[tag] = key
            else:
                result.problems.append(
                    f"{tag} is looped over, so it needs a list, not {field_label(key)}."
                )
        elif key in spec.list_keys or not spec.known(key):
            result.problems.append(
                f"{tag} cannot be filled from {key!r}: it is not a field of the "
                f"{spec.label}."
            )
        else:
            result.kept[tag] = key
    return result
