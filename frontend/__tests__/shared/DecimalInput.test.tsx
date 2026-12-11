/**
 * Every "amount" field in the app — money, a weight, a percentage — is
 * backed by a `Decimal`/`Numeric(x, y)` column on the server. Before this
 * component existed, the input rendering one was free-text state with
 * nothing stopping a letter from being typed; the only thing that caught it
 * was the server's 422 on submit. `DecimalInput` sanitizes on every
 * keystroke instead, so invalid content can never land in the field to
 * begin with.
 */

import { useState } from "react";
import { fireEvent, render, screen } from "@/test-utils";
import { DecimalInput, sanitizeDecimalInput } from "@/components/shared/DecimalInput";

describe("sanitizeDecimalInput", () => {
  it("drops anything that is not a digit or a decimal point", () => {
    expect(sanitizeDecimalInput("12a3b.45")).toBe("123.45");
    expect(sanitizeDecimalInput("abc")).toBe("");
  });

  it("keeps only the first decimal point", () => {
    expect(sanitizeDecimalInput("1.2.3.4", { decimalPlaces: 4 })).toBe("1.234");
  });

  it("clamps fractional digits to decimalPlaces", () => {
    expect(sanitizeDecimalInput("1.23456", { decimalPlaces: 2 })).toBe("1.23");
    expect(sanitizeDecimalInput("1.23456", { decimalPlaces: 4 })).toBe("1.2345");
  });

  it("drops the decimal point entirely when decimalPlaces is 0", () => {
    expect(sanitizeDecimalInput("1.5", { decimalPlaces: 0 })).toBe("15");
  });

  it("strips a minus sign unless allowNegative is set", () => {
    expect(sanitizeDecimalInput("-12.5")).toBe("12.5");
    expect(sanitizeDecimalInput("-12.5", { allowNegative: true })).toBe("-12.5");
  });
});

function Controlled({ decimalPlaces = 2 }: { decimalPlaces?: number }) {
  const [value, setValue] = useState("");
  return (
    <DecimalInput
      id="amount"
      aria-label="Amount"
      value={value}
      onChange={setValue}
      decimalPlaces={decimalPlaces}
    />
  );
}

it("never lets an invalid character reach the field's value", () => {
  render(<Controlled />);
  const input = screen.getByLabelText("Amount") as HTMLInputElement;

  fireEvent.change(input, { target: { value: "12a3.45bc" } });

  expect(input.value).toBe("123.45");
});

it("respects the column's own decimal-place limit as the user types past it", () => {
  render(<Controlled decimalPlaces={4} />);
  const input = screen.getByLabelText("Amount") as HTMLInputElement;

  fireEvent.change(input, { target: { value: "1.23456789" } });

  expect(input.value).toBe("1.2345");
});

it("renders as a text input with a numeric keyboard hint, not type=number", () => {
  // type="number" silently swallows invalid characters on blur rather than
  // rejecting them live, accepts scientific notation ("1e5"), and some
  // browsers substitute a locale decimal separator the server won't parse.
  render(<Controlled />);
  const input = screen.getByLabelText("Amount") as HTMLInputElement;

  expect(input.type).toBe("text");
  expect(input.inputMode).toBe("decimal");
});
