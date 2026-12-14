/**
 * The budget rules the screens share (lib/budgets.ts): line validation that
 * mirrors the API's, totals, the account picker's options, the state →
 * allowed actions map, the suggested next period for a copy, and the rows of
 * the Budget vs actual spreadsheet.
 */

import {
  budgetAccountOptions,
  budgetActions,
  budgetDraftTotals,
  budgetFileSlug,
  budgetLineProblems,
  budgetLinesBody,
  budgetVsActualSheetRows,
  formatPctUsed,
  lockedReason,
  nextPeriod,
  type BudgetLineDraft,
  type BudgetVsActualReport,
} from "@/lib/budgets";

const line = (p: Partial<BudgetLineDraft> = {}): BudgetLineDraft => ({
  key: Math.random().toString(36),
  account_id: "a1",
  amount: "100.00",
  note: "",
  ...p,
});

describe("budgetLineProblems", () => {
  it("accepts good lines", () => {
    expect(budgetLineProblems([line(), line({ account_id: "a2", amount: "0" })])).toEqual({});
  });

  it("lists every problem at once, keyed like the API", () => {
    const out = budgetLineProblems([
      line({ account_id: "" }),
      line({ amount: "" }),
      line({ account_id: "a3", amount: "-5" }),
      line({ account_id: "a4", amount: "1.234" }),
      line({ account_id: "a5", amount: "10000000000" }),
      line({ account_id: "a6", note: "x".repeat(256) }),
    ]);
    expect(out["lines.0.account_id"]).toBe("Row 1: Account is required.");
    expect(out["lines.1.amount"]).toBe("Row 2: Amount is required.");
    expect(out["lines.2.amount"]).toBe("Row 3: Amount can't be negative.");
    expect(out["lines.3.amount"]).toBe("Row 4: Amount can have at most 2 decimal places.");
    expect(out["lines.4.amount"]).toBe("Row 5: Amount must be 9,999,999,999.99 or less.");
    expect(out["lines.5.note"]).toBe("Row 6: Note must be 255 characters or fewer.");
  });

  it("refuses letters rather than reading them as 0", () => {
    expect(budgetLineProblems([line({ amount: "abc" })])["lines.0.amount"]).toBe(
      "Row 1: Amount must be a number.",
    );
  });

  it("refuses the second line on one account, naming the first row", () => {
    const out = budgetLineProblems([line(), line({ account_id: "a2" }), line()]);
    expect(out["lines.2.account_id"]).toBe("Row 3: this account is already on row 1.");
    expect(out["lines.0.account_id"]).toBeUndefined();
  });
});

describe("budgetDraftTotals", () => {
  const types: Record<string, string> = { inc: "income", exp: "expense", ast: "asset" };
  it("adds income and expense in cents, skipping blanks and other types", () => {
    const totals = budgetDraftTotals(
      [
        { account_id: "inc", amount: "0.10" },
        { account_id: "inc", amount: "0.20" },
        { account_id: "exp", amount: "1000.55" },
        { account_id: "exp", amount: "" },
        { account_id: "ast", amount: "999" },
        { account_id: "", amount: "5" },
      ],
      (id) => types[id],
    );
    expect(totals).toEqual({ income: 0.3, expense: 1000.55 });
  });
});

describe("budgetAccountOptions", () => {
  const accounts = [
    { id: "5", code: "5100", name: "Utilities", type: "expense", is_active: true },
    { id: "1", code: "1000", name: "Cash", type: "asset", is_active: true },
    { id: "4", code: "4000", name: "Fees", type: "income", is_active: true },
    { id: "9", code: "5900", name: "Old", type: "expense", is_active: false },
  ];

  it("offers active income then expense accounts, by code", () => {
    expect(budgetAccountOptions(accounts)).toEqual([
      { value: "4", label: "4000 · Fees (Income)" },
      { value: "5", label: "5100 · Utilities (Expense)" },
    ]);
  });

  it("keeps an archived account a line already holds", () => {
    const values = budgetAccountOptions(accounts, ["9"]).map((o) => o.value);
    expect(values).toEqual(["4", "5", "9"]);
    expect(budgetAccountOptions(accounts, ["9"])[2].label).toContain("archived");
  });
});

describe("budgetLinesBody", () => {
  it("trims, and sends an empty note as null", () => {
    expect(budgetLinesBody([line({ amount: " 12.50 ", note: "  " }), line({ note: " Rent " })])).toEqual([
      { account_id: "a1", amount: "12.50", note: null },
      { account_id: "a1", amount: "100.00", note: "Rent" },
    ]);
  });
});

describe("budgetActions / lockedReason", () => {
  it("lets only a draft be edited, deleted or approved", () => {
    expect(budgetActions("draft")).toEqual({
      edit: true,
      delete: true,
      approve: true,
      resetToDraft: false,
      cancel: true,
      duplicate: true,
    });
    expect(budgetActions("approved")).toMatchObject({
      edit: false,
      delete: false,
      approve: false,
      resetToDraft: true,
      cancel: true,
    });
    expect(budgetActions("cancelled")).toMatchObject({
      edit: false,
      resetToDraft: true,
      cancel: false,
      duplicate: true,
    });
  });

  it("says why a budget is read-only", () => {
    expect(lockedReason("draft")).toBeNull();
    expect(lockedReason("approved")).toMatch(/locked/);
    expect(lockedReason("cancelled")).toMatch(/read-only/);
  });
});

describe("nextPeriod", () => {
  it("moves a calendar year to the next one", () => {
    expect(nextPeriod("2026-01-01", "2026-12-31")).toEqual({ from: "2027-01-01", to: "2027-12-31" });
  });

  it("moves a two-year budget by two years", () => {
    expect(nextPeriod("2026-01-01", "2027-12-31")).toEqual({ from: "2028-01-01", to: "2029-12-31" });
  });

  it("starts any other range the day after and keeps its length", () => {
    expect(nextPeriod("2026-09-01", "2026-12-31")).toEqual({ from: "2027-01-01", to: "2027-05-02" });
    expect(nextPeriod("2026-03-15", "2026-03-15")).toEqual({ from: "2026-03-16", to: "2026-03-16" });
  });
});

describe("formatPctUsed / budgetFileSlug", () => {
  it("prints one decimal, or a dash with no budget", () => {
    expect(formatPctUsed("40")).toBe("40.0%");
    expect(formatPctUsed("120.5")).toBe("120.5%");
    expect(formatPctUsed(null)).toBe("—");
  });

  it("makes a file-safe name", () => {
    expect(budgetFileSlug("Operating 2026 / Q1")).toBe("operating-2026-q1");
    expect(budgetFileSlug("!!!")).toBe("budget");
  });
});

describe("budgetVsActualSheetRows", () => {
  const report: BudgetVsActualReport = {
    budget_id: "b",
    budget_name: "Ops 2030",
    state: "approved",
    date_from: "2030-01-01",
    date_to: "2030-12-31",
    as_of_date: "2030-06-30",
    income: {
      lines: [
        {
          line_id: "l1",
          account_id: "a",
          account_code: "4000",
          account_name: "Fees",
          note: null,
          budget: "10000.00",
          actual: "4000.00",
          variance: "-6000.00",
          pct_used: "40.0",
          favourable: false,
        },
      ],
      budget: "10000.00",
      actual: "4000.00",
      variance: "-6000.00",
      pct_used: "40.0",
      favourable: false,
    },
    expense: {
      lines: [
        {
          line_id: "l2",
          account_id: "e",
          account_code: "5100",
          account_name: "Utilities",
          note: "Power",
          budget: "0.00",
          actual: "50.00",
          variance: "50.00",
          pct_used: null,
          favourable: false,
        },
      ],
      budget: "0.00",
      actual: "50.00",
      variance: "50.00",
      pct_used: null,
      favourable: false,
    },
    net_budget: "10000.00",
    net_actual: "3950.00",
    net_variance: "-6050.00",
  };

  const rows = budgetVsActualSheetRows(report, {
    companyName: "Acme School",
    formatDate: (iso) => iso.split("-").reverse().join("/"),
  });

  it("starts with the title block in the company's date format", () => {
    expect(rows[0]).toEqual(["Acme School"]);
    expect(rows[1]).toEqual(["Budget vs Actual"]);
    expect(rows[2]).toEqual(["Budget:", "Ops 2030", "Approved"]);
    expect(rows[3]).toEqual(["Period:", "01/01/2030 to 31/12/2030"]);
    expect(rows[4]).toEqual(["Actuals to:", "30/06/2030"]);
    expect(rows[6]).toEqual(["Code", "Account", "Budget", "Actual", "Variance", "% used", "Note"]);
  });

  it("keeps the figures as numbers, sections with totals, then the net", () => {
    expect(rows).toContainEqual(["INCOME"]);
    expect(rows).toContainEqual(["4000", "Fees", 10000, 4000, -6000, 40, null]);
    expect(rows).toContainEqual(["", "Total income", 10000, 4000, -6000, 40]);
    expect(rows).toContainEqual(["5100", "Utilities", 0, 50, 50, null, "Power"]);
    expect(rows).toContainEqual(["", "Total expense", 0, 50, 50, null]);
    expect(rows[rows.length - 1]).toEqual(["", "Net (income less expense)", 10000, 3950, -6050]);
  });
});
