"""Reusable tax computation extracted from accounting so other modules (sales,
purchase) can compute line taxes without importing accounting internals."""

from decimal import ROUND_DOWN, Decimal

_ZERO = Decimal("0")
_Q6 = Decimal("0.000001")


def compute_line_taxes(
    taxes: list,
    quantity: Decimal,
    price_unit: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """Odoo-14-compatible tax computation.

    Returns (subtotal_excl_tax, price_tax, price_total).

    taxes is a list of Tax ORM objects with attributes:
      .sequence, .price_include, .amount_type (str enum: percent/fixed/division),
      .amount (numeric), .include_base_amount (bool).

    Phase 1 — back-calculate the net base from price-inclusive taxes.
    Phase 2 — compute each tax sequentially (respecting sequence order and
               include_base_amount chaining).
    """
    raw = (quantity * price_unit).quantize(_Q6, rounding=ROUND_DOWN)
    if not taxes:
        return raw, _ZERO, raw

    sorted_taxes = sorted(taxes, key=lambda t: t.sequence)

    # Phase 1: determine net (tax-exclusive) base
    base = raw
    for tax in sorted_taxes:
        if not tax.price_include:
            continue
        amt = Decimal(str(tax.amount))
        if tax.amount_type == "percent":
            base = base / (1 + amt / 100)
        elif tax.amount_type == "division":
            r = amt / 100
            base = base * (1 - r)
        elif tax.amount_type == "fixed":
            base = base - amt * quantity
    base = base.quantize(_Q6, rounding=ROUND_DOWN)

    # Phase 2: compute each tax amount from the net base
    running_base = base
    total_tax = _ZERO
    for tax in sorted_taxes:
        amt = Decimal(str(tax.amount))
        if tax.amount_type == "percent":
            t = running_base * amt / 100
        elif tax.amount_type == "fixed":
            t = amt * quantity
        elif tax.amount_type == "division":
            r = amt / 100
            t = running_base * r / (1 - r) if r < 1 else _ZERO
        else:
            t = _ZERO
        t = t.quantize(_Q6, rounding=ROUND_DOWN)
        total_tax += t
        if tax.include_base_amount:
            running_base += t

    return base, total_tax, base + total_tax
