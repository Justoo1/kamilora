/**
 * The budget form against a mocked data layer: the account picker offers
 * only income and expense accounts, problems are listed before sending, the
 * whole budget is sent at once, an approved budget is read-only, and setting
 * it back to draft needs a reason.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { BudgetForm } from "@/app/(dashboard)/accounting/budgets/components/BudgetForm";
import * as accounting from "@/lib/accounting";
import * as api from "@/lib/budgets";

const PERMS = new Set<string>();
const mockParams: { id?: string } = {};
const push = jest.fn();

jest.mock("@/lib/budgets", () => ({
  ...jest.requireActual("@/lib/budgets"),
  getBudget: jest.fn(),
  createBudget: jest.fn(),
  updateBudget: jest.fn(),
  approveBudget: jest.fn(),
  resetBudgetToDraft: jest.fn(),
  cancelBudget: jest.fn(),
  deleteBudget: jest.fn(),
  duplicateBudget: jest.fn(),
}));
jest.mock("@/lib/accounting", () => ({
  ...jest.requireActual("@/lib/accounting"),
  fetchAccounts: jest.fn(),
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn(), back: jest.fn() }),
  useParams: () => mockParams,
  usePathname: () => "/accounting/budgets/new",
  useSearchParams: () => new URLSearchParams(),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "UTC" },
    defaultCurrency: "GHS",
    formatDate: (s: string) => s,
    formatDateTime: (s: string) => s,
  }),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: PERMS.has("read"),
    canCreate: PERMS.has("create"),
    canUpdate: PERMS.has("update"),
    canDelete: PERMS.has("delete"),
    canSeePersonalData: false,
    has: (action: string) => PERMS.has(action),
  }),
}));

const createBudget = api.createBudget as jest.Mock;
const getBudget = api.getBudget as jest.Mock;
const resetBudgetToDraft = api.resetBudgetToDraft as jest.Mock;
const fetchAccounts = accounting.fetchAccounts as jest.Mock;

const ACCOUNTS = [
  { id: "cash", code: "1000", name: "Cash", type: "asset", is_active: true, is_reconcilable: true },
  { id: "fees", code: "4000", name: "Tuition Fees", type: "income", is_active: true, is_reconcilable: false },
  { id: "sal", code: "5000", name: "Salaries", type: "expense", is_active: true, is_reconcilable: false },
];

const APPROVED: api.Budget = {
  id: "b1",
  name: "Operating 2026",
  date_from: "2026-01-01",
  date_to: "2026-12-31",
  state: "approved",
  notes: null,
  line_count: 1,
  total_income: "0",
  total_expense: "500.00",
  updated_at: null,
  created_at: null,
  lines: [
    {
      id: "l1",
      account_id: "sal",
      account_code: "5000",
      account_name: "Salaries",
      account_type: "expense",
      account_active: true,
      amount: "500.00",
      note: null,
    },
  ],
};

/** Open a row's account picker and pick an option by its label. */
function pickAccount(row: number, label: string) {
  fireEvent.click(screen.getByLabelText(`Account of row ${row}`));
  fireEvent.mouseDown(screen.getByText(label, { selector: "li > span" }));
}

beforeEach(() => {
  jest.clearAllMocks();
  delete mockParams.id;
  PERMS.clear();
  ["read", "create", "update", "approve"].forEach((p) => PERMS.add(p));
  fetchAccounts.mockResolvedValue(ACCOUNTS);
});

it("offers only income and expense accounts", async () => {
  render(<BudgetForm />);
  fireEvent.click(await screen.findByRole("button", { name: /Add line/ }));
  await waitFor(() => expect(fetchAccounts).toHaveBeenCalled());
  fireEvent.click(screen.getByLabelText("Account of row 1"));
  expect(await screen.findByText("4000 · Tuition Fees (Income)", { selector: "li > span" })).toBeInTheDocument();
  expect(screen.getByText("5000 · Salaries (Expense)", { selector: "li > span" })).toBeInTheDocument();
  expect(screen.queryByText(/1000 · Cash/)).not.toBeInTheDocument();
});

it("lists every problem at once, then sends the whole budget", async () => {
  createBudget.mockImplementation(async (body) => ({ ...APPROVED, ...body, id: "new", state: "draft", lines: [] }));
  render(<BudgetForm />);
  await waitFor(() => expect(fetchAccounts).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: /Add line/ }));
  fireEvent.click(screen.getByRole("button", { name: /Add line/ }));
  fireEvent.click(screen.getByRole("button", { name: "Create" }));

  expect(await screen.findByText("Name is required.")).toBeInTheDocument();
  expect(screen.getByText("Row 1: Account is required.")).toBeInTheDocument();
  expect(screen.getByText("Row 2: Amount is required.")).toBeInTheDocument();
  expect(createBudget).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "  Plan 2027 " } });
  fireEvent.change(screen.getByLabelText(/^Start date/), { target: { value: "2027-01-01" } });
  fireEvent.change(screen.getByLabelText(/^End date/), { target: { value: "2027-12-31" } });
  pickAccount(1, "4000 · Tuition Fees (Income)");
  pickAccount(2, "5000 · Salaries (Expense)");
  fireEvent.change(screen.getByLabelText("Amount of row 1"), { target: { value: "12000.555" } });
  fireEvent.change(screen.getByLabelText("Amount of row 2"), { target: { value: "-800" } });
  fireEvent.change(screen.getByLabelText("Note of row 2"), { target: { value: " Staff " } });

  // Extra decimals and the minus sign are refused as typed, not later.
  expect(screen.getByLabelText("Amount of row 1")).toHaveValue("12000.55");
  expect(screen.getByLabelText("Amount of row 2")).toHaveValue("800");

  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  await waitFor(() =>
    expect(createBudget).toHaveBeenCalledWith({
      name: "Plan 2027",
      date_from: "2027-01-01",
      date_to: "2027-12-31",
      notes: null,
      lines: [
        { account_id: "fees", amount: "12000.55", note: null },
        { account_id: "sal", amount: "800", note: "Staff" },
      ],
    }),
  );
  await waitFor(() => expect(push).toHaveBeenCalledWith("/accounting/budgets/new"));
});

it("refuses an end date before the start date", async () => {
  render(<BudgetForm />);
  fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: "Backwards" } });
  fireEvent.change(screen.getByLabelText(/^Start date/), { target: { value: "2027-06-01" } });
  fireEvent.change(screen.getByLabelText(/^End date/), { target: { value: "2027-05-01" } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  expect(await screen.findByText("End date must be on or after Start date.")).toBeInTheDocument();
  expect(createBudget).not.toHaveBeenCalled();
});

it("shows an approved budget read-only and needs a reason to set it back to draft", async () => {
  mockParams.id = "b1";
  getBudget.mockResolvedValue(APPROVED);
  resetBudgetToDraft.mockResolvedValue({ ...APPROVED, state: "draft" });
  render(<BudgetForm />);

  expect(await screen.findByText(/Approved budgets are locked/)).toBeInTheDocument();
  expect(screen.getByLabelText("Amount of row 1")).toBeDisabled();
  expect(screen.queryByRole("button", { name: /Add line/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Set back to draft" }));
  const modal = await screen.findByRole("dialog");
  fireEvent.click(within(modal).getByRole("button", { name: "Set back to draft" }));
  expect(await screen.findByText("Reason is required.")).toBeInTheDocument();
  expect(resetBudgetToDraft).not.toHaveBeenCalled();

  fireEvent.change(within(modal).getByLabelText(/^Reason/), { target: { value: " Board cut " } });
  fireEvent.click(within(modal).getByRole("button", { name: "Set back to draft" }));
  await waitFor(() => expect(resetBudgetToDraft).toHaveBeenCalledWith("b1", "Board cut"));
  await waitFor(() => expect(screen.getByLabelText("Amount of row 1")).not.toBeDisabled());
});

it("hides the state actions from a Budget User", async () => {
  PERMS.clear();
  PERMS.add("read");
  mockParams.id = "b1";
  getBudget.mockResolvedValue({ ...APPROVED, state: "draft" });
  render(<BudgetForm />);
  expect(await screen.findByRole("button", { name: "Back" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
  expect(screen.getByLabelText("Amount of row 1")).toBeDisabled();
});
