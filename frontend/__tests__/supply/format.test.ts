/** Quantities read the way people write them, not the API's six decimals. */

import { formatQuantity, trimDecimal } from "@/lib/supply-ordering";

describe("formatQuantity", () => {
  it("drops the API's trailing zeros", () => {
    expect(formatQuantity("20.000000")).toBe("20");
    expect(formatQuantity("2.500000")).toBe("2.5");
    expect(formatQuantity("1200.000000")).toBe("1,200");
  });
  it("keeps a real fraction and leaves blanks blank", () => {
    expect(formatQuantity("0.125000")).toBe("0.125");
    expect(formatQuantity(null)).toBe("");
    expect(formatQuantity("")).toBe("");
  });
});

describe("trimDecimal", () => {
  it("shortens a decimal for an input box without rounding it", () => {
    expect(trimDecimal("12.500000")).toBe("12.5");
    expect(trimDecimal("20.000000")).toBe("20");
    expect(trimDecimal("450")).toBe("450");
    expect(trimDecimal("0.000000")).toBe("0");
    expect(trimDecimal(null)).toBe("");
  });
});
