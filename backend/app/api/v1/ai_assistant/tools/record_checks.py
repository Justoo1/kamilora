"""Pre-sign checks: what a reviewer would flag on a record before signing it.

Deterministic rules over the record exactly as the user's own GET returned
it — no model judgement. ``get_record(..., check=true)`` attaches the
findings; the model explains them and may add its own observations, which
the prompt makes it label as suggestions. Nothing here says a record is
ready to sign: the signer decides (CB-29).

The rules mirror the platform's QA rules (root CLAUDE.md, CB-01…CB-03):

- **Required field empty** — a field the record type's create form requires,
  present on the record but blank.
- **Narrative empty** — a field whose name says it carries the reasoning a
  signature vouches for (root cause, impact, corrective action, conclusion…),
  present but blank.
- **End before start** (CB-01) — date pairs found by name (start/end,
  from/to, check-in/check-out, received/expiry…).
- **Future "happened" date** (CB-02) — received, occurred, completed,
  performed… dated after today in the company's time zone.
- **Past due while open** (CB-03) — a due/target date in the past on a record
  whose state is not closed.

A key the route does not return is unknown, never "empty".
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .catalog import AutoEntity, get_catalog

_NARRATIVE = re.compile(
    r"(root_?cause|impact|corrective|preventive|conclusion|justification|"
    r"investigation|assessment|rationale|effectiveness|disposition|summary)"
)
_HAPPENED = re.compile(
    r"(received|occurred|occurrence|completed|performed|implemented|"
    r"calibrated|opened|discovered|detected|reported|observed)(_date|_on|_at)?$"
)
_DUE = re.compile(r"(^|_)(due|target|deadline)(_date|_on)?$|_due_(date|on)$")
# Start → end name pairs; matched as name fragments.
_PAIRS = (
    ("start", "end"),
    ("from", "to"),
    ("begin", "end"),
    ("checkin", "checkout"),
    ("check_in", "check_out"),
    ("received", "expiry"),
    ("received", "expiration"),
    ("effective", "expiry"),
    ("opened", "closed"),
    ("open", "close"),
)
_CLOSED_STATES = {
    "archived",
    "cancel",
    "cancelled",
    "canceled",
    "closed",
    "completed",
    "disposed",
    "done",
    "resolved",
    "verified",
}
MAX_FINDINGS = 25


@dataclass(frozen=True)
class Finding:
    rule: str
    field: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"rule": self.rule, "field": self.field, "message": self.message}


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str | list | dict) and not value)


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _label(field: str) -> str:
    text = field.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _required_fields(entity: AutoEntity) -> tuple[str, ...]:
    """Required body fields of the record type's create route, exposed or
    withheld (a read-only module still has a create form)."""
    op = entity.operations.get("create")
    if op is None:
        module = get_catalog().modules.get(entity.module)
        for withheld in module.withheld if module else ():
            if (
                withheld.operation.entity == entity.entity
                and withheld.operation.kind == "create"
            ):
                op = withheld.operation
                break
    return op.required_fields if op is not None else ()


def _state(record: dict[str, Any]) -> str | None:
    for key in ("state", "status"):
        value = record.get(key)
        if isinstance(value, str):
            return value.lower()
        if isinstance(value, dict) and isinstance(value.get("name"), str):
            return value["name"].lower()
    return None


def check_record(
    record: dict[str, Any], entity: AutoEntity, today: date
) -> list[Finding]:
    findings: list[Finding] = []

    for field in _required_fields(entity):
        if field in record and _blank(record[field]):
            findings.append(
                Finding(
                    "required_empty", field, f"{_label(field)} is required but empty."
                )
            )

    for field, value in record.items():
        if (
            _NARRATIVE.search(field)
            and not field.endswith(("_id", "_ids"))
            and (value is None or isinstance(value, str))
            and _blank(value)
        ):
            findings.append(
                Finding(
                    "narrative_empty",
                    field,
                    f"{_label(field)} is empty — the signature vouches for it.",
                )
            )

    for field, value in record.items():
        for start_word, end_word in _PAIRS:
            if start_word not in field:
                continue
            other = field.replace(start_word, end_word, 1)
            if other == field or other not in record:
                continue
            start, end = _as_date(value), _as_date(record[other])
            if start and end and end < start:
                findings.append(
                    Finding(
                        "end_before_start",
                        other,
                        f"{_label(other)} ({end}) is before {_label(field)} ({start}).",
                    )
                )

    for field, value in record.items():
        when = _as_date(value) if _HAPPENED.search(field) else None
        if when and when > today:
            findings.append(
                Finding(
                    "future_happened",
                    field,
                    f"{_label(field)} ({when}) is in the future — it records "
                    "something that already happened.",
                )
            )

    state = _state(record)
    if state not in _CLOSED_STATES:
        for field, value in record.items():
            when = _as_date(value) if _DUE.search(field) else None
            if when and when < today:
                findings.append(
                    Finding(
                        "past_due",
                        field,
                        f"{_label(field)} ({when}) has passed and the record is "
                        f"still {state or 'open'}.",
                    )
                )

    unique: dict[tuple[str, str], Finding] = {}
    for finding in findings:
        unique.setdefault((finding.rule, finding.field), finding)
    return list(unique.values())[:MAX_FINDINGS]
