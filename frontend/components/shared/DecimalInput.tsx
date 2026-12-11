"use client";

/**
 * A text input that can only ever hold a plain decimal number.
 *
 * Every "amount" field in this app (money, weight, a percentage) is backed
 * by a `Decimal`/`Numeric(x, y)` column on the server, but until now the
 * input rendering it was a bare `<input inputMode="decimal">` — free-text
 * state with nothing stopping a letter from being typed, caught only by the
 * server's 422 on submit. This sanitizes on every keystroke instead: a
 * character that would not belong in the final number is dropped before it
 * ever reaches state, so the field can never hold anything invalid to begin
 * with.
 *
 * `decimalPlaces` should match the column's own scale (2 for money/a
 * percentage, 4 for the mass/volume amounts in `chem_inventory` and
 * `substance_tracker`, 6 for a concentration value) — a value entered with
 * more places than the column can store would only be silently rounded by
 * the database, which is worse than never having let it be typed.
 */

import { Input } from "@/components/ui/input";

/** Strips `raw` down to a valid decimal: digits, at most one `.`, at most
 *  `decimalPlaces` digits after it, and a leading `-` only if `allowNegative`. */
export function sanitizeDecimalInput(
  raw: string,
  { decimalPlaces = 2, allowNegative = false }: { decimalPlaces?: number; allowNegative?: boolean } = {},
): string {
  const negative = allowNegative && raw.trimStart().startsWith("-");
  let value = raw.replace(/[^0-9.]/g, "");

  const firstDot = value.indexOf(".");
  if (firstDot !== -1) {
    value = value.slice(0, firstDot + 1) + value.slice(firstDot + 1).replaceAll(".", "");
  }

  if (decimalPlaces <= 0) {
    value = value.replace(/\./g, "");
  } else if (firstDot !== -1) {
    const [intPart, fracPart = ""] = value.split(".");
    value = `${intPart}.${fracPart.slice(0, decimalPlaces)}`;
  }

  return negative ? `-${value}` : value;
}

export interface DecimalInputProps
  extends Omit<React.ComponentProps<typeof Input>, "onChange" | "type" | "value"> {
  value: string;
  onChange: (value: string) => void;
  /** Digits allowed after the decimal point — match the column's own scale. */
  decimalPlaces?: number;
  /** Most amount fields in this app are `ge=0`; opt in explicitly for the
   *  few that are not. */
  allowNegative?: boolean;
}

export function DecimalInput({
  value,
  onChange,
  decimalPlaces = 2,
  allowNegative = false,
  ...props
}: DecimalInputProps) {
  return (
    <Input
      {...props}
      type="text"
      inputMode="decimal"
      value={value}
      onChange={(e) =>
        onChange(sanitizeDecimalInput(e.target.value, { decimalPlaces, allowNegative }))
      }
    />
  );
}
