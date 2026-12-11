"""Round-to-arbitrary-multiple helper (Odoo `float_round` port — D-9).

Odoo rounds quantities/prices to an arbitrary *multiple* (a UoM's `rounding`,
a currency's `rounding`, a pricelist `price_round`), not to a number of decimal
places — so `round()`/`Decimal.quantize` are not enough. This reimplements the
two rounding methods the port relies on:

- ``HALF-UP``  — round to nearest multiple, ties away from zero (the default).
- ``UP``       — round away from zero to the next multiple (UoM conversion
                 default per §4.15 / `modules/uom/models/uom_uom.py:143-182`).

Kept in ``core`` so both the products/UoM services and the (separate) currency
module import it without a cross-module dependency.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, ROUND_UP, Decimal

# Kill binary-float representation noise before applying the (directional) UP
# rounding, so e.g. 2.0000000000004 does not spuriously round up to 3. Mirrors
# Odoo's significant-digit normalisation in `float_utils.float_round`.
_NOISE_GUARD = Decimal(1).scaleb(-12)  # 1e-12


def _as_decimal(value: Decimal | float | int | str) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def float_round(
    value: Decimal | float | int,
    *,
    precision_rounding: Decimal | float | int,
    rounding_method: str = "HALF-UP",
) -> Decimal:
    """Round ``value`` to the nearest multiple of ``precision_rounding``.

    ``rounding_method`` is ``"HALF-UP"`` (default) or ``"UP"``. A zero (falsy)
    ``precision_rounding`` returns ``value`` unchanged (no rounding requested).
    """
    value = _as_decimal(value)
    precision = _as_decimal(precision_rounding)

    if precision == 0:
        return value

    normalized = (value / precision).quantize(_NOISE_GUARD, rounding=ROUND_HALF_UP)

    if rounding_method == "UP":
        rounded = normalized.to_integral_value(rounding=ROUND_UP)
    elif rounding_method == "HALF-UP":
        rounded = normalized.to_integral_value(rounding=ROUND_HALF_UP)
    else:  # pragma: no cover - guard against typos at call sites
        raise ValueError(f"Unsupported rounding_method: {rounding_method!r}")

    return rounded * precision
