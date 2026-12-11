"""Field-change entries Chatter's automatic tracking can't write well.

Chatter's ``__chatter_track__`` listener records an enum by its stored code
(``in_progress``, ``five_whys``) and a rich-text field as raw HTML — QA found
both in the audit trail (DEV-BUG-12, CB-17/CB-24). Those columns are left out
of the models' ``__chatter_track__`` and logged here instead, through the same
``record_field_tracking`` call the listener uses, so they render as the same
kind of "field: old → new" entry, but with labels and readable text.

Usage, around the write::

    before = audit.snapshot(deviation, DEVIATION_LABELLED_FIELDS)
    ...apply changes...
    audit.record_changes(db, obj=deviation, res_model=ENTITY_TYPE,
                         before=before, fields=DEVIATION_LABELLED_FIELDS)
"""

from __future__ import annotations

import re
from enum import Enum
from html.parser import HTMLParser
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.chatter.services import record_field_tracking
from core.context import current_actor_id

from ..domain.labels import label

#: Deviation columns logged here rather than by ``__chatter_track__``:
#: column → label. ``description``/``directive``/``impact_note`` are rich text.
DEVIATION_LABELLED_FIELDS: dict[str, str] = {
    "description": "Description",
    "severity": "Severity",
    "disposition_outcome": "Disposition",
    "classification": "Classification",
    "secondary_classification": "Secondary Classification",
    "functional_area": "Functional Area",
    "department_impacted": "Department Impacted",
    "directive": "Directive Deviated From",
    "impact_note": "Impact Assessment",
}

CAPA_LABELLED_FIELDS: dict[str, str] = {
    "capa_type": "CAPA Type",
    "priority": "Priority",
    "root_cause_method": "Root Cause Method",
}

_RICH_TEXT_FIELDS = frozenset({"description", "directive", "impact_note"})


class _TextExtractor(HTMLParser):
    _BLOCKS = frozenset({"p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: str | None) -> str | None:
    """Readable text of a rich-text value for an audit line — the text the
    user typed, not its markup."""
    if not value:
        return None
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    text = re.sub(r"\n\s*\n+", "\n", "".join(parser.parts)).strip()
    return text or None


def _display(field: str, value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Enum):
        return label(value)
    if field in _RICH_TEXT_FIELDS:
        return html_to_text(value)
    return str(value)


def snapshot(obj: Any, fields: dict[str, str]) -> dict[str, Any]:
    return {name: getattr(obj, name) for name in fields}


def record_changes(
    db: Session,
    *,
    obj: Any,
    res_model: str,
    before: dict[str, Any],
    fields: dict[str, str],
    actor_id: UUID | None = None,
) -> None:
    """Post one tracking entry for every column in ``fields`` that changed
    since ``before``. Flushes nothing; the caller commits."""
    changes = []
    for name, field_label in fields.items():
        old, new = before.get(name), getattr(obj, name)
        old_display, new_display = _display(name, old), _display(name, new)
        if old_display == new_display:
            continue
        changes.append(
            {
                "field_name": name,
                "field_label": field_label,
                "old_value": old_display,
                "new_value": new_display,
                "field_type": "text" if name in _RICH_TEXT_FIELDS else "selection",
            }
        )
    if not changes:
        return
    record_field_tracking(
        db,
        res_model=res_model,
        res_id=obj.id,
        company_id=obj.company_id,
        changes=changes,
        actor_id=actor_id if actor_id is not None else current_actor_id.get(),
    )
