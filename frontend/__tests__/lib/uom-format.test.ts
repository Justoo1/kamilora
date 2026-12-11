/**
 * UoM ratios and roundings as a person writes them.
 *
 * They arrive as Decimal strings at full column scale — `1609.34000000000000000000000`
 * for a mile, `1E+3` for a kilometre once Python has normalised it — and the
 * Units of Measure table used to print them verbatim.
 */
import { formatUomDecimal } from "@/lib/products";

describe("formatUomDecimal", () => {
  it.each([
    ["1609.34000000000000000000000", "1609.34"],
    ["12.0000000000000000000000000", "12"],
    ["1E+3", "1000"],
    ["0.010000", "0.01"],
    ["1", "1"],
    ["3.28084", "3.28084"],
  ])("%s → %s", (raw, shown) => {
    expect(formatUomDecimal(raw)).toBe(shown);
  });

  it("keeps a real conversion factor's digits instead of rounding to six places", () => {
    expect(formatUomDecimal("0.333333333333333333333333")).toBe("0.333333333333333");
    expect(formatUomDecimal("0.0000001")).toBe("0.0000001");
  });

  it("returns unparseable input untouched", () => {
    expect(formatUomDecimal("n/a")).toBe("n/a");
  });
});
