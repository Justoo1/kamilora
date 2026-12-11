import type { TaxResponse } from "./accounting";

export interface LineAmounts {
  /** Base net of any price-inclusive tax — matches the backend `price_subtotal`. */
  subtotal: number;
  tax: number;
  total: number;
}

/**
 * Client-side mirror of the backend `compute_line_taxes` (`core/tax_utils.py`),
 * for live previews while editing. The server remains authoritative — it works in
 * Decimal, this works in float, so treat small rounding differences as expected.
 */
export function computeLineAmounts(
  taxes: TaxResponse[],
  quantity: number,
  priceUnit: number,
): LineAmounts {
  const raw = quantity * priceUnit;
  if (taxes.length === 0) {
    return { subtotal: raw, tax: 0, total: raw };
  }

  const sorted = [...taxes].sort((a, b) => a.sequence - b.sequence);

  // Phase 1 — back out price-inclusive taxes to find the net base.
  let base = raw;
  for (const t of sorted) {
    if (!t.price_include) continue;
    const amt = parseFloat(t.amount) || 0;
    if (t.amount_type === "percent") base = base / (1 + amt / 100);
    else if (t.amount_type === "division") base = base * (1 - amt / 100);
    else if (t.amount_type === "fixed") base = base - amt * quantity;
  }

  // Phase 2 — compute each tax from the net base, in sequence.
  let running = base;
  let totalTax = 0;
  for (const t of sorted) {
    const amt = parseFloat(t.amount) || 0;
    let tx = 0;
    if (t.amount_type === "percent") tx = (running * amt) / 100;
    else if (t.amount_type === "fixed") tx = amt * quantity;
    else if (t.amount_type === "division") {
      const r = amt / 100;
      tx = r < 1 ? (running * r) / (1 - r) : 0;
    }
    totalTax += tx;
    if (t.include_base_amount) running += tx;
  }

  return { subtotal: base, tax: totalTax, total: base + totalTax };
}
