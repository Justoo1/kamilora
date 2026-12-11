import * as XLSX from "xlsx";
import type {
  BalanceSheetReport,
  ProfitAndLossReport,
  GeneralLedgerReportResponse,
  CashFlowReport,
  TrialBalanceReport,
  PartnerAgeingReport,
  PartnerLedgerReport,
} from "./accounting";

function download(wb: XLSX.WorkBook, filename: string) {
  XLSX.writeFile(wb, filename);
}

function makeWb(ws: XLSX.WorkSheet, sheetName: string): XLSX.WorkBook {
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, sheetName);
  return wb;
}

export function exportBalanceSheetToExcel(data: BalanceSheetReport, companyName: string) {
  const rows: (string | number | null)[][] = [
    [companyName],
    ["Balance Sheet"],
    ["As of:", data.as_of_date],
    [],
  ];

  const subSection = (title: string, sec: BalanceSheetReport["current_assets"]) => {
    if (sec.accounts.length === 0) return;
    rows.push([title]);
    for (const a of sec.accounts) rows.push([a.account_code, a.account_name, Number(a.balance)]);
    rows.push(["", `Total ${title}`, Number(sec.total)]);
  };

  rows.push(["ASSETS"]);
  subSection("Current Assets", data.current_assets);
  subSection("Non-Current Assets", data.non_current_assets);
  rows.push(["", "Total Assets", Number(data.total_assets)]);
  rows.push([]);

  rows.push(["LIABILITIES"]);
  subSection("Current Liabilities", data.current_liabilities);
  subSection("Non-Current Liabilities", data.non_current_liabilities);
  rows.push(["", "Total Liabilities", Number(data.total_liabilities)]);
  rows.push([]);

  rows.push(["EQUITY"]);
  for (const a of data.equity.accounts) {
    rows.push([a.account_code, a.account_name, Number(a.balance)]);
  }
  rows.push(["", "Current Year Earnings", Number(data.current_year_earnings)]);
  rows.push(["", "Total Equity", Number(data.total_equity)]);
  rows.push([]);
  rows.push(["", "Total Liabilities + Equity", Number(data.total_liabilities_and_equity)]);

  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws["!cols"] = [{ wch: 12 }, { wch: 40 }, { wch: 16 }];
  download(makeWb(ws, "Balance Sheet"), `balance-sheet-${data.as_of_date}.xlsx`);
}

export function exportProfitAndLossToExcel(data: ProfitAndLossReport, companyName: string) {
  const rows: (string | number | null)[][] = [
    [companyName],
    ["Profit & Loss"],
    ["Period:", `${data.date_from} to ${data.date_to}`],
    [],
  ];

  const section = (
    title: string,
    sec: ProfitAndLossReport["operating_revenue"],
    totalLabel: string,
  ) => {
    if (sec.accounts.length === 0) return;
    rows.push([title.toUpperCase()]);
    rows.push(["Code", "Account", "Amount"]);
    for (const a of sec.accounts) rows.push([a.account_code, a.account_name, Number(a.balance)]);
    rows.push(["", totalLabel, Number(sec.total)]);
    rows.push([]);
  };
  const subtotal = (label: string, value: number) => {
    rows.push(["", label, Number(value)]);
    rows.push([]);
  };

  const hasOther =
    data.other_income.accounts.length > 0 || data.other_expenses.accounts.length > 0;
  const hasTax = data.income_tax.accounts.length > 0;

  section("Operating Revenue", data.operating_revenue, "Total Operating Revenue");
  section("Cost of Goods Sold", data.cost_of_sales, "Total Cost of Goods Sold");
  subtotal("Gross Profit", data.gross_profit);
  section("Operating Expenses", data.operating_expenses, "Total Operating Expenses");
  subtotal("Operating Income", data.operating_income);
  if (hasOther) {
    section("Other Income", data.other_income, "Total Other Income");
    section("Other Expenses", data.other_expenses, "Total Other Expenses");
  }
  if (hasOther || hasTax) subtotal("Income Before Tax", data.income_before_tax);
  section("Income Tax", data.income_tax, "Total Income Tax");
  rows.push(["", "Net Profit", Number(data.net_profit)]);

  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws["!cols"] = [{ wch: 12 }, { wch: 40 }, { wch: 16 }];
  download(makeWb(ws, "Profit & Loss"), `profit-and-loss-${data.date_from}-${data.date_to}.xlsx`);
}

export function exportGeneralLedgerToExcel(data: GeneralLedgerReportResponse, companyName: string) {
  const rows: (string | number | null)[][] = [
    [companyName],
    ["General Ledger"],
    ["Period:", `${data.date_from} to ${data.date_to}`],
    [],
  ];

  for (const account of data.accounts) {
    rows.push([`${account.account_code}  ${account.account_name}`]);
    rows.push(["Date", "Entry", "Partner", "Description", "Debit", "Credit", "Balance"]);
    rows.push(["Opening Balance", "", "", "", "", "", Number(account.opening_balance)]);
    for (const line of account.lines) {
      rows.push([
        line.date,
        line.move_name,
        line.partner_name ?? "",
        line.description ?? "",
        Number(line.debit),
        Number(line.credit),
        Number(line.balance),
      ]);
    }
    rows.push(["Period Total", "", "", "", Number(account.total_debit), Number(account.total_credit), ""]);
    rows.push(["Closing Balance", "", "", "", "", "", Number(account.closing_balance)]);
    rows.push([]);
  }

  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws["!cols"] = [{ wch: 14 }, { wch: 18 }, { wch: 22 }, { wch: 30 }, { wch: 14 }, { wch: 14 }, { wch: 14 }];
  download(makeWb(ws, "General Ledger"), `general-ledger-${data.date_from}-${data.date_to}.xlsx`);
}

export function exportCashFlowToExcel(data: CashFlowReport, companyName: string) {
  const sectionRows: (string | number | null)[][] = [];
  for (const section of data.sections) {
    sectionRows.push([section.label.toUpperCase()]);
    for (const line of section.lines) {
      sectionRows.push([`  ${line.account_code} — ${line.account_name}`, Number(line.amount)]);
    }
    sectionRows.push([`Total ${section.label}`, Number(section.total)]);
    sectionRows.push([]);
  }

  const rows: (string | number | null)[][] = [
    [companyName],
    ["Cash Flow Statement"],
    ["Period:", `${data.date_from} to ${data.date_to}`],
    [],
    ["Opening Cash Balance", Number(data.opening_cash_balance)],
    [],
    ...sectionRows,
    ["Net Cash Change", Number(data.net_cash_change)],
    ["Closing Cash Balance", Number(data.closing_cash_balance)],
  ];

  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws["!cols"] = [{ wch: 44 }, { wch: 18 }];
  download(makeWb(ws, "Cash Flow"), `cash-flow-${data.date_from}-${data.date_to}.xlsx`);
}

export function exportTrialBalanceToExcel(data: TrialBalanceReport, companyName: string) {
  const rows: (string | number | null)[][] = [
    [companyName],
    ["Trial Balance"],
    ["Period:", `${data.date_from} to ${data.date_to}`],
    [],
    ["Code", "Account", "Op. Debit", "Op. Credit", "Period Debit", "Period Credit", "Cl. Debit", "Cl. Credit"],
    ...data.accounts.map((a) => [
      a.account_code,
      a.account_name,
      Number(a.opening_debit),
      Number(a.opening_credit),
      Number(a.period_debit),
      Number(a.period_credit),
      Number(a.closing_debit),
      Number(a.closing_credit),
    ]),
    [
      "",
      "Totals",
      Number(data.totals.opening_debit),
      Number(data.totals.opening_credit),
      Number(data.totals.period_debit),
      Number(data.totals.period_credit),
      Number(data.totals.closing_debit),
      Number(data.totals.closing_credit),
    ],
  ];

  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws["!cols"] = [{ wch: 10 }, { wch: 36 }, { wch: 13 }, { wch: 13 }, { wch: 13 }, { wch: 13 }, { wch: 13 }, { wch: 13 }];
  download(makeWb(ws, "Trial Balance"), `trial-balance-${data.date_from}-${data.date_to}.xlsx`);
}

export function exportPartnerAgeingToExcel(data: PartnerAgeingReport, companyName: string) {
  const title = data.report_type === "payable" ? "Aged Payable" : "Aged Receivable";
  const rows: (string | number | null)[][] = [
    [companyName],
    [title],
    ["As of:", data.as_of_date],
    [],
    ["Partner", "Current", "1–30 days", "31–60 days", "61–90 days", "91+ days", "Total"],
    ...data.partners.map((r) => [
      r.partner_name,
      Number(r.current),
      Number(r.bucket_1_30),
      Number(r.bucket_31_60),
      Number(r.bucket_61_90),
      Number(r.bucket_91_plus),
      Number(r.total),
    ]),
    [
      "Total",
      Number(data.totals.current),
      Number(data.totals.bucket_1_30),
      Number(data.totals.bucket_31_60),
      Number(data.totals.bucket_61_90),
      Number(data.totals.bucket_91_plus),
      Number(data.totals.total),
    ],
  ];

  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws["!cols"] = [{ wch: 36 }, { wch: 13 }, { wch: 13 }, { wch: 13 }, { wch: 13 }, { wch: 13 }, { wch: 14 }];
  const slug = data.report_type === "payable" ? "aged-payable" : "aged-receivable";
  download(makeWb(ws, title), `${slug}-${data.as_of_date}.xlsx`);
}

export function exportPartnerLedgerToExcel(data: PartnerLedgerReport, companyName: string) {
  const rows: (string | number | null)[][] = [
    [companyName],
    ["Partner Ledger"],
    ["Period:", `${data.date_from} to ${data.date_to}`],
    [],
  ];

  for (const partner of data.partners) {
    rows.push([`PARTNER: ${partner.partner_name}`]);
    rows.push(["Date", "Entry", "Journal", "Account", "Description", "Debit", "Credit", "Balance"]);
    rows.push(["Opening Balance", "", "", "", "", "", "", Number(partner.opening_balance)]);
    for (const line of partner.lines) {
      rows.push([
        line.date,
        line.move_name,
        line.journal_name,
        line.account_code,
        line.description ?? "",
        Number(line.debit),
        Number(line.credit),
        Number(line.balance),
      ]);
    }
    rows.push([
      `Total ${partner.partner_name}`,
      "", "", "", "",
      Number(partner.total_debit),
      Number(partner.total_credit),
      Number(partner.closing_balance),
    ]);
    rows.push([]);
  }

  const ws = XLSX.utils.aoa_to_sheet(rows);
  ws["!cols"] = [{ wch: 14 }, { wch: 16 }, { wch: 14 }, { wch: 12 }, { wch: 28 }, { wch: 13 }, { wch: 13 }, { wch: 14 }];
  download(makeWb(ws, "Partner Ledger"), `partner-ledger-${data.date_from}-${data.date_to}.xlsx`);
}
