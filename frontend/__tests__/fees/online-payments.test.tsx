/**
 * Online fee payment (Phase 10) on the family's side, against a mocked data
 * layer: the money-field checks every amount input shares, the charge a
 * payer bears, the portal's "Pay online" dialog and a bill's pay link.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { PayOnlineDialog } from "@/components/portal/family/PayOnline";
import { PayLinkPage } from "@/components/pay/PayLinkPage";
import * as api from "@/lib/online-payments";
import { amountProblem, chargeFor, padAmount, type PayLinkInfo, type PayOptions } from "@/lib/online-payments";

jest.mock("@/lib/online-payments", () => ({
  ...jest.requireActual("@/lib/online-payments"),
  getPortalPayOptions: jest.fn(),
  startPortalPayment: jest.fn(),
  getPayLink: jest.fn(),
  startPayLink: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({ token: "tok-1" }),
  usePathname: () => "/pay/tok-1",
  useSearchParams: () => new URLSearchParams(),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => `d:${iso}`, formatDateTime: (iso: string) => `dt:${iso}` }),
}));

const getPortalPayOptions = api.getPortalPayOptions as jest.Mock;
const startPortalPayment = api.startPortalPayment as jest.Mock;
const getPayLink = api.getPayLink as jest.Mock;
const startPayLink = api.startPayLink as jest.Mock;

const assign = jest.fn();
const realLocation = window.location;
beforeAll(() => {
  Object.defineProperty(window, "location", { configurable: true, value: { ...realLocation, assign } });
});
afterAll(() => {
  Object.defineProperty(window, "location", { configurable: true, value: realLocation });
});
beforeEach(() => jest.clearAllMocks());

describe("the money-field checks", () => {
  it("refuses what isn't an amount, with a message, and never rewrites it", () => {
    expect(amountProblem("", "Amount")).toBe("Amount is required.");
    expect(amountProblem("15o", "Amount")).toBe("Amount must be an amount, such as 150.00.");
    expect(amountProblem("1,000", "Amount")).toBe("Amount must be an amount, such as 150.00.");
    expect(amountProblem("-5", "Amount")).toBe("Amount can't be negative.");
    expect(amountProblem("12.345", "Amount")).toBe("Amount can have at most 2 decimal places.");
    expect(amountProblem("99999999999", "Amount")).toBe("Amount can be at most 9,999,999,999.99.");
    expect(amountProblem(" 150 ", "Amount")).toBeNull();
    expect(amountProblem(".5", "Amount")).toBeNull();
  });

  it("pads a clean amount to two decimals and leaves anything else as typed", () => {
    expect(padAmount("150")).toBe("150.00");
    expect(padAmount("150.5")).toBe("150.50");
    expect(padAmount(".5")).toBe("0.50");
    expect(padAmount("12.345")).toBe("12.345");
    expect(padAmount("abc")).toBe("abc");
  });

  it("works out the charge so the school receives the full amount when the payer bears it", () => {
    expect(chargeFor(1000, 1.95, true)).toBe(19.89);
    expect(chargeFor(100, 1.95, true)).toBe(1.99);
    expect(chargeFor(1000, 1.95, false)).toBe(0);
    expect(chargeFor(0, 1.95, true)).toBe(0);
  });
});

const OPTIONS: PayOptions = {
  available: true,
  currency: "GHS",
  bills: [
    { id: "b1", number: "INV/2026/0001", description: "Term 1 fees", due_date: "2026-09-30", owed: 600, overdue: true },
    { id: "b2", number: "INV/2026/0007", description: "Bus", due_date: null, owed: 400, overdue: false },
  ],
  total_owed: 1000,
  minimum: 1,
  payer_bears_charge: true,
  charge_percent: 1.95,
  test_mode: true,
  pending: null,
};

describe("Pay online in the portal", () => {
  const openDialog = async (options: PayOptions = OPTIONS) => {
    getPortalPayOptions.mockResolvedValue(options);
    render(<PayOnlineDialog studentId="s1" childName="Ama" onClose={jest.fn()} />);
    await screen.findByText("Term 1 fees");
  };

  it("starts with every bill ticked, follows the ticks until the amount is edited, and shows the charge", async () => {
    await openDialog();
    expect(screen.getByText("Test mode: no real money is taken.")).toBeInTheDocument();
    expect(screen.getByLabelText("Amount (GHS)")).toHaveValue("1000.00");
    expect(screen.getByRole("button", { name: "Pay GHS 1,019.89" })).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("checkbox")[1]);
    expect(screen.getByLabelText("Amount (GHS)")).toHaveValue("600.00");

    fireEvent.change(screen.getByLabelText("Amount (GHS)"), { target: { value: "250" } });
    fireEvent.click(screen.getAllByRole("checkbox")[1]);
    expect(screen.getByLabelText("Amount (GHS)")).toHaveValue("250");
  });

  it("keeps a mistyped amount and says what is wrong, and refuses more than is owed", async () => {
    await openDialog();
    const input = screen.getByLabelText("Amount (GHS)");
    fireEvent.change(input, { target: { value: "-50" } });
    expect(input).toHaveValue("-50");
    fireEvent.click(screen.getByRole("button", { name: /^Pay / }));
    expect(await screen.findByText("Amount can't be negative.")).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "1200" } });
    fireEvent.click(screen.getByRole("button", { name: /^Pay / }));
    expect(await screen.findByText("That is more than is owed on the chosen bills: GHS 1,000.00.")).toBeInTheDocument();
    expect(startPortalPayment).not.toHaveBeenCalled();
  });

  it("sends the ticked bills and the amount, then goes to the payment page", async () => {
    startPortalPayment.mockResolvedValue({ reference: "OP-1", redirect_url: "https://pay.example/OP-1" });
    await openDialog();
    fireEvent.click(screen.getAllByRole("checkbox")[1]);
    fireEvent.click(screen.getByRole("button", { name: "Pay GHS 611.94" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://pay.example/OP-1"));
    expect(startPortalPayment).toHaveBeenCalledWith("s1", { amount: "600.00", bill_ids: ["b1"] });
  });

  it("puts a payment started in the last half hour first, so nobody pays twice by mistake", async () => {
    getPortalPayOptions.mockResolvedValue({
      ...OPTIONS,
      pending: {
        reference: "OP-9",
        status: "pending",
        description: "Fees",
        amount: 600,
        charge: 11.94,
        total: 611.94,
        currency: "GHS",
        paid_at: null,
        result_label: null,
        credit_amount: 0,
        test_mode: true,
      },
    });
    render(<PayOnlineDialog studentId="s1" childName="Ama" onClose={jest.fn()} />);
    const el = await screen.findByText(/was started in the last half hour/);
    expect(el).toHaveTextContent(
      "A payment of GHS 611.94 was started in the last half hour and isn't finished.",
    );
    expect(screen.getByRole("link", { name: "Check that payment" })).toHaveAttribute("href", "/portal/payments/OP-9?student=s1");
    fireEvent.click(screen.getByRole("button", { name: "Start a new payment" }));
    expect(screen.getByLabelText("Amount (GHS)")).toBeInTheDocument();
  });

  it("says so when paying online is off or nothing is owed", async () => {
    getPortalPayOptions.mockResolvedValue({ ...OPTIONS, available: false });
    const { unmount } = render(<PayOnlineDialog studentId="s1" childName="Ama" onClose={jest.fn()} />);
    expect(await screen.findByText(/Paying online isn.t available at the moment/)).toBeInTheDocument();
    unmount();
    getPortalPayOptions.mockResolvedValue({ ...OPTIONS, bills: [] });
    render(<PayOnlineDialog studentId="s1" childName="Ama" onClose={jest.fn()} />);
    expect(await screen.findByText("Nothing is owed at the moment.")).toBeInTheDocument();
  });
});

const LINK: PayLinkInfo = {
  state: "open",
  school: "Sunrise School",
  logo_url: null,
  student: "Ama Mensah",
  bill_number: "INV/2026/0001",
  description: "Term 1 fees",
  due_date: "30/09/2026",
  owed: 600,
  currency: "GHS",
  minimum: 1,
  payer_bears_charge: false,
  charge_percent: 1.95,
  test_mode: false,
};

describe("a bill's pay link", () => {
  it("shows the bill, takes part of it and an email, and goes to the payment page", async () => {
    getPayLink.mockResolvedValue({ ok: true, data: LINK });
    startPayLink.mockResolvedValue({ ok: true, data: { reference: "OP-2", redirect_url: "https://pay.example/OP-2" } });
    render(<PayLinkPage />);
    expect(await screen.findByText("Fees for Ama Mensah")).toBeInTheDocument();
    expect(screen.getByText("30/09/2026")).toBeInTheDocument();
    expect(screen.queryByText(/Test mode/)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Amount (GHS)"), { target: { value: "200" } });
    fireEvent.change(screen.getByLabelText(/Email for the receipt/), { target: { value: "efua@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Pay GHS 200.00" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://pay.example/OP-2"));
    expect(startPayLink).toHaveBeenCalledWith("tok-1", { amount: "200", email: "efua@example.com" });
  });

  it("puts the server's messages under their fields", async () => {
    getPayLink.mockResolvedValue({ ok: true, data: LINK });
    startPayLink.mockResolvedValue({
      ok: false,
      failure: { status: 422, message: "Check the form.", fields: { email: "Email is not an email address." } },
    });
    render(<PayLinkPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Pay GHS 600.00" }));
    expect(await screen.findByText("Email is not an email address.")).toBeInTheDocument();
    expect(screen.queryByText("Check the form.")).not.toBeInTheDocument();
  });

  it("says when the bill is paid, cancelled, or the link is bad", async () => {
    getPayLink.mockResolvedValue({ ok: true, data: { ...LINK, state: "paid" } });
    const { unmount } = render(<PayLinkPage />);
    expect(await screen.findByText("This bill has been paid in full. Thank you.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Pay / })).not.toBeInTheDocument();
    unmount();

    getPayLink.mockResolvedValue({ ok: false, failure: { status: 400, message: "This pay link has expired.", fields: {} } });
    render(<PayLinkPage />);
    expect(await screen.findByText("This link can't be used")).toBeInTheDocument();
    expect(screen.getByText("This pay link has expired.")).toBeInTheDocument();
  });
});
