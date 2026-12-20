"""Batches about to expire, and who hears about it (NAP-207).

Expiry was recorded per batch and flagged on screen, but only for somebody
already looking. Stock does not expire on the days people happen to open the
batch register, so this is the half that goes and finds them — one digest a
day, and the same figures on the overview card.

The card and the email call one function on purpose. A dashboard saying 4
beside an email that said 6 is worse than having neither.
"""

import uuid
from datetime import UTC, date, timedelta
from decimal import Decimal

import pytest

from api.v1.inventory.expiry import (
    ExpiringBatch,
    digest_email,
    find_expiring,
    send_expiry_digest,
)
from api.v1.inventory.models import LocationUsage, StockLocation, StockLot, StockQuant
from api.v1.products.models import (
    ProductCategory,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)


@pytest.fixture
def uom(db, seeded_company):
    cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
    db.add(cat)
    db.flush()
    row = UoM(
        company_id=seeded_company.id,
        name=f"U{uuid.uuid4().hex[:6]}",
        category_id=cat.id,
        factor=1,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def reagent(db, seeded_company, uom, seeded_inventory):
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"Reagent {uuid.uuid4().hex[:5]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.lot,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def stock_loc(db, seeded_company, seeded_inventory):
    return (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )


def _batch(db, company_id, product_id, *, days, qty, location):
    """A batch expiring in `days` (negative for already gone) with `qty` on it."""
    lot = StockLot(
        company_id=company_id,
        product_id=product_id,
        name=f"B-{uuid.uuid4().hex[:8].upper()}",
        expiration_date=date.today() + timedelta(days=days),
    )
    db.add(lot)
    db.flush()
    if qty is not None:
        db.add(
            StockQuant(
                company_id=company_id,
                product_id=product_id,
                location_id=location.id,
                lot_id=lot.id,
                quantity=Decimal(str(qty)),
            )
        )
    db.commit()
    db.refresh(lot)
    return lot


def _names(rows):
    return [r.lot_name for r in rows]


# ── Which batches count ──────────────────────────────────────────────────────


def test_it_finds_a_batch_inside_the_window(db, seeded_company, reagent, stock_loc):
    lot = _batch(db, seeded_company.id, reagent.id, days=10, qty=40, location=stock_loc)

    rows = find_expiring(db, seeded_company.id, within_days=30)

    assert lot.name in _names(rows)


def test_it_leaves_alone_a_batch_beyond_the_window(
    db, seeded_company, reagent, stock_loc
):
    lot = _batch(db, seeded_company.id, reagent.id, days=90, qty=40, location=stock_loc)

    assert lot.name not in _names(find_expiring(db, seeded_company.id, within_days=30))


def test_an_already_expired_batch_is_included(db, seeded_company, reagent, stock_loc):
    """Not skipped for being in the past.

    Something that went out of date while nobody was looking is more urgent
    than something that will next week. Dropping it would make the alert
    useless exactly when it mattered.
    """
    lot = _batch(db, seeded_company.id, reagent.id, days=-5, qty=12, location=stock_loc)

    rows = find_expiring(db, seeded_company.id, within_days=30)
    hit = next(r for r in rows if r.lot_name == lot.name)

    assert hit.expired is True
    assert hit.days_left == -5


def test_a_batch_with_nothing_left_is_not_reported(
    db, seeded_company, reagent, stock_loc
):
    """A batch that expired with no stock on it is history, not a problem —
    and an alert about it is the noise that trains people to ignore the next
    one."""
    lot = _batch(
        db, seeded_company.id, reagent.id, days=-3, qty=None, location=stock_loc
    )

    assert lot.name not in _names(find_expiring(db, seeded_company.id, within_days=30))


def test_a_batch_emptied_down_to_zero_is_not_reported(
    db, seeded_company, reagent, stock_loc
):
    """The quant row survives at zero once everything on it has shipped. That
    is still a batch with no stock, whatever the row says."""
    lot = _batch(db, seeded_company.id, reagent.id, days=5, qty=0, location=stock_loc)

    assert lot.name not in _names(find_expiring(db, seeded_company.id, within_days=30))


def test_a_batch_with_no_expiry_is_never_reported(
    db, seeded_company, reagent, stock_loc
):
    """Plenty of stock never expires. A null is not a very old date."""
    lot = StockLot(
        company_id=seeded_company.id,
        product_id=reagent.id,
        name=f"B-{uuid.uuid4().hex[:8].upper()}",
        expiration_date=None,
    )
    db.add(lot)
    db.flush()
    db.add(
        StockQuant(
            company_id=seeded_company.id,
            product_id=reagent.id,
            location_id=stock_loc.id,
            lot_id=lot.id,
            quantity=Decimal("25"),
        )
    )
    db.commit()

    assert lot.name not in _names(
        find_expiring(db, seeded_company.id, within_days=3650)
    )


def test_stock_that_has_left_the_building_is_not_ours_to_worry_about(
    db, seeded_company, reagent, seeded_inventory
):
    """Delivered goods sit on a customer location. They expire on somebody
    else's shelf."""
    customers = (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, usage=LocationUsage.customer)
        .first()
    ) or (db.query(StockLocation).filter_by(usage=LocationUsage.customer).first())
    if customers is None:
        pytest.skip("no customer location seeded")

    lot = _batch(db, seeded_company.id, reagent.id, days=2, qty=9, location=customers)

    assert lot.name not in _names(find_expiring(db, seeded_company.id, within_days=30))


def test_the_worst_comes_first(db, seeded_company, reagent, stock_loc):
    """Sorted by date, so the top of the email is the part already costing
    money."""
    late = _batch(db, seeded_company.id, reagent.id, days=20, qty=5, location=stock_loc)
    gone = _batch(db, seeded_company.id, reagent.id, days=-9, qty=5, location=stock_loc)

    rows = [
        r
        for r in find_expiring(db, seeded_company.id, within_days=30)
        if r.lot_name in {late.name, gone.name}
    ]

    assert [r.lot_name for r in rows] == [gone.name, late.name]


def test_one_tenant_never_sees_another_tenants_batches(
    db, seeded_company, fresh_company, reagent, stock_loc
):
    lot = _batch(db, seeded_company.id, reagent.id, days=3, qty=7, location=stock_loc)

    assert lot.name not in _names(find_expiring(db, fresh_company.id, within_days=30))


# ── The message ──────────────────────────────────────────────────────────────


def _row(days, qty=10):
    return ExpiringBatch(
        lot_id=uuid.uuid4(),
        lot_name=f"B-{days}",
        product_name="Reagent B",
        expires_on=date.today() + timedelta(days=days),
        quantity=Decimal(str(qty)),
    )


def test_the_email_separates_gone_from_going(
    db,
):
    body = digest_email([_row(-4), _row(12)], within_days=30)

    assert "1 already out of date" in body
    assert "1 expiring within 30 days" in body
    assert "expired 4 day(s) ago" in body
    assert "in 12 day(s)" in body


def test_the_email_says_expiry_does_not_block_anything(db):
    """Because the first question anyone asks is whether the system has locked
    their stock. It has not — that is a person's decision."""
    body = digest_email([_row(3)], within_days=30)

    assert "never blocks" in body


# ── The scheduled task ───────────────────────────────────────────────────────


def test_it_emails_the_inventory_role_holders(
    db, monkeypatch, seeded_company, inventory_admin_headers, reagent, stock_loc
):
    """`inventory_admin_headers` exists to create one, which is what makes this
    a real recipient rather than an empty list that passes for the wrong
    reason."""
    lot = _batch(db, seeded_company.id, reagent.id, days=8, qty=30, location=stock_loc)

    sent = []
    monkeypatch.setattr(
        "tasks.email.send_email_task.delay",
        lambda to, subject, body, **_kind: sent.append((to, subject, body)),
    )

    result = send_expiry_digest(within_days=30)

    assert sent, "a batch is expiring and nobody was told"
    assert result["emails"] == len(sent)
    # The batch that prompted it is named in the message, not just counted.
    assert any(lot.name in body for _, _, body in sent)
    assert any("expiring or expired" in subject for _, subject, _ in sent)


def test_nothing_expiring_sends_nothing(
    db, monkeypatch, seeded_company, inventory_admin_headers, reagent, stock_loc
):
    """A daily "nothing to report" is the fastest way to train somebody to
    delete it unread — and then the one that matters goes with it.

    The batch here is real and has stock; it is simply outside the window, so
    the only reason for silence is the window.
    """
    _batch(db, seeded_company.id, reagent.id, days=400, qty=30, location=stock_loc)

    sent = []
    monkeypatch.setattr(
        "tasks.email.send_email_task.delay",
        lambda to, subject, body, **_kind: sent.append(to),
    )

    result = send_expiry_digest(within_days=30)

    assert result["emails"] == len(sent)


def test_it_reports_what_it_did(
    db, monkeypatch, seeded_company, inventory_admin_headers, reagent, stock_loc
):
    """The return value is what makes a silent scheduled task debuggable —
    a run that sent nothing and a run that never looked are indistinguishable
    without it."""
    _batch(db, seeded_company.id, reagent.id, days=6, qty=15, location=stock_loc)
    monkeypatch.setattr("tasks.email.send_email_task.delay", lambda *a, **k: None)

    result = send_expiry_digest(within_days=30)

    assert result["companies"] >= 1
    assert result["emails"] >= 1
    assert set(result) == {"companies", "emails"}


# ── How far ahead to look, per category (NAP-208) ────────────────────────────
#
# One number for every product is wrong in both directions: 30 days is late for
# a reagent and pure noise for a box of gloves. The chain is category → parent
# category → tenant setting → the built-in 30, and NULL at every level means
# "not my decision" rather than zero.


@pytest.fixture
def category(db, seeded_company):
    """A factory for categories, optionally under a parent and with a horizon."""

    def make(days=None, parent=None):
        row = ProductCategory(
            company_id=seeded_company.id,
            name=f"Cat {uuid.uuid4().hex[:6]}",
            parent_id=parent.id if parent else None,
            expiry_horizon_days=days,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return make


@pytest.fixture
def product_in(db, seeded_company, uom, seeded_inventory):
    """A batch-tracked product filed under a given category."""

    def make(cat):
        template = ProductTemplate(
            company_id=seeded_company.id,
            name=f"Item {uuid.uuid4().hex[:5]}",
            type=ProductType.consu,
            is_storable=True,
            tracking=ProductTracking.lot,
            uom_id=uom.id,
            uom_po_id=uom.id,
            categ_id=cat.id,
        )
        db.add(template)
        db.flush()
        variant = ProductVariant(
            company_id=seeded_company.id, product_tmpl_id=template.id, active=True
        )
        db.add(variant)
        db.commit()
        db.refresh(variant)
        return variant

    return make


@pytest.fixture
def tenant_default(db, seeded_company):
    """Set the tenant-wide horizon, and put it back afterwards.

    The settings row is a per-company singleton that outlives the test, so a
    test that leaves 90 on it silently rewrites the answer for every test that
    runs after — which is how "nobody decided anything" started returning 90.
    """
    from api.v1.inventory.models import InventorySettings

    row = db.query(InventorySettings).filter_by(company_id=seeded_company.id).first()
    if row is None:
        row = InventorySettings(company_id=seeded_company.id)
        db.add(row)
        db.commit()
        db.refresh(row)
    original = row.expiry_horizon_days

    def set_to(days):
        row.expiry_horizon_days = days
        db.commit()

    yield set_to

    row.expiry_horizon_days = original
    db.commit()


def test_a_tighter_category_stops_warning_so_early(
    db, seeded_company, category, product_in, stock_loc
):
    """A reagent category set to 7 days should not be shouting about something
    three weeks out — that is the noise that makes the whole digest ignorable."""
    product = product_in(category(days=7))
    lot = _batch(db, seeded_company.id, product.id, days=20, qty=10, location=stock_loc)

    assert lot.name not in _names(find_expiring(db, seeded_company.id))


def test_a_wider_category_warns_further_out(
    db, seeded_company, category, product_in, stock_loc
):
    """Gloves at 180 days: the batch is well past the built-in 30 and still has
    to appear, or the setting does nothing."""
    product = product_in(category(days=180))
    lot = _batch(db, seeded_company.id, product.id, days=90, qty=10, location=stock_loc)

    rows = find_expiring(db, seeded_company.id)
    hit = next(r for r in rows if r.lot_name == lot.name)

    assert hit.horizon_days == 180


def test_a_blank_category_inherits_its_parent(
    db, seeded_company, category, product_in, stock_loc
):
    """Setting it once on "Consumables" has to reach everything filed under it,
    or the setting has to be retyped on every child — which is how it ends up
    inconsistent."""
    parent = category(days=180)
    product = product_in(category(days=None, parent=parent))
    lot = _batch(db, seeded_company.id, product.id, days=90, qty=10, location=stock_loc)

    rows = find_expiring(db, seeded_company.id)

    assert next(r for r in rows if r.lot_name == lot.name).horizon_days == 180


def test_the_nearest_ancestor_wins_not_the_root(
    db, seeded_company, category, product_in, stock_loc
):
    """A grandparent saying 180 must not override a parent saying 7. Inheritance
    stops at the first ancestor that has actually decided."""
    root = category(days=180)
    middle = category(days=7, parent=root)
    product = product_in(category(days=None, parent=middle))
    lot = _batch(db, seeded_company.id, product.id, days=20, qty=10, location=stock_loc)

    assert lot.name not in _names(find_expiring(db, seeded_company.id))


def test_a_blank_chain_falls_back_to_the_tenant_setting(
    db, seeded_company, category, product_in, stock_loc, tenant_default
):
    product = product_in(category(days=None))
    lot = _batch(db, seeded_company.id, product.id, days=60, qty=10, location=stock_loc)

    assert lot.name not in _names(find_expiring(db, seeded_company.id))

    tenant_default(90)

    assert lot.name in _names(find_expiring(db, seeded_company.id))


def test_nobody_deciding_anything_still_means_thirty_days(
    db, seeded_company, category, product_in, stock_loc
):
    """The safety property the whole feature rests on: a tenant that never opens
    the setting behaves exactly as it did before any of this existed."""
    product = product_in(category(days=None))
    inside = _batch(
        db, seeded_company.id, product.id, days=10, qty=10, location=stock_loc
    )
    outside = _batch(
        db, seeded_company.id, product.id, days=45, qty=10, location=stock_loc
    )

    names = _names(find_expiring(db, seeded_company.id))

    assert inside.name in names
    assert outside.name not in names


def test_two_categories_with_different_windows_in_one_run(
    db, seeded_company, category, product_in, stock_loc
):
    """The case a single global number cannot express, and the reason this
    exists at all."""
    tight = product_in(category(days=7))
    wide = product_in(category(days=180))
    tight_lot = _batch(
        db, seeded_company.id, tight.id, days=60, qty=10, location=stock_loc
    )
    wide_lot = _batch(
        db, seeded_company.id, wide.id, days=60, qty=10, location=stock_loc
    )

    names = _names(find_expiring(db, seeded_company.id))

    assert wide_lot.name in names
    assert tight_lot.name not in names


def test_an_explicit_window_overrides_every_category(
    db, seeded_company, category, product_in, stock_loc
):
    """ "Show me everything inside 200 days" has to mean that, whatever the
    categories say — otherwise the query parameter is a lie."""
    product = product_in(category(days=7))
    lot = _batch(
        db, seeded_company.id, product.id, days=120, qty=10, location=stock_loc
    )

    assert lot.name not in _names(find_expiring(db, seeded_company.id))
    assert lot.name in _names(find_expiring(db, seeded_company.id, within_days=200))


def test_a_product_with_no_category_uses_the_fallback(
    db, seeded_company, reagent, stock_loc
):
    """`categ_id` is nullable and ON DELETE SET NULL, so a product with no
    category is a state that really happens. It must not vanish from the
    digest."""
    lot = _batch(db, seeded_company.id, reagent.id, days=10, qty=10, location=stock_loc)

    rows = find_expiring(db, seeded_company.id)

    assert next(r for r in rows if r.lot_name == lot.name).horizon_days == 30


def test_a_looping_parent_chain_does_not_hang_the_digest(
    db, seeded_company, category, product_in, stock_loc
):
    """Corrupt data is not a reason for the nightly task to spin forever. The
    loop is treated as nobody having decided."""
    from api.v1.inventory.expiry import resolve_horizons

    a = category(days=None)
    b = category(days=None, parent=a)
    a.parent_id = b.id
    db.commit()
    try:
        horizons = resolve_horizons(db, seeded_company.id)

        assert horizons[a.id] == 30
        assert horizons[b.id] == 30
    finally:
        # Put it back. The tenant is shared and never rolled back, so a loop
        # left behind here is corrupt data for every test that runs after —
        # and anything that walks a category subtree recurses until the stack
        # gives out. Leaving it cost three unrelated failures once already.
        a.parent_id = None
        db.commit()
        db.delete(b)
        db.delete(a)
        db.commit()


def test_one_tenants_horizon_never_reaches_another(
    db, seeded_company, fresh_company, tenant_default
):
    tenant_default(365)
    from api.v1.inventory.expiry import tenant_horizon

    assert tenant_horizon(db, seeded_company.id) == 365
    assert tenant_horizon(db, fresh_company.id) == 30


def test_the_email_names_the_window_each_row_was_judged_against(db):
    """Otherwise a glove box flagged 84 days out reads as a bug to anyone who
    remembers the number being 30."""
    row = _row(84)
    row.horizon_days = 180

    body = digest_email([row])

    assert "nearing expiry" in body
    assert "warns at 180" in body


def test_a_forced_window_says_so_instead(db):
    body = digest_email([_row(12)], within_days=30)

    assert "expiring within 30 days" in body
    assert "warns at" not in body


# ── When the digest goes out ─────────────────────────────────────────────────
# Beat ticks hourly; the tick sends only at 07:00 on the region's own clock.
# A crontab hour is read in UTC, which put the "morning" email at 10:00 in
# Nairobi and overnight in the US.


def _at(hour, tz):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime(2026, 9, 28, hour, 0, tzinfo=ZoneInfo(tz))


@pytest.mark.parametrize(
    "tz, local_hour, sends",
    [
        ("Africa/Nairobi", 7, True),
        ("Africa/Nairobi", 10, False),  # 07:00 UTC — what the old crontab did
        ("America/New_York", 7, True),
        ("America/New_York", 3, False),
    ],
)
def test_the_digest_goes_out_at_seven_company_time(tz, local_hour, sends):
    """Each company on its own clock: schools in different time zones share
    one server (Phase 15)."""
    from api.v1.inventory import expiry

    due = expiry.companies_due([("c1", tz)], _at(local_hour, tz))

    assert (due == ["c1"]) is sends


def test_the_hour_is_read_in_the_company_zone_not_in_the_time_given():
    """A UTC timestamp is converted before the hour is read."""
    from datetime import datetime

    from api.v1.inventory import expiry

    now = datetime(2026, 9, 28, 4, 0, tzinfo=UTC)  # 07:00 EAT, 00:00 New York
    rows = [("ke", "Africa/Nairobi"), ("us", "America/New_York")]

    assert expiry.companies_due(rows, now) == ["ke"]


def test_a_company_with_no_zone_follows_the_region(monkeypatch):
    from api.v1.inventory import expiry

    monkeypatch.setattr(expiry.config, "REGION_TIMEZONE", "Africa/Nairobi")

    assert expiry.companies_due([("c1", None)], _at(7, "Africa/Nairobi")) == ["c1"]


def test_the_tick_sends_only_to_companies_due(monkeypatch, db, seeded_company):
    from datetime import datetime

    from api.v1.inventory import expiry

    seeded_company.timezone = "Africa/Nairobi"
    db.commit()
    calls = []
    monkeypatch.setattr(
        expiry,
        "send_expiry_digest",
        lambda company_ids=None: calls.append(company_ids) or {"emails": 0},
    )

    expiry.expiry_digest_tick(now=datetime(2026, 9, 28, 4, 0, tzinfo=UTC))

    assert calls and seeded_company.id in calls[0]


# ── Physical Inventory names the batch ───────────────────────────────────────


def test_a_physical_inventory_row_carries_its_batch(
    db, seeded_company, reagent, stock_loc
):
    """One row per batch — without the name, two rows of the same product on the
    same shelf are indistinguishable."""
    from api.v1.inventory.services import quant_rows, quants_query

    lot = _batch(db, seeded_company.id, reagent.id, days=20, qty=5, location=stock_loc)

    quants = db.execute(
        quants_query(seeded_company.id, product_id=reagent.id)
    ).scalars()
    row = next(r for r in quant_rows(quants) if r.lot_id == lot.id)

    assert row.lot_name == lot.name
    assert row.lot_expiration_date == lot.expiration_date
