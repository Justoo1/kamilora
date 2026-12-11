/**
 * The Change Orders tab, against a mocked data layer.
 *
 * What is worth pinning: a draft moves no money and offers approval but not
 * billing, approving/cancelling one requires a reason, and the panel is
 * absent entirely — not merely blanked — for a caller the server withheld the
 * financials from (change orders move the study's value, same as Accounting).
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { ChangeOrdersPanel } from "@/components/study-radar/ChangeOrdersPanel";
import * as api from "@/lib/study-radar";
import type { ChangeOrder } from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchChangeOrders: jest.fn(),
  createChangeOrder: jest.fn(),
  decideChangeOrder: jest.fn(),
  deleteChangeOrder: jest.fn(),
  generateInvoiceSchedule: jest.fn(),
}));

let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "costing@test.com",
        full_name: "Test Costing",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        get groups() {
          return groups;
        },
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function withVerbs(...permissions: string[]) {
  groups = [
    { app_name: "study_radar", permissions: ["read", "view_financials", ...permissions] },
  ];
}

function makeChangeOrder(overrides: Partial<ChangeOrder> = {}): ChangeOrder {
  return {
    id: "co-1",
    study_id: "11111111-1111-1111-1111-111111111111",
    name: "Additional recovery group",
    total_value: "5000.00",
    status: "draft",
    approved_by_id: null,
    approved_at: null,
    notes: null,
    version: 1,
    lines: [
      {
        id: "col-1",
        change_order_id: "co-1",
        description: "Extra animals",
        price: "5000.00",
        sequence: 10,
      },
    ],
    ...overrides,
  };
}

const study = makeFullStudy();

const fetchChangeOrders = api.fetchChangeOrders as jest.Mock;
const decideChangeOrder = api.decideChangeOrder as jest.Mock;
const createChangeOrder = api.createChangeOrder as jest.Mock;
const generateInvoiceSchedule = api.generateInvoiceSchedule as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("manage_costing", "manage_invoice_schedule");
  fetchChangeOrders.mockResolvedValue([]);
});

describe("ChangeOrdersPanel", () => {
  it("withholds the whole panel when the server withheld the financials", () => {
    // Same right as Accounting: change orders move the study's value. The
    // block is never sent to a caller without `view_financials`.
    render(<ChangeOrdersPanel study={makeFullStudy({ financials: null })} />);
    expect(screen.getByText(/financial details are restricted/i)).toBeInTheDocument();
    expect(screen.queryByText(/change orders/i)).not.toBeInTheDocument();
  });

  it("says none raised, and that a draft moves no money", async () => {
    render(<ChangeOrdersPanel study={study} />);
    expect(
      await screen.findByText(/none raised\. a draft moves no money/i),
    ).toBeInTheDocument();
  });

  it("offers approval on a draft, and billing only once approved", async () => {
    fetchChangeOrders.mockResolvedValue([makeChangeOrder()]);
    render(<ChangeOrdersPanel study={study} />);

    expect(await screen.findByRole("button", { name: /approve/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /bill it/i })).not.toBeInTheDocument();
  });

  it("offers billing and cancellation on an approved order", async () => {
    fetchChangeOrders.mockResolvedValue([
      makeChangeOrder({
        status: "approved",
        approved_by_id: "user-2",
        approved_at: "2026-06-01T00:00:00Z",
      }),
    ]);
    render(<ChangeOrdersPanel study={study} />);

    expect(await screen.findByRole("button", { name: /bill it/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /cancel order/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^approve$/i })).not.toBeInTheDocument();
  });

  it("requires a reason before a change order can be approved", async () => {
    fetchChangeOrders.mockResolvedValue([makeChangeOrder()]);
    decideChangeOrder.mockResolvedValue(makeChangeOrder({ status: "approved" }));
    render(<ChangeOrdersPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /approve/i }));
    const confirm = screen.getAllByRole("button", { name: /^approve$/i }).at(-1)!;
    expect(confirm).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/reason/i), {
      target: { value: "Sponsor agreed the added endpoint." },
    });
    fireEvent.click(confirm);

    await waitFor(() =>
      expect(decideChangeOrder).toHaveBeenCalledWith(
        "co-1",
        "approve",
        "Sponsor agreed the added endpoint.",
      ),
    );
  });

  it("will not create a change order with no priced line", async () => {
    render(<ChangeOrdersPanel study={study} />);
    fireEvent.click(await screen.findByRole("button", { name: /new change order/i }));

    const submit = screen.getByRole("button", { name: /create draft/i });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/^name/i), {
      target: { value: "Extra work" },
    });
    expect(submit).toBeDisabled(); // still no priced line

    fireEvent.change(screen.getByLabelText(/line 1 description/i), {
      target: { value: "Extra animals" },
    });
    fireEvent.change(screen.getByLabelText(/line 1 price/i), {
      target: { value: "5000" },
    });
    expect(submit).toBeEnabled();

    createChangeOrder.mockResolvedValue(makeChangeOrder());
    fireEvent.click(submit);
    await waitFor(() =>
      expect(createChangeOrder).toHaveBeenCalledWith(
        study.id,
        expect.objectContaining({ name: "Extra work" }),
      ),
    );
  });

  it("bills an approved order against this study's invoice schedule", async () => {
    fetchChangeOrders.mockResolvedValue([makeChangeOrder({ status: "approved" })]);
    generateInvoiceSchedule.mockResolvedValue([{}, {}]);
    render(<ChangeOrdersPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /bill it/i }));

    await waitFor(() =>
      expect(generateInvoiceSchedule).toHaveBeenCalledWith(study.id, "co-1"),
    );
    expect(
      await screen.findByText(/2 billing container\(s\) on this study/i),
    ).toBeInTheDocument();
  });

  it("lets a reader see change orders without changing any of them", async () => {
    withVerbs();
    fetchChangeOrders.mockResolvedValue([makeChangeOrder()]);
    render(<ChangeOrdersPanel study={study} />);

    expect(await screen.findByText("Additional recovery group")).toBeInTheDocument();
    for (const name of [/new change order/i, /^approve$/i]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });
});
