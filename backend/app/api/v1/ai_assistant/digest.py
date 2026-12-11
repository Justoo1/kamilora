"""The daily digest: what needs this user's attention today, across modules.

Deterministic on purpose — counts, not prose. Every number comes from a
module's OWN list route, called in-process as the user with that module's
existing filters (``overdue_only``, ``expiring_before``…), exactly as the
auto catalog's ``list_records`` does. So a user only ever sees counts for
registers they can open, scoped to their company, with the module's own
meaning of "overdue". A module that is not mounted in this region, or a
check the user cannot read, is simply skipped; a check that fails is logged
and skipped, never fatal to the digest.

Adding a check is one ``DigestCheck`` below — the filter must already exist
on the module's list route (``make ai-catalog m=<module>`` shows them). The
two checks that are not a register — the user's own Chatter activities and
their pending AI approvals — are built in ``build_digest``.

Shown in the assistant (``GET /ai_assistant/digest``) and, for users who
switch it on, emailed each morning in the company's time zone
(``tasks.send_daily_digests``).
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from core.loggers import logger

from .tool_context import ToolContext


@dataclass(frozen=True)
class DigestCheck:
    key: str
    module: str
    entity: str
    # Shown beside the count: "Overdue deviations  3".
    label: str
    # (company-local today, the user) -> the list route's filter values.
    filters: Callable[[date, ToolContext], dict[str, Any]]
    link: str
    # What the "Ask" button sends to the assistant.
    ask: str


CHECKS: tuple[DigestCheck, ...] = (
    DigestCheck(
        key="overdue_deviations",
        module="deviation_tracker",
        entity="deviations",
        label="Overdue deviations",
        filters=lambda today, ctx: {"overdue_only": True},
        link="/deviation_tracker/deviations",
        ask="Which deviations are overdue, and who owns them?",
    ),
    DigestCheck(
        key="overdue_vet_cases",
        module="veterinary",
        entity="cases",
        label="Overdue veterinary cases",
        filters=lambda today, ctx: {"overdue": True},
        link="/veterinary/cases",
        ask="Which veterinary cases are overdue?",
    ),
    DigestCheck(
        key="open_alarms",
        module="environmental",
        entity="alarms",
        label="Open environmental alarms",
        filters=lambda today, ctx: {"open_only": True},
        link="/environmental/alarms",
        ask="Which environmental alarms are still open?",
    ),
    DigestCheck(
        key="animals_due",
        module="test_management",
        entity="test_systems",
        label="Animals with a vaccination or physical due within 7 days",
        filters=lambda today, ctx: {"due_within_days": 7, "alive_only": True},
        link="/tests/due",
        ask="Which animals have a vaccination or physical due this week?",
    ),
    DigestCheck(
        key="calibration_due",
        module="maintenance",
        entity="equipment",
        label="Equipment due for calibration within 14 days",
        filters=lambda today, ctx: {
            "calibration_due_before": (today + timedelta(days=14)).isoformat()
        },
        link="/maintenance/equipment",
        ask="Which equipment is due for calibration in the next two weeks?",
    ),
    DigestCheck(
        key="substances_expiring",
        module="substance_tracker",
        entity="substances",
        label="Substances expiring within 30 days",
        filters=lambda today, ctx: {
            "expiring_before": (today + timedelta(days=30)).isoformat(),
            "disposed": False,
        },
        link="/substance-tracker/substances",
        ask="Which substances expire in the next 30 days?",
    ),
    DigestCheck(
        key="lots_expiring",
        module="inventory",
        entity="lots",
        label="Stock lots expiring within 30 days",
        filters=lambda today, ctx: {"expiring_only": True, "expiring_within_days": 30},
        link="/inventory/lots",
        ask="Which stock lots expire in the next 30 days?",
    ),
    DigestCheck(
        key="my_sops_review_overdue",
        module="sop_tracker",
        entity="documents",
        label="Your SOPs overdue for their two-year review",
        filters=lambda today, ctx: {
            "owner_id": str(ctx.user_id),
            "review_status": "overdue",
            "active": True,
        },
        link="/sop-tracker/documents",
        ask="Which of my SOPs are overdue for review?",
    ),
    DigestCheck(
        key="my_sops_review_due",
        module="sop_tracker",
        entity="documents",
        label="Your SOPs due for review within 3 months",
        filters=lambda today, ctx: {
            "owner_id": str(ctx.user_id),
            "review_status": "due_soon",
            "active": True,
        },
        link="/sop-tracker/documents",
        ask="Which of my SOPs come due for review in the next 3 months?",
    ),
    DigestCheck(
        key="vet_cases_waiting_on_me",
        module="veterinary",
        entity="cases",
        label="Veterinary cases assigned to you, not yet started",
        filters=lambda today, ctx: {"assigned_to": "me", "state": "submitted"},
        link="/veterinary/cases",
        ask="Which veterinary cases assigned to me haven't been started?",
    ),
    DigestCheck(
        key="my_maintenance_requests",
        module="maintenance",
        entity="requests",
        label="Your open maintenance requests",
        filters=lambda today, ctx: {"mine": True, "to_do": True},
        link="/maintenance/requests",
        ask="What's the status of my open maintenance requests?",
    ),
)


@dataclass(frozen=True)
class DigestItem:
    key: str
    label: str
    count: int
    link: str | None
    ask: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "count": self.count,
            "link": self.link,
            "ask": self.ask,
        }


def _count(
    db: Session, ctx: ToolContext, check: DigestCheck, today: date
) -> int | None:
    """The check's total for this user, or None when it does not apply to
    them (module absent here, no read grant) or could not be read."""
    from .tools import auto
    from .tools.catalog import get_catalog

    module = get_catalog().modules.get(check.module)
    entity = module.entities.get(check.entity) if module else None
    op = entity.operations.get("list") if entity else None
    if op is None or not auto.can(ctx, op.permission):
        return None
    try:
        query = auto.build_query(op, check.filters(today, ctx), 1)
        rows, total = auto.run_list(db, ctx, op, query, 1)
    except Exception:  # noqa: BLE001 — one broken check must not sink the digest
        db.rollback()
        logger.exception("ai_assistant: digest check %s failed", check.key)
        return None
    return total if total is not None else len(rows)


def _activities(db: Session, ctx: ToolContext) -> list[DigestItem]:
    """The user's own Chatter activities that are overdue or due today."""
    from .inprocess import call_route
    from .tool_context import ToolPermissionError, check_tool_permission

    try:
        rows = call_route(
            db,
            ctx,
            "GET",
            "/chatter/activities",
            params={"state": ["overdue", "today"]},
        )
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("ai_assistant: digest activities failed")
        return []
    states = [r.get("state") for r in rows if isinstance(r, dict)]
    try:
        check_tool_permission(ctx, "crm", ["read"])
        link: str | None = "/crm/activities"
    except ToolPermissionError:
        link = None  # the activity list lives in CRM; the record links still work
    items = []
    for state, label in (
        ("overdue", "Your overdue activities"),
        ("today", "Your activities due today"),
    ):
        count = states.count(state)
        if count:
            items.append(
                DigestItem(
                    key=f"activities_{state}",
                    label=label,
                    count=count,
                    link=link,
                    ask=None,
                )
            )
    return items


def _sop_readings(db: Session, ctx: ToolContext) -> list[DigestItem]:
    """The user's own SOP readings still to do: never read, or revised since
    they read it. Read through SOP Tracker's own "my readings" route; a user
    without SOP Tracker simply gets none (the route refuses)."""
    from .inprocess import RouteCallError, call_route

    items = []
    for status, label in (
        ("unread", "SOPs you still need to read"),
        ("updated", "Revised SOPs you need to read again"),
    ):
        try:
            page = call_route(
                db,
                ctx,
                "GET",
                "/sop_tracker/readings/me/",
                params={"read_status": status, "active": "true", "size": 1},
            )
        except RouteCallError:
            return []
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("ai_assistant: digest SOP readings failed")
            return []
        total = page.get("total") if isinstance(page, dict) else None
        if total:
            items.append(
                DigestItem(
                    key=f"sop_readings_{status}",
                    label=label,
                    count=total,
                    link="/sop-tracker/readings",
                    ask=None,
                )
            )
    return items


def _pending_approvals(db: Session, ctx: ToolContext) -> list[DigestItem]:
    from .models import AIPendingAction, PendingActionStatus

    count = (
        db.query(AIPendingAction)
        .filter(
            AIPendingAction.user_id == ctx.user_id,
            AIPendingAction.company_id == ctx.company_id,
            AIPendingAction.status == PendingActionStatus.pending,
        )
        .count()
    )
    if not count:
        return []
    return [
        DigestItem(
            key="ai_approvals",
            label="Assistant actions waiting for your approval",
            count=count,
            link="/ai-assistant",
            ask=None,
        )
    ]


def build_digest(db: Session, ctx: ToolContext, today: date) -> list[DigestItem]:
    """Everything with a non-zero count, in a stable order: the user's own
    work first, then the registers."""
    items = _activities(db, ctx) + _sop_readings(db, ctx) + _pending_approvals(db, ctx)
    for check in CHECKS:
        count = _count(db, ctx, check, today)
        if count:
            items.append(
                DigestItem(
                    key=check.key,
                    label=check.label,
                    count=count,
                    link=check.link,
                    ask=check.ask,
                )
            )
    return items
