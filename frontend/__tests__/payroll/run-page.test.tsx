/**
 * A pay run's page (`/payroll/runs/[id]`) against a mocked API.
 *
 * What payroll relies on: Post is disabled with the reasons listed while
 * anything blocks it, and confirms before posting; the actions follow the
 * run's state and the user's verbs (a Payroll Manager computes but can't
 * post, pay or reopen); reopening needs a reason; the totals row adds up.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { RunPage } from "@/components/payroll/RunPage";
import type { Run } from "@/lib/payroll";

const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/payroll/runs/run-1"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
  useParams: jest.fn(() => ({ id: "run-1" })),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ settings: { timezone: "UTC" }, formatDate: (s: string) => s, formatDateTime: (s: string) => s }),
}));

const ADMIN = ["read", "create", "update", "compute", "delete", "configure", "post", "pay", "reopen"];
let mockPermissions = ADMIN;
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u",
        email: "e",
        full_name: "n",
        is_admin: false,
        groups: [{ app_name: "hr_payroll", permissions: mockPermissions }],
      },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));

jest.mock("@/lib/api-client", () => ({
  ...jest.requireActual("@/lib/api-client"),
  apiClient: { get: jest.fn(), post: jest.fn(), patch: jest.fn(), delete: jest.fn(), getBlob: jest.fn() },
}));

import { ApiError, apiClient } from "@/lib/api-client";

const get = apiClient.get as jest.Mock;
const post = apiClient.post as jest.Mock;

const TOTALS = {
  employees: 2,
  basic: 5000,
  allowances: 500,
  gross: 5500,
  employee_ssnit: 275,
  before_tax_deductions: 100,
  taxable_income: 4925,
  paye: 643.38,
  after_tax_deductions: 150,
  net: 4331.62,
  employer_ssnit: 650,
  tier1: 675,
  tier2: 250,
};

function run(overrides: Partial<Run> = {}): Run {
  return {
    id: "run-1",
    title: "Payroll February 2026",
    period: "2026-02-01",
    pay_date: "2026-02-27",
    state: "draft",
    notes: null,
    computed_at: "2026-02-20T10:00:00Z",
    computed_by: { id: "u", name: "Akosua" },
    posted_at: null,
    posted_by: null,
    paid_on: null,
    paid_by: null,
    payment_journal: null,
    move: null,
    payment_move: null,
    tax_band_set: { id: "b", name: "GRA monthly bands 2024" },
    rates: { ssnit_enabled: true, paye_enabled: true, employee_rate: "5.50", employer_rate: "13.00", tier1_rate: "13.50", tier2_rate: "5.00", cap: null },
    totals: TOTALS,
    payslips: [
      {
        id: "s1",
        employee: { id: "e1", name: "Ama Owusu" },
        employee_number: "E1",
        department: null,
        payment_method: "bank",
        basic_salary: 3000,
        total_allowances: 0,
        gross_pay: 3000,
        employee_ssnit: 165,
        paye: 386.88,
        other_deductions: 0,
        net_pay: 2448.12,
        employer_ssnit: 390,
        emailed_at: null,
        has_email: true,
      },
      {
        id: "s2",
        employee: { id: "e2", name: "Kofi Mensah" },
        employee_number: "E2",
        department: "Finance",
        payment_method: "mobile_money",
        basic_salary: 2000,
        total_allowances: 500,
        gross_pay: 2500,
        employee_ssnit: 110,
        paye: 256.5,
        other_deductions: 250,
        net_pay: 1883.5,
        employer_ssnit: 260,
        emailed_at: null,
        has_email: false,
      },
    ],
    post_problems: [],
    emails_enabled: true,
    currency: "GHS",
    ...overrides,
  };
}

function serve(r: Run) {
  get.mockImplementation((path: string) => {
    if (path === "/payroll/runs/run-1") return Promise.resolve(r);
    if (path === "/payroll/options") {
      return Promise.resolve({
        accounts: [],
        journals: [],
        payment_journals: [{ id: "j-bank", code: "BNK", name: "Bank", type: "bank" }],
      });
    }
    return Promise.reject(new Error(`unexpected GET ${path}`));
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ADMIN;
});

it("shows the payslips with a totals row", async () => {
  serve(run());
  render(<RunPage />);
  await screen.findByText("Ama Owusu");
  expect(screen.getByText("Kofi Mensah")).toBeInTheDocument();
  expect(screen.getByText("No email address")).toBeInTheDocument();
  const totals = screen.getByTestId("run-totals");
  expect(totals).toHaveTextContent("Total (2 employees)");
  expect(totals).toHaveTextContent("5,500.00");
  expect(totals).toHaveTextContent("4,331.62");
  expect(totals).toHaveTextContent("250.00"); // other deductions 100 + 150
});

it("disables Post and lists what blocks it", async () => {
  serve(run({ post_problems: ["Choose the payroll journal in Payroll → Settings."] }));
  render(<RunPage />);
  await screen.findByText("Ama Owusu");
  const postButton = screen.getByRole("button", { name: "Post" });
  expect(postButton).toBeDisabled();
  expect(postButton.getAttribute("title")).toContain("Choose the payroll journal");
  expect(screen.getByTestId("post-problems")).toHaveTextContent("Choose the payroll journal");
});

it("confirms before posting", async () => {
  serve(run());
  post.mockResolvedValue(run({ state: "posted", move: { id: "m1", name: "MISC/2026/0001", date: "2026-02-27" } }));
  render(<RunPage />);
  await screen.findByText("Ama Owusu");
  fireEvent.click(screen.getByRole("button", { name: "Post" }));
  expect(await screen.findByText("Post Payroll February 2026?")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  const buttons = screen.getAllByRole("button", { name: "Post" });
  fireEvent.click(buttons[buttons.length - 1]);
  await waitFor(() => expect(post).toHaveBeenCalledWith("/payroll/runs/run-1/post", {}));
});

it("lets a Payroll Manager compute but not post, cancel or delete", async () => {
  mockPermissions = ["read", "create", "update", "compute"];
  serve(run());
  render(<RunPage />);
  await screen.findByText("Ama Owusu");
  expect(screen.getByRole("button", { name: "Compute again" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Post" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
});

it("shows a posted run read-only, with Mark paid and Reopen for an admin", async () => {
  serve(run({ state: "posted", move: { id: "m1", name: "MISC/2026/0001", date: "2026-02-27" } }));
  render(<RunPage />);
  await screen.findByText("Ama Owusu");
  expect(screen.queryByRole("button", { name: /Compute/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "Post" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  expect(screen.getByRole("button", { name: "Mark paid" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Email payslips" })).toBeInTheDocument();
  expect(screen.getByText("Journal entry MISC/2026/0001")).toBeInTheDocument();
});

it("needs a reason to reopen", async () => {
  serve(run({ state: "paid", paid_on: "2026-02-27", move: { id: "m1", name: "MISC/2026/0001", date: "2026-02-27" } }));
  post.mockResolvedValue(run());
  render(<RunPage />);
  await screen.findByText("Ama Owusu");
  fireEvent.click(screen.getByRole("button", { name: "Reopen" }));
  const dialogButtons = await screen.findAllByRole("button", { name: "Reopen" });
  fireEvent.click(dialogButtons[dialogButtons.length - 1]);
  expect(await screen.findByText("Reason is required.")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Loan was wrong" } });
  fireEvent.click(dialogButtons[dialogButtons.length - 1]);
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith("/payroll/runs/run-1/reopen", { reason: "Loan was wrong" }),
  );
});

it("shows the server's refusal when computing fails", async () => {
  serve(run({ payslips: [], totals: { ...TOTALS, employees: 0 } }));
  post.mockRejectedValue(new ApiError("Net pay would be negative for Yaw Boateng (-1,111.13).", 409));
  render(<RunPage />);
  fireEvent.click(await screen.findByRole("button", { name: "Compute payslips" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Yaw Boateng (-1,111.13)");
});
