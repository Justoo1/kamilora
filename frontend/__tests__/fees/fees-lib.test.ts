/**
 * The pure parts of lib/fees: money to the cent, how a payment is spread
 * over bills (the same order the server uses), structure line checks, and
 * the labels a bill and a discount read with.
 */

import {
  basePerTerm,
  describeDiscount,
  duplicateLines,
  formatMoney,
  formatPercent,
  formatRate,
  lineNet,
  moneyText,
  oldestDueFirst,
  planAllocation,
  qs,
  skippedByReason,
  toCents,
  type PreviewSkipped,
} from "@/lib/fees";

describe("money", () => {
  it("formats with two decimals, grouped, with the currency", () => {
    expect(formatMoney(1250.5, "GHS")).toBe("GHS 1,250.50");
    expect(formatMoney(0)).toBe("0.00");
    expect(formatMoney(null)).toBe("—");
  });

  it("works in whole cents so sums don't drift", () => {
    expect(toCents(0.1) + toCents(0.2)).toBe(30);
    expect(toCents("1,000")).toBe(0);
    expect(toCents("19.99")).toBe(1999);
    expect(toCents("")).toBe(0);
  });

  it("sends amounts as 2 dp text, and nothing for blank or junk", () => {
    expect(moneyText("1250.5")).toBe("1250.50");
    expect(moneyText("1,250")).toBe("1250.00");
    expect(moneyText("  ")).toBeNull();
    expect(moneyText("abc")).toBeNull();
  });

  it("reads percents and rates", () => {
    expect(formatPercent(12.5)).toBe("12.5%");
    expect(formatPercent(25)).toBe("25%");
    expect(formatRate(82.456)).toBe("82.5%");
    expect(formatRate(null)).toBe("—");
  });

  it("nets a line after its discount, to the cent", () => {
    expect(lineNet(1000, 25)).toBe(750);
    expect(lineNet("333.33", 10)).toBe(300);
    expect(lineNet(500, 0)).toBe(500);
  });
});

describe("planAllocation", () => {
  const bills = [
    { id: "t1", balance: 1800 },
    { id: "t2", balance: 1500 },
    { id: "x", balance: 0 },
  ];

  it("fills bills in order, each up to what it owes", () => {
    expect(planAllocation(bills, 2000)).toEqual({
      parts: [
        { id: "t1", amount: 1800 },
        { id: "t2", amount: 200 },
      ],
      left: 0,
    });
  });

  it("stops when the money runs out and skips settled bills", () => {
    expect(planAllocation(bills, 100).parts).toEqual([{ id: "t1", amount: 100 }]);
    expect(planAllocation([{ id: "x", balance: 0 }], 50)).toEqual({ parts: [], left: 50 });
  });

  it("says what is left over when more than owed (the server refuses it)", () => {
    expect(planAllocation(bills, 3300.01).left).toBe(0.01);
  });

  it("adds up cents exactly", () => {
    const out = planAllocation(
      [
        { id: "a", balance: 0.1 },
        { id: "b", balance: 0.2 },
      ],
      0.3,
    );
    expect(out.left).toBe(0);
    expect(out.parts.map((p) => p.amount)).toEqual([0.1, 0.2]);
  });
});

describe("oldestDueFirst", () => {
  it("orders by due date, no due date last, then by bill date", () => {
    const rows = [
      { id: "c", due_date: null, date: "2026-01-01" },
      { id: "b", due_date: "2026-02-01", date: "2026-01-10" },
      { id: "a2", due_date: "2026-01-19", date: "2026-01-15" },
      { id: "a1", due_date: "2026-01-19", date: "2026-01-05" },
    ];
    expect(oldestDueFirst(rows).map((r) => r.id)).toEqual(["a1", "a2", "b", "c"]);
    expect(rows[0].id).toBe("c"); // not sorted in place
  });
});

describe("structure lines", () => {
  it("counts only every-term, required, all-students lines per term", () => {
    expect(
      basePerTerm([
        { amount: "1000", term_id: null, is_optional: false, new_students_only: false },
        { amount: "500.50", term_id: null, is_optional: false, new_students_only: false },
        { amount: "300", term_id: null, is_optional: false, new_students_only: true },
        { amount: "200", term_id: null, is_optional: true, new_students_only: false },
        { amount: "50", term_id: "t1", is_optional: false, new_students_only: false },
      ]),
    ).toBe(1500.5);
  });

  it("reads saved lines too (term as a ref)", () => {
    expect(
      basePerTerm([
        { amount: 1000, term: null, is_optional: false, new_students_only: false },
        { amount: 50, term: { id: "t1", name: "Term 1" }, is_optional: false, new_students_only: false },
      ]),
    ).toBe(1000);
  });

  it("marks an item twice in a term, and every term clashing with any term", () => {
    const dupes = duplicateLines([
      { fee_item_id: "tuition", term_id: null },
      { fee_item_id: "feeding", term_id: "t1" },
      { fee_item_id: "feeding", term_id: "t2" },
      { fee_item_id: "tuition", term_id: "t2" },
      { fee_item_id: "levy", term_id: "t1" },
      { fee_item_id: "levy", term_id: "t1" },
      { fee_item_id: "", term_id: null },
      { fee_item_id: "", term_id: null },
    ]);
    expect([...dupes].sort()).toEqual([0, 3, 4, 5]);
  });
});

describe("labels", () => {
  it("describes a discount", () => {
    expect(
      describeDiscount({ kind: "percent", value: 25, fee_item: { id: "1", name: "Tuition" } }),
    ).toBe("25% off Tuition");
    expect(describeDiscount({ kind: "fixed", value: 200, fee_item: null }, "GHS")).toBe(
      "GHS 200.00 off the whole bill",
    );
  });

  it("groups skipped students by reason in a fixed order", () => {
    const s = (name: string, reason: PreviewSkipped["reason"]): PreviewSkipped => ({
      student: { id: name, student_number: name, full_name: name },
      school_class: null,
      reason,
      message: "",
    });
    const groups = skippedByReason([
      s("a", "already_billed"),
      s("b", "no_guardian"),
      s("c", "already_billed"),
    ]);
    expect(groups.map(([r, rows]) => [r, rows.length])).toEqual([
      ["no_guardian", 1],
      ["already_billed", 2],
    ]);
  });

  it("builds query strings without empty values", () => {
    expect(qs({ a: "x", b: undefined, c: "", d: false, e: true, f: 0 })).toBe("?a=x&e=true&f=0");
    expect(qs({})).toBe("");
  });
});
