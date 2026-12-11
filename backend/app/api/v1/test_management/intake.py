"""Turning a purchase order line into colony records.

Odoo's "Add to test system" button (test_management_system/models/purchase.py):
a line for six beagles becomes six animals, each carrying the species and sex
from the ordered product and the vendor and arrival date from the order.

Two things the addon got wrong are fixed here.

**The once-only flag is set under a lock.** `action_add_to_test_system` read
`self.test_system_created`, created the animals, then wrote the flag — with
nothing in between to stop a second request doing the same. Two clicks on a
slow connection produced 2N animals, and the only way back was deleting half of
them by hand. The line is locked with `FOR UPDATE` and the flag re-read inside
the lock.

**The numbers are drawn one at a time from the tenant's sequence.** The addon
created every animal with a blank `name`, so a six-unit line produced six
records with no ID number and nothing to tell them apart on screen.
"""

from datetime import date
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, lazyload

from api.v1.products.models import ProductVariant
from api.v1.purchase.models import PurchaseOrder, PurchaseOrderLine, PurchaseOrderState
from core.db import safe_commit

from .models import TestSystem
from .schemas import TestSystemResponse
from .services import _next_test_system_name, build_test_system_response

# One line should never mint an unbounded colony. A purchase of more than this
# many animals in a single line is a data-entry slip far more often than it is
# a real order, and creating them is not something anyone wants to undo by
# hand. Raise it deliberately if a real order ever needs it.
MAX_INTAKE_PER_LINE = 500

# The order has to have been placed. Odoo gates its button on `state == 'done'`
# (its "Locked"); Kamilora's purchase module treats `purchase` and `done` alike as
# confirmed everywhere else it asks the question (services.py:392, 942, 1074),
# so that is the line drawn here. A draft or sent order is a quotation, and
# minting a colony from one invents six animals nobody has bought.
_CONFIRMED_STATES = (PurchaseOrderState.purchase, PurchaseOrderState.done)


def preview_intake(db: Session, line_id: UUID, *, company_id: UUID) -> dict:
    """What the button would do, so the screen can say it before it is pressed.

    A button that names its consequence and carries the figures — "Create 6
    test systems" — is the difference between a considered click and a
    surprise.
    """
    line, order = _resolve_line(db, line_id, company_id=company_id)
    template = _template_for(line)

    quantity = _quantity_of(line)
    blocked = _blocked_reason(line, order, template, quantity)
    return {
        "line_id": line.id,
        "order_name": order.name,
        "order_state": order.state.value,
        "product_name": template.name if template is not None else line.description,
        "is_test_system": bool(template is not None and template.is_test_system),
        "already_created": line.test_system_created,
        "quantity": quantity,
        "species_id": template.species_id if template is not None else None,
        "sex": template.sex if template is not None else None,
        "vendor_id": order.vendor_id,
        # A screen that does nothing has to say why. The button is hidden when
        # the line is not a test system at all; when it IS one and still cannot
        # run, this is the sentence shown in its place.
        "can_create": blocked is None,
        "blocked_reason": blocked,
    }


def _blocked_reason(line, order, template, quantity: int) -> str | None:
    """Why intake cannot run on this line, in the words the screen will use.

    Ordered by what the reader can do about it: already done, then the order,
    then the product, then the quantity.
    """
    if line.test_system_created:
        return "Test systems have already been created from this line."
    if order.state not in _CONFIRMED_STATES:
        return (
            "This order is not confirmed yet. Confirm it before creating test systems."
        )
    if template is None or not template.is_test_system:
        return (
            "That product is not marked as a test system. Tick 'Is a test "
            "system' on the product first."
        )
    if template.species_id is None:
        return (
            f"'{template.name}' has no species set. Add one to the product "
            "before creating test systems from it."
        )
    if quantity <= 0:
        return "This line has no whole units to create test systems from."
    if quantity > MAX_INTAKE_PER_LINE:
        return (
            f"This line orders {quantity} units. At most "
            f"{MAX_INTAKE_PER_LINE} test systems can be created at once."
        )
    return None


def create_from_purchase_line(
    db: Session, line_id: UUID, *, company_id: UUID
) -> list[TestSystemResponse]:
    line, order = _resolve_line(db, line_id, company_id=company_id, lock=True)

    # Re-read INSIDE the lock. The check above the lock would be advisory only;
    # this is the one that decides, and the second concurrent request blocks
    # here until the first commits and then finds the flag already set.
    #
    # One set of rules, shared with the preview, so the button and the endpoint
    # can never disagree about what is allowed — the reason the button is
    # hidden is the reason the call would have failed.
    template = _template_for(line)
    quantity = _quantity_of(line)
    blocked = _blocked_reason(line, order, template, quantity)
    if blocked is not None:
        # "Already created" is a conflict — the request was valid and the world
        # moved. Everything else is the caller asking for something the data
        # does not support.
        raise HTTPException(
            status_code=(
                status.HTTP_409_CONFLICT
                if line.test_system_created
                else status.HTTP_422_UNPROCESSABLE_ENTITY
            ),
            detail=blocked,
        )

    created: list[TestSystem] = []
    for _ in range(quantity):
        test_system = TestSystem(
            company_id=company_id,
            name=_next_test_system_name(db, company_id=company_id),
            species_id=template.species_id,
            sex=template.sex,
            vendor_id=order.vendor_id,
            po_number=(order.name or None) and order.name[:64],
            date_of_arrival=date.today(),
        )
        db.add(test_system)
        created.append(test_system)

    line.test_system_created = True
    safe_commit(db)

    for test_system in created:
        db.refresh(test_system)
    return [build_test_system_response(db, ts, company_id=company_id) for ts in created]


def _resolve_line(
    db: Session, line_id: UUID, *, company_id: UUID, lock: bool = False
) -> tuple[PurchaseOrderLine, PurchaseOrder]:
    query = db.query(PurchaseOrderLine).filter(
        PurchaseOrderLine.id == line_id,
        PurchaseOrderLine.company_id == company_id,
    )
    if lock:
        # `PurchaseOrderLine.product` and `.uom` are lazy="joined", which makes
        # this a LEFT OUTER JOIN — and Postgres refuses FOR UPDATE on the
        # nullable side of one ("FOR UPDATE cannot be applied to the nullable
        # side of an outer join"). Forcing both back to lazy loading keeps the
        # locked statement a plain single-table SELECT; the relationships still
        # load on first access, just as a second query.
        query = query.options(
            lazyload(PurchaseOrderLine.product), lazyload(PurchaseOrderLine.uom)
        ).with_for_update()
    line = query.first()
    if line is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Order line not found"
        )

    order = (
        db.query(PurchaseOrder)
        .filter(
            PurchaseOrder.id == line.order_id,
            PurchaseOrder.company_id == company_id,
        )
        .first()
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Purchase order not found"
        )
    return line, order


def _template_for(line: PurchaseOrderLine):
    """The product's template, reached through the variant the line references.

    A line points at a variant; the three test-system columns live on the
    template, as in Odoo — species and sex are catalog facts, not per-variant
    ones. A line with no product (a free-text charge) has no template.
    """
    variant: ProductVariant | None = line.product
    return variant.template if variant is not None else None


def _quantity_of(line: PurchaseOrderLine) -> int:
    """Whole animals only.

    `product_qty` is Numeric(20, 6) because most things bought by the metre or
    the litre are. Half an animal is not a thing, so the fraction is discarded
    rather than rounded up — rounding 5.5 to 6 would invent an animal that was
    never bought.
    """
    return int(line.product_qty or 0)
