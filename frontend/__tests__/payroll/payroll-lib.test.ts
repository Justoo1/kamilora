/**
 * Payroll's pure helpers (lib/payroll.ts): the band table's running ranges
 * and checks, the PAYE worked example (the same rounding as the server, so
 * the form's example matches a payslip), the SSNIT rate rules, payment and
 * component checks, and month handling.
 */

import {
  bandProblems,
  bandRanges,
  componentProblems,
  formatMoney,
  formatRate,
  fromMonthInput,
  lastDayOfMonth,
  monthLabel,
  nextMonth,
  paidTo,
  payeOn,
  paymentProblems,
  reportFilename,
  roundHalfUp,
  runActions,
  settingsProblems,
  toMonthInput,
  type ComponentInput,
} from "@/lib/payroll";

/** The 2024 GRA monthly bands. */
const GRA = [
  { width: 490, rate: 0 },
  { width: 110, rate: 5 },
  { width: 130, rate: 10 },
  { width: 3166.67, rate: 17.5 },
  { width: 16000, rate: 25 },
  { width: 30520, rate: 30 },
  { width: null, rate: 35 },
];

describe("PAYE", () => {
  it("rounds half up like the server", () => {
    expect(roundHalfUp(368.375)).toBe(368.38);
    expect(roundHalfUp(2.675)).toBe(2.68);
    expect(roundHalfUp(0.005)).toBe(0.01);
  });

  it("taxes band by band (worked by hand in the backend's test_calculation)", () => {
    expect(payeOn(0, GRA)).toBe(0);
    expect(payeOn(490, GRA)).toBe(0);
    expect(payeOn(600, GRA)).toBe(5.5);
    expect(payeOn(730, GRA)).toBe(18.5);
    expect(payeOn(731, GRA)).toBe(18.68);
    expect(payeOn(2835, GRA)).toBe(386.88);
    expect(payeOn(7725, GRA)).toBe(1529.75);
    expect(payeOn(50416.67, GRA)).toBe(13728.67);
    expect(payeOn(51416.67, GRA)).toBe(14078.67);
  });
});

describe("band tables", () => {
  it("shows where each band starts and ends as widths are typed", () => {
    expect(bandRanges(["490", "110", "130", ""])).toEqual([
      { lower: 0, upper: 490 },
      { lower: 490, upper: 600 },
      { lower: 600, upper: 730 },
      { lower: 730, upper: null },
    ]);
    // A blank width in the middle stops the running total.
    expect(bandRanges(["490", "", "130", ""])).toEqual([
      { lower: 0, upper: 490 },
      { lower: 490, upper: null },
      { lower: null, upper: null },
      { lower: null, upper: null },
    ]);
  });

  it("reports every problem, keyed as the API keys them", () => {
    expect(bandProblems([])).toEqual({ bands: "Add at least one band." });
    expect(
      bandProblems([
        { width: null, rate: "0" },
        { width: "0", rate: "5" },
        { width: "100", rate: "101" },
        { width: "50", rate: "35" },
      ]),
    ).toEqual({
      "bands.0.width": "Band 1: enter the amount of income in this band.",
      "bands.1.width": "Band 2: the amount must be greater than zero.",
      "bands.2.rate": "Band 3 rate must be 100 or less.",
      "bands.3.width": "The last band covers the rest of the income: leave its amount blank.",
    });
    expect(bandProblems([{ width: "490", rate: "0" }, { width: null, rate: "35" }])).toEqual({});
  });
});

describe("SSNIT settings", () => {
  const ghana = {
    ssnit_employee_rate: "5.50",
    ssnit_employer_rate: "13.00",
    ssnit_tier1_rate: "13.50",
    ssnit_tier2_rate: "5.00",
    ssnit_cap: "",
  };

  it("accepts the Ghana rates", () => {
    expect(settingsProblems(ghana)).toEqual({});
  });

  it("needs Tier 1 + Tier 2 to equal employee + employer", () => {
    expect(settingsProblems({ ...ghana, ssnit_tier2_rate: "6" })).toEqual({
      ssnit_tier2_rate:
        "Tier 1 and Tier 2 rates must add up to the employee and employer rates together (18.5%).",
    });
  });

  it("checks every rate and the cap at once", () => {
    const problems = settingsProblems({ ...ghana, ssnit_employee_rate: "", ssnit_employer_rate: "101", ssnit_cap: "0" });
    expect(Object.keys(problems).sort()).toEqual(["ssnit_cap", "ssnit_employee_rate", "ssnit_employer_rate"]);
  });
});

describe("pay profiles", () => {
  it("names every missing payment detail", () => {
    expect(
      paymentProblems({ payment_method: "bank", bank_name: " ", bank_account_number: "", mobile_money_number: "" }),
    ).toEqual({
      bank_name: "Bank is required for payment by bank.",
      bank_account_number: "Account number is required for payment by bank.",
    });
    expect(
      paymentProblems({ payment_method: "mobile_money", bank_name: "", bank_account_number: "", mobile_money_number: "" }),
    ).toEqual({ mobile_money_number: "Mobile money number is required for payment by mobile money." });
    expect(
      paymentProblems({ payment_method: "cash", bank_name: "", bank_account_number: "", mobile_money_number: "" }),
    ).toEqual({});
  });

  it("checks each component line", () => {
    const line = (over: Partial<ComponentInput>): ComponentInput => ({
      kind: "allowance",
      name: "Transport",
      amount_type: "fixed",
      amount: "300",
      taxable: true,
      before_tax: false,
      start_month: null,
      end_month: null,
      ...over,
    });
    expect(
      componentProblems([
        line({}),
        line({ name: " " }),
        line({ amount_type: "percent", amount: "150" }),
        line({ amount: "1.234" }),
        line({ start_month: "2026-05-01", end_month: "2026-03-01" }),
      ]),
    ).toEqual({
      "components.1.name": "Line 2: name is required.",
      "components.2.amount": "A percentage of basic salary must be 100 or less.",
      "components.3.amount": "Line 4 amount must be an amount with at most 2 decimal places.",
      "components.4.end_month": "End month must be on or after Start month.",
    });
  });

  it("says where pay goes", () => {
    const base = { bank_name: "GCB Bank", bank_branch: null, bank_account_number: "123", mobile_money_number: "024" };
    expect(paidTo({ ...base, payment_method: "bank" })).toBe("GCB Bank, 123");
    expect(paidTo({ ...base, payment_method: "mobile_money" })).toBe("024");
    expect(paidTo({ ...base, payment_method: "cash" })).toBe("Cash");
  });
});

describe("months and formatting", () => {
  it("converts between dates and month inputs", () => {
    expect(toMonthInput("2026-02-01")).toBe("2026-02");
    expect(fromMonthInput("2026-02")).toBe("2026-02-01");
    expect(fromMonthInput("")).toBeNull();
    expect(monthLabel("2026-02-01")).toBe("February 2026");
    expect(lastDayOfMonth("2026-02")).toBe("2026-02-28");
    expect(lastDayOfMonth("2028-02-01")).toBe("2028-02-29");
    expect(lastDayOfMonth("2026-12")).toBe("2026-12-31");
    expect(nextMonth("2026-12")).toBe("2027-01");
  });

  it("formats money and rates", () => {
    expect(formatMoney(1234.5)).toBe("1,234.50");
    expect(formatMoney(null)).toBe("—");
    expect(formatMoney(4331.62, "GHS")).toBe("GHS 4,331.62");
    expect(formatRate(5.5)).toBe("5.5%");
    expect(formatRate("13.00")).toBe("13%");
  });

  it("names report files as the server does", () => {
    expect(reportFilename("paye", "2026-02-01", "xlsx")).toBe("paye-schedule-february-2026.xlsx");
    expect(reportFilename("bank", "2026-02-01", "xlsx")).toBe("bank-payment-list-february-2026.xlsx");
  });
});

describe("run actions by state", () => {
  it("allows only what the state allows", () => {
    expect(runActions("draft")).toMatchObject({ compute: true, post: true, markPaid: false, reopen: false, cancel: true, remove: true });
    expect(runActions("posted")).toMatchObject({ compute: false, post: false, markPaid: true, reopen: true, email: true, remove: false });
    expect(runActions("paid")).toMatchObject({ markPaid: false, reopen: true, email: true, remove: false });
    expect(runActions("cancelled")).toMatchObject({ compute: false, reopen: false, cancel: false, remove: true });
  });
});
