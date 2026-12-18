/**
 * The family's own status page on the school's site: what it shows for an
 * application, and what it says when the link leads to none. (The page
 * itself is an async server component; these are the two things it draws.)
 */

import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { StatusNotFound, StatusView } from "@/components/admissions/public/StatusView";
import type { PublicFee, PublicStatus } from "@/lib/admissions";
import * as opay from "@/lib/online-payments";

jest.mock("@/lib/online-payments", () => ({
  ...jest.requireActual("@/lib/online-payments"),
  startApplicationFee: jest.fn(),
}));
const mockRefresh = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: mockRefresh, push: jest.fn(), replace: jest.fn() }),
}));
const startApplicationFee = opay.startApplicationFee as jest.Mock;

const STATUS: PublicStatus = {
  reference: "APP-2027-0042",
  child_name: "Ama Owusu",
  grade_level: "Grade 2",
  intake: "2027/28 academic year",
  status: "under_review",
  status_label: "Being reviewed",
  message: "The school is looking at the application. You will hear from us by email.",
  note: null,
  submitted_on: "2027-02-15",
  updated_on: null,
  fee: null,
};

it("shows where the application stands", () => {
  const { container } = render(<StatusView status={STATUS} token="secret" />);
  expect(screen.getByRole("heading", { level: 1, name: "Application APP-2027-0042" })).toBeInTheDocument();
  expect(screen.getByText("Ama Owusu")).toBeInTheDocument();
  expect(screen.getByText("Grade 2")).toBeInTheDocument();
  expect(screen.getByText("2027/28 academic year")).toBeInTheDocument();
  expect(screen.getByText("Being reviewed")).toBeInTheDocument();
  expect(screen.getByText("The school is looking at the application. You will hear from us by email.")).toBeInTheDocument();
  expect(container).toHaveTextContent("Sent on 15 February 2027.");
  expect(container).not.toHaveTextContent("Updated on");
  expect(screen.queryByText("Message from the school")).not.toBeInTheDocument();
  expect(screen.getByText(/Keep the link to this page private/)).toBeInTheDocument();
  // The label the school chose for families, never the stored value.
  expect(container).not.toHaveTextContent("under_review");
});

it("shows the school's message and when the application last moved", () => {
  const { container } = render(
    <StatusView
      token="secret"
      status={{
        ...STATUS,
        status: "offered",
        status_label: "Place offered",
        note: "Please come to the office by Friday.\nBring the birth certificate.",
        updated_on: "2027-03-02",
        intake: null,
      }}
    />,
  );
  expect(screen.getByText("Place offered")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Message from the school" })).toBeInTheDocument();
  const note = screen.getByText(/Please come to the office by Friday\./);
  expect(note).toHaveTextContent("Bring the birth certificate.");
  expect(note).toHaveClass("ws-apply-pre");
  expect(container).toHaveTextContent("Sent on 15 February 2027. Updated on 2 March 2027.");
  expect(screen.queryByText("Intake")).not.toBeInTheDocument();
});

it("says so when the link leads to no application", () => {
  render(<StatusNotFound />);
  expect(
    screen.getByText("We couldn't find that application. Check the link in the email the school sent you."),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to the home page" })).toHaveAttribute("href", "/");
});

it("asks the family to try again when the records can't be reached", () => {
  render(<StatusNotFound unavailable />);
  expect(screen.getByText("We can't show this application right now. Open the link again in a few minutes.")).toBeInTheDocument();
  expect(screen.queryByText(/We couldn't find that application/)).not.toBeInTheDocument();
});

// ── The application fee (Phase 10) ───────────────────────────────────────────

describe("the application fee", () => {
  const FEE: PublicFee = {
    state: "unpaid",
    amount: 150,
    currency: "GHS",
    can_pay_online: true,
    test_mode: false,
    payer_bears_charge: true,
    charge_percent: 1.95,
    payment: null,
  };
  const show = (fee: Partial<PublicFee>) =>
    render(<StatusView token="secret" status={{ ...STATUS, fee: { ...FEE, ...fee } }} />);

  const assign = jest.fn();
  const realLocation = window.location;
  beforeAll(() => {
    Object.defineProperty(window, "location", { configurable: true, value: { ...realLocation, assign } });
  });
  afterAll(() => {
    Object.defineProperty(window, "location", { configurable: true, value: realLocation });
  });
  beforeEach(() => jest.clearAllMocks());

  it("says nothing about a fee when the school asks none", () => {
    render(<StatusView token="secret" status={STATUS} />);
    expect(screen.queryByText("Application fee")).not.toBeInTheDocument();
  });

  it("asks for an unpaid fee, with the charge on top, and goes to the payment page", async () => {
    startApplicationFee.mockResolvedValue({ ok: true, data: { reference: "OP-1", redirect_url: "https://pay.example/OP-1" } });
    show({});
    expect(
      screen.getByText(/This school asks for an application fee of GHS 150\.00\./),
    ).toHaveTextContent("A payment charge of GHS 2.99 is added when you pay online.");
    expect(screen.queryByText(/Test mode/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pay GHS 152.99" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://pay.example/OP-1"));
    expect(startApplicationFee).toHaveBeenCalledWith({ ref: "APP-2027-0042", token: "secret", email: null });
  });

  it("asks for an email when the school has none for the receipt", async () => {
    startApplicationFee
      .mockResolvedValueOnce({
        ok: false,
        failure: { status: 422, message: "Check the form.", fields: { email: "Enter an email address for the payment receipt." } },
      })
      .mockResolvedValueOnce({ ok: true, data: { reference: "OP-2", redirect_url: "https://pay.example/OP-2" } });
    show({ payer_bears_charge: false });
    fireEvent.click(screen.getByRole("button", { name: "Pay GHS 150.00" }));
    expect(await screen.findByText("Enter an email address for the payment receipt.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Email for the receipt/), { target: { value: "ama@example.org" } });
    expect(screen.queryByText("Enter an email address for the payment receipt.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pay GHS 150.00" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://pay.example/OP-2"));
    expect(startApplicationFee).toHaveBeenLastCalledWith({ ref: "APP-2027-0042", token: "secret", email: "ama@example.org" });
  });

  it("shows a message no field owns", async () => {
    startApplicationFee.mockResolvedValue({
      ok: false,
      failure: { status: 409, message: "There is no application fee to pay.", fields: {} },
    });
    show({});
    fireEvent.click(screen.getByRole("button", { name: /^Pay / }));
    expect(await screen.findByRole("alert")).toHaveTextContent("There is no application fee to pay.");
  });

  it("thanks the family for a paid fee and says when one was waived", () => {
    const { unmount } = show({ state: "paid", can_pay_online: false });
    expect(screen.getByText("The GHS 150.00 application fee has been paid. Thank you.")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    unmount();
    show({ state: "waived", can_pay_online: false });
    expect(screen.getByText(/has waived the GHS 150\.00 application fee/)).toBeInTheDocument();
  });

  it("waits for a payment being confirmed instead of offering to pay again", () => {
    show({ payment: { reference: "OP-3", status: "pending", total: 152.99, currency: "GHS" } });
    expect(screen.getByText(/waiting for the payment provider to confirm your payment of GHS 152\.99/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("offers to try again after a failed payment, but not after one the school must check", () => {
    const { unmount } = show({ payment: { reference: "OP-4", status: "failed", total: 152.99, currency: "GHS" } });
    expect(screen.getByText(/Your payment OP-4 didn't go through, and nothing was taken/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pay GHS 152.99" })).toBeInTheDocument();
    unmount();
    show({ payment: { reference: "OP-5", status: "problem", total: 152.99, currency: "GHS" } });
    expect(screen.getByText(/Your payment OP-5 was received but needs checking/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("tells the family to contact the school when paying online is off, and marks test mode", () => {
    const { unmount } = show({ can_pay_online: false });
    expect(screen.getByText("Please contact the school to pay it.")).toBeInTheDocument();
    unmount();
    show({ test_mode: true });
    expect(screen.getByText("Test mode: no real money is taken.")).toBeInTheDocument();
  });
});
