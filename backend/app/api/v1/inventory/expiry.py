"""Batches about to expire, and who to tell (NAP-207).

Expiry has been recorded per batch since lots shipped, and flagged wherever a
batch appears — but only to somebody already looking at the screen. Stock does
not expire on the days people happen to open Batches & Serials, so this is
the
half that goes and finds them.

**Only batches with stock on them.** A batch that expired with nothing left on
the shelf is a historical record, not a problem, and an alert about it is noise
that teaches people to ignore the next one.

**Already expired is included, not skipped.** Something that went out of date
while nobody was looking is more urgent than something that will next week, and
dropping it from the list would make the alert quietly useless exactly when it
mattered. It is listed first and marked.

**One digest per company per day, not one email per batch.** Twelve separate
messages about twelve batches is how an alert becomes a filter rule.

**How far ahead to look is a per-category setting (NAP-208).** Reagents want
30 days; a box of gloves wants six months. A category that names no number
inherits its parent's, then the tenant's, then the built-in 30 — which is why
a tenant that never opens the setting behaves exactly as it did before.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from celery import shared_task
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.config import config
from core.db import SessionLocal

_log = logging.getLogger(__name__)

# The floor of the resolution chain: category → parent category → tenant
# setting → this. Somebody has to answer when nobody has decided, and a number
# nobody has tuned is more useful than a field nobody has filled in.
DEFAULT_HORIZON_DAYS = 30

# The widest horizon anybody may configure, matched by the API query params.
# Ten years is not a real warning window; it is the point past which somebody
# has typed into the wrong box.
MAX_HORIZON_DAYS = 3650


class ExpiringBatch:
    """One row of the digest. Deliberately not a Pydantic model — it never
    crosses the wire, and the endpoint builds its own response shape."""

    __slots__ = (
        "lot_id",
        "lot_name",
        "product_name",
        "expires_on",
        "quantity",
        # Which horizon put this row on the list. Carried through so the card
        # and the email can say *why* a batch is being flagged at 84 days out —
        # without it, a six-month category looks like a bug to anyone who
        # remembers the number being 30.
        "horizon_days",
    )

    def __init__(
        self,
        lot_id,
        lot_name,
        product_name,
        expires_on,
        quantity,
        horizon_days=DEFAULT_HORIZON_DAYS,
    ):
        self.lot_id = lot_id
        self.lot_name = lot_name
        self.product_name = product_name
        self.expires_on = expires_on
        self.quantity = quantity
        self.horizon_days = horizon_days

    @property
    def days_left(self) -> int:
        """Negative when it has already gone."""
        return (self.expires_on - date.today()).days

    @property
    def expired(self) -> bool:
        return self.days_left < 0


def tenant_horizon(db: Session, company_id: UUID) -> int:
    """The tenant's own default, or the built-in one.

    Reads the row rather than creating it. A scheduled task that writes a
    settings row as a side effect of looking at one is a task that quietly
    changes the database on every tenant it visits.
    """
    from .models import InventorySettings

    row = (
        db.query(InventorySettings.expiry_horizon_days)
        .filter(InventorySettings.company_id == company_id)
        .first()
    )
    if row is not None and row[0] is not None:
        return int(row[0])
    return DEFAULT_HORIZON_DAYS


def resolve_horizons(db: Session, company_id: UUID) -> dict[UUID, int]:
    """Every category's effective horizon: its own, or the nearest ancestor's.

    Resolved in Python over one query rather than in a recursive CTE. A tenant
    has tens of categories, not millions, so the whole tree costs one round
    trip and a linear walk — and the rule that matters (NULL means "ask my
    parent") stays legible to whoever reads this next, which a CTE would not.

    Results are memoised down each chain as it is walked, so a deep tree is
    still one pass over the categories rather than one pass per category.
    """
    from api.v1.products.models import ProductCategory

    default = tenant_horizon(db, company_id)

    tree: dict[UUID, tuple[UUID | None, int | None]] = {
        row[0]: (row[1], row[2])
        for row in db.query(
            ProductCategory.id,
            ProductCategory.parent_id,
            ProductCategory.expiry_horizon_days,
        ).filter(ProductCategory.company_id == company_id)
    }

    resolved: dict[UUID, int] = {}

    def walk(start: UUID) -> None:
        # Categories passed through on the way up, all of which inherit
        # whatever the walk lands on.
        inheritors: list[UUID] = []
        seen: set[UUID] = set()
        current: UUID | None = start
        value: int | None = None

        while current is not None and current in tree:
            if current in resolved:
                value = resolved[current]
                break
            # A parent chain that loops is corrupt data, not a reason to hang
            # the nightly digest. Treat it as nobody having decided.
            if current in seen:
                break
            seen.add(current)

            parent, own = tree[current]
            if own is not None:
                value = int(own)
                resolved[current] = value
                break
            inheritors.append(current)
            current = parent

        if value is None:
            value = default
        for category_id in inheritors:
            resolved[category_id] = value

    for category_id in tree:
        walk(category_id)

    return resolved


def find_expiring(
    db: Session, company_id: UUID, *, within_days: int | None = None
) -> list[ExpiringBatch]:
    """Batches with stock on hand that are nearing expiry, worst first.

    ``within_days`` is an **override**, not the normal path. Left as None —
    which is how the digest and the card call it — each batch is measured
    against its own product category's horizon (NAP-208), so reagents can warn
    at 30 days while gloves warn at 180 without either drowning the other.
    Passing a number applies it to every batch, which is what the endpoint's
    query parameter is for: answering "show me everything inside 90 days"
    regardless of how anything is configured.

    On-hand is summed across every internal location rather than read per
    shelf: the question is "do we still have any of this", and splitting it by
    shelf would report the same batch three times.
    """
    from api.v1.products.models import ProductTemplate, ProductVariant

    from .models import LocationUsage, StockLocation, StockLot, StockQuant

    today = date.today()
    horizons: dict[UUID, int] = {}
    if within_days is None:
        horizons = resolve_horizons(db, company_id)
        fallback = tenant_horizon(db, company_id)
        # One SQL cutoff at the widest horizon in play, then each row is kept
        # or dropped against its own. The alternative — a per-row cutoff in
        # SQL — buys nothing here, because nothing is limited in the query:
        # the digest sends every row and the card slices the list afterwards.
        widest = max([fallback, *horizons.values()]) if horizons else fallback
    else:
        fallback = within_days
        widest = within_days

    cutoff = today + timedelta(days=widest)

    on_hand = (
        db.query(
            StockQuant.lot_id.label("lot_id"),
            func.sum(StockQuant.quantity).label("qty"),
        )
        .join(StockLocation, StockLocation.id == StockQuant.location_id)
        .filter(
            StockQuant.company_id == company_id,
            StockQuant.lot_id.isnot(None),
            # Internal only. Stock sitting in a customer or supplier location is
            # not ours to worry about, and transit is on its way somewhere.
            StockLocation.usage == LocationUsage.internal,
        )
        .group_by(StockQuant.lot_id)
        .subquery()
    )

    rows = (
        db.query(
            StockLot.id,
            StockLot.name,
            ProductTemplate.name,
            StockLot.expiration_date,
            on_hand.c.qty,
            ProductTemplate.categ_id,
        )
        .join(on_hand, on_hand.c.lot_id == StockLot.id)
        .join(ProductVariant, ProductVariant.id == StockLot.product_id)
        .join(ProductTemplate, ProductTemplate.id == ProductVariant.product_tmpl_id)
        .filter(
            StockLot.company_id == company_id,
            StockLot.expiration_date.isnot(None),
            StockLot.expiration_date <= cutoff,
            # A quant can sit at zero after everything on it was shipped. That
            # is a batch with no stock, whatever the row says.
            on_hand.c.qty > 0,
        )
        .order_by(StockLot.expiration_date.asc(), StockLot.name.asc())
        .all()
    )

    # Ordering stays by absolute date, not by how close a batch is to its own
    # horizon. A person reading the list thinks in dates — "this one goes out
    # of date on Tuesday" — and sorting by a fraction would put a comfortable
    # reagent above a glove box that expires sooner.
    found: list[ExpiringBatch] = []
    for lot_id, lot_name, product_name, expires_on, qty, categ_id in rows:
        horizon = horizons.get(categ_id, fallback)
        if (expires_on - today).days > horizon:
            continue
        found.append(
            ExpiringBatch(
                lot_id=lot_id,
                lot_name=lot_name,
                product_name=product_name,
                expires_on=expires_on,
                quantity=Decimal(str(qty or 0)),
                horizon_days=horizon,
            )
        )
    return found


def _recipients(db: Session, company_id: UUID) -> list[str]:
    """Everyone who could act on it: the inventory role holders in this company.

    Not the person who received the goods — they may have left, and expiry is
    nobody's individual fault. The same fallback shape the facility alerts use.
    """
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    rows = (
        db.query(User.email)
        .join(UserGroup, UserGroup.user_id == User.id)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(
            SecurityGroup.app_name == "inventory",
            User.company_id == company_id,
            User.active.is_(True),
            User.email.isnot(None),
        )
        .distinct()
        .all()
    )
    return [r[0] for r in rows if r[0]]


def _fmt(value: Decimal) -> str:
    normalised = value.normalize()
    return f"{normalised:f}"


def digest_email(
    batches: list[ExpiringBatch], *, within_days: int | None = None
) -> str:
    """The message body. Expired first, because that is the part that is
    already costing money.

    ``within_days`` is only passed when one window was forced across every
    batch. On the normal path each batch was measured against its own product
    category's horizon, so the message says so and prints the number beside
    each row — otherwise a glove box flagged at 84 days reads as a bug to
    anyone who remembers the warning being 30.
    """
    expired = [b for b in batches if b.expired]
    soon = [b for b in batches if not b.expired]
    mixed = within_days is None

    def row(b: ExpiringBatch) -> str:
        if b.expired:
            when = f"expired {abs(b.days_left)} day(s) ago"
        else:
            when = f"in {b.days_left} day(s)"
            if mixed:
                when += f" · warns at {b.horizon_days}"
        return (
            f"<tr>"
            f"<td style='padding:6px 10px'>{b.product_name}</td>"
            f"<td style='padding:6px 10px;font-family:monospace'>{b.lot_name}</td>"
            f"<td style='padding:6px 10px;text-align:right'>{_fmt(b.quantity)}</td>"
            f"<td style='padding:6px 10px'>{b.expires_on:%d %b %Y} — {when}</td>"
            f"</tr>"
        )

    parts = [
        '<div style="font-family: sans-serif; max-width: 640px;">',
        f"<h2>{len(batches)} batch(es) need attention</h2>",
    ]
    if expired:
        parts.append(
            f"<p><strong>{len(expired)} already out of date</strong>, with stock "
            "still on the shelf.</p>"
            "<table style='border-collapse:collapse;width:100%'>"
            + "".join(row(b) for b in expired)
            + "</table>"
        )
    if soon:
        heading = (
            f"{len(soon)} nearing expiry, each against its own category's "
            "warning window."
            if mixed
            else f"{len(soon)} expiring within {within_days} days."
        )
        parts.append(
            f"<p>{heading}</p>"
            "<table style='border-collapse:collapse;width:100%'>"
            + "".join(row(b) for b in soon)
            + "</table>"
        )
    parts.append(
        "<p style='color:#666;font-size:13px'>Expiry never blocks a movement — "
        "quarantining, scrapping or shipping under concession is a decision for "
        "a person, not the system.</p></div>"
    )
    return "".join(parts)


@shared_task(name="inventory.send_expiry_digest")
def send_expiry_digest(
    within_days: int | None = None, company_ids: list | None = None
) -> dict:
    """One email per company, to everyone holding an inventory role.

    Companies with nothing expiring get no email at all. A daily "nothing to
    report" is the fastest way to train people to delete it unread, and then
    the one that matters goes with it.

    ``within_days`` stays None on the schedule: each tenant's categories decide
    their own windows. It is an argument at all so a one-off run can force a
    window — "send me everything inside 90 days" — without editing settings.
    """
    from tasks.email import send_email_task

    from api.v1.company.models import Company
    from core.email_settings import INVENTORY_EXPIRY

    db: Session = SessionLocal()
    sent = 0
    companies = 0
    try:
        query = db.query(Company.id)
        if company_ids is not None:
            query = query.filter(Company.id.in_(company_ids))
        for (company_id,) in query.all():
            batches = find_expiring(db, company_id, within_days=within_days)
            if not batches:
                continue
            companies += 1

            addresses = _recipients(db, company_id)
            if not addresses:
                # Worth saying out loud: the batches are expiring and nobody is
                # configured to hear about it.
                _log.warning(
                    "expiry digest: %s batch(es) for company %s and no inventory "
                    "role holders to send to",
                    len(batches),
                    company_id,
                )
                continue

            body = digest_email(batches, within_days=within_days)
            subject = f"{len(batches)} batch(es) expiring or expired"
            for address in addresses:
                send_email_task.delay(
                    address,
                    subject,
                    body,
                    category=INVENTORY_EXPIRY,
                    company_id=str(company_id),
                )
                sent += 1
    finally:
        db.close()

    return {"companies": companies, "emails": sent}


# The hour, on each company's own clock, the digest goes out.
DIGEST_LOCAL_HOUR = 7


def companies_due(rows, now: datetime) -> list:
    """The ids among ``rows`` ((company id, time zone name)) whose local hour
    is the digest hour at ``now``. A company with no time zone, or one Python
    doesn't know, follows the region's (``REGION_TIMEZONE``)."""
    due = []
    for company_id, tz_name in rows:
        try:
            zone = ZoneInfo(tz_name or config.REGION_TIMEZONE)
        except Exception:  # noqa: BLE001 — a bad stored name falls back
            zone = ZoneInfo(config.REGION_TIMEZONE)
        if now.astimezone(zone).hour == DIGEST_LOCAL_HOUR:
            due.append(company_id)
    return due


@shared_task(name="inventory.expiry_digest_tick")
def expiry_digest_tick(now: datetime | None = None) -> dict:
    """Beat runs this hourly; it sends each company's digest at 07:00 its own
    time.

    Many schools in different time zones can share one server (Phase 15), and
    a plain crontab reads its hour in UTC — 07:00 UTC is 10:00 in Nairobi and
    the middle of the night in the US. Checking each company's clock every
    hour also follows daylight saving. ``now`` is for tests.
    """
    from api.v1.company.models import Company

    now = now or datetime.now(UTC)
    db: Session = SessionLocal()
    try:
        rows = db.query(Company.id, Company.timezone).all()
    finally:
        db.close()
    due = companies_due(rows, now)
    if not due:
        return {
            "skipped": f"no company at {DIGEST_LOCAL_HOUR:02d}:00 at {now:%H:%M} UTC"
        }
    return send_expiry_digest(company_ids=due)
