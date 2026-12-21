/**
 * Phase 15d: a school's invoices, choosing a plan, the bank details and the
 * note shown on coming back from the payment page.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";

import {
  BankDetailsBlock,
  InvoiceList,
  PaymentNotice,
  PlanChangeDialog,
} from "@/components/tenants/SubscriptionBilling";
import { ApiError } from "@/lib/api-client";
import {
  bankLines,
  planChangeWhen,
  type MySubscription,
  type Plan,
  type SchoolInvoice,
} from "@/lib/tenants";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: mockReplace, back: jest.fn() }),
}));

const mockRefreshUser = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ refreshUser: mockRefreshUser }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => `d:${iso}`, formatDateTime: (iso: string) => `t:${iso}` }),
}));

const mockOpenPdf = jest.fn();
jest.mock("@/components/exams/files", () => ({
  openPdf: (fetch: () => Promise<Blob>) => mockOpenPdf(fetch),
}));

jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

const mockChangePlan = jest.fn();
const mockPay = jest.fn();
const mockPdf = jest.fn();
const mockGetPayment = jest.fn();
jest.mock("@/lib/tenants", () => ({
  ...jest.requireActual("@/lib/tenants"),
  changeMyPlan: (id: string) => mockChangePlan(id),
  payMyInvoice: (id: string) => mockPay(id),
  myInvoicePdf: (id: string) => mockPdf(id),
  getMyPayment: (ref: string) => mockGetPayment(ref),
}));

function plan(over: Partial<Plan>): Plan {
  return {
    id: "p-basic",
    code: "BASIC",
    name: "Basic",
    description: null,
    active: true,
    public: true,
    sort: 0,
    period_months: 12,
    trial_days: 30,
    base_price: "100.00",
    per_student_price: "5.00",
    max_students: null,
    max_staff: null,
    max_storage_mb: null,
    apps: null,
    schools: 1,
    is_free: false,
    currency: "GHS",
    created_at: null,
    ...over,
  };
}

const BASIC = plan({});
const PLUS = plan({ id: "p-plus", code: "PLUS", name: "Plus", base_price: "300.00" });

function invoice(over: Partial<SchoolInvoice>): SchoolInvoice {
  return {
    id: "inv-1",
    number: "INV/2026/0001",
    date: "2026-12-01",
    due_date: "2026-12-31",
    period_start: "2027-01-01",
    period_end: "2027-12-31",
    plan_name: "Basic",
    students: 12,
    amount: "160.00",
    residual: "160.00",
    currency: "GHS",
    status: "open",
    can_pay: true,
    ...over,
  };
}

function sub(over: Partial<MySubscription>): MySubscription {
  return {
    state: "active",
    state_label: "Active",
    state_reason: null,
    covered_until: "2026-12-31",
    days_left: 11,
    plan: BASIC,
    next_plan: null,
    usage: { students: 12, staff: 3, storage_mb: "1.5", max_students: null, max_staff: null, max_storage_mb: null },
    support_until: null,
    events: [],
    invoices: [],
    plans: [BASIC, PLUS],
    can_pay_online: true,
    bank_details: null,
    exports: [],
    closed_at: null,
    delete_after: null,
    ...over,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
});

describe("lib helpers", () => {
  it("changes a trial's plan at once and anyone else's from the next period", () => {
    expect(planChangeWhen("trial")).toBe("now");
    expect(planChangeWhen("active")).toBe("next_period");
    expect(planChangeWhen("read_only")).toBe("next_period");
  });

  it("lists only the bank lines that are filled in", () => {
    expect(bankLines(null)).toEqual([]);
    expect(
      bankLines({
        bank_name: "First Bank",
        bank_account_name: "  ",
        bank_account_number: "0123",
        bank_branch_code: null,
        bank_swift_code: null,
        payment_instructions: "Use the invoice number",
      }),
    ).toEqual([
      { label: "Bank", value: "First Bank" },
      { label: "Account number", value: "0123" },
    ]);
  });
});

describe("InvoiceList", () => {
  it("opens a PDF and starts paying an open invoice online", async () => {
    mockPay.mockResolvedValue({ reference: "SUB-1", redirect_url: "https://pay.test/x" });
    const assign = jest.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, assign }, writable: true });
    render(<InvoiceList invoices={[invoice({})]} canPayOnline />);

    expect(screen.getByText("INV/2026/0001")).toBeInTheDocument();
    expect(screen.getByText("GHS 160.00")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /PDF/ }));
    await waitFor(() => expect(mockOpenPdf).toHaveBeenCalled());
    await mockOpenPdf.mock.calls[0][0]();
    expect(mockPdf).toHaveBeenCalledWith("inv-1");

    fireEvent.click(screen.getByRole("button", { name: /Pay online/ }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://pay.test/x"));
    expect(mockPay).toHaveBeenCalledWith("inv-1");
  });

  it("says why an invoice can't be paid online", () => {
    render(<InvoiceList invoices={[invoice({ can_pay: false })]} canPayOnline={false} />);
    const pay = screen.getByRole("button", { name: /Pay online/ });
    expect(pay).toBeDisabled();
    expect(pay).toHaveAttribute("title", expect.stringContaining("bank transfer"));
  });

  it("offers no payment for paid invoices or on the operator's page", () => {
    const { rerender } = render(
      <InvoiceList invoices={[invoice({ status: "paid", residual: "0.00", can_pay: false })]} canPayOnline />,
    );
    expect(screen.getByText("Paid")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Pay online/ })).not.toBeInTheDocument();
    rerender(<InvoiceList invoices={[invoice({})]} fetchPdf={() => Promise.resolve(new Blob())} />);
    expect(screen.queryByRole("button", { name: /Pay online/ })).not.toBeInTheDocument();
  });

  it("shows a partly paid invoice's balance", () => {
    render(<InvoiceList invoices={[invoice({ residual: "60.00" })]} canPayOnline />);
    expect(screen.getByText("GHS 60.00 to pay")).toBeInTheDocument();
  });

  it("says when there are none", () => {
    render(<InvoiceList invoices={[]} canPayOnline />);
    expect(screen.getByText("No invoices yet.")).toBeInTheDocument();
  });
});

describe("PlanChangeDialog", () => {
  it("changes from the next period for a paying school", async () => {
    const onClose = jest.fn();
    mockChangePlan.mockResolvedValue(sub({ next_plan: { id: "p-plus", code: "PLUS", name: "Plus" } }));
    render(<PlanChangeDialog sub={sub({})} open onClose={onClose} />);

    expect(screen.getByText(/starts with your next period/)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Change from next period" });
    expect(save).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /Plus/ }));
    fireEvent.click(save);
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(mockChangePlan).toHaveBeenCalledWith("p-plus");
    expect(mockRefreshUser).not.toHaveBeenCalled();
  });

  it("changes at once during a trial, and reloads the school's state", async () => {
    mockChangePlan.mockResolvedValue(sub({ state: "trial", plan: PLUS }));
    render(<PlanChangeDialog sub={sub({ state: "trial" })} open onClose={jest.fn()} />);
    expect(screen.getByText(/starts at once/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Plus/ }));
    fireEvent.click(screen.getByRole("button", { name: "Change plan" }));
    await waitFor(() => expect(mockRefreshUser).toHaveBeenCalled());
  });

  it("shows the server's refusal inside the dialog", async () => {
    mockChangePlan.mockRejectedValue(
      new ApiError("Invalid", 422, "validation_error", {
        fields: { plan_id: "Choose one of the plans offered." },
      }),
    );
    render(<PlanChangeDialog sub={sub({})} open onClose={jest.fn()} />);
    fireEvent.click(screen.getByRole("radio", { name: /Plus/ }));
    fireEvent.click(screen.getByRole("button", { name: "Change from next period" }));
    expect(await screen.findByText("Choose one of the plans offered.")).toBeInTheDocument();
  });

  it("starts on the plan already chosen for the next period", () => {
    render(
      <PlanChangeDialog
        sub={sub({ next_plan: { id: "p-plus", code: "PLUS", name: "Plus" } })}
        open
        onClose={jest.fn()}
      />,
    );
    expect(screen.getByRole("radio", { name: /Plus/ })).toBeChecked();
  });
});

describe("BankDetailsBlock", () => {
  it("shows the details and the instructions", () => {
    render(
      <BankDetailsBlock
        details={{
          bank_name: "First Bank",
          bank_account_name: "Operator Ltd",
          bank_account_number: "0123",
          bank_branch_code: null,
          bank_swift_code: null,
          payment_instructions: "Quote the invoice number.",
        }}
      />,
    );
    expect(screen.getByText("First Bank")).toBeInTheDocument();
    expect(screen.getByText("Operator Ltd")).toBeInTheDocument();
    expect(screen.getByText("Quote the invoice number.")).toBeInTheDocument();
  });

  it("says when there are none", () => {
    render(<BankDetailsBlock details={null} />);
    expect(screen.getByText(/No bank details have been given yet/)).toBeInTheDocument();
  });
});

describe("PaymentNotice", () => {
  const status = {
    reference: "SUB-1",
    description: "Subscription",
    amount: 160,
    charge: 0,
    total: 160,
    currency: "GHS",
    paid_at: null,
    result_label: null,
    credit_amount: 0,
    test_mode: false,
  };

  it("thanks the school for a payment and reloads its state", async () => {
    mockGetPayment.mockResolvedValue({ ...status, status: "paid", result_label: "INV/2026/0001" });
    render(<PaymentNotice reference="SUB-1" />);
    expect(await screen.findByText(/invoice INV\/2026\/0001 is paid/)).toBeInTheDocument();
    await waitFor(() => expect(mockRefreshUser).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(mockReplace).toHaveBeenCalledWith("/settings/subscription");
  });

  it("waits for a pending payment without reloading", async () => {
    mockGetPayment.mockResolvedValue({ ...status, status: "pending" });
    render(<PaymentNotice reference="SUB-1" />);
    expect(await screen.findByText(/Waiting for the payment service/)).toBeInTheDocument();
    expect(mockRefreshUser).not.toHaveBeenCalled();
  });

  it("says when the payment isn't the school's", async () => {
    mockGetPayment.mockRejectedValue(new ApiError("Payment not found.", 404));
    render(<PaymentNotice reference="SUB-X" />);
    expect(await screen.findByText("That payment wasn't found.")).toBeInTheDocument();
  });
});
