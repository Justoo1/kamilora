/**
 * Outstanding Credits panel on the invoice detail page: candidate credits
 * list with an editable "amount to apply" (spec 1.9.2's improvement over
 * Odoo, which has no such input) and an Apply button per row.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { OutstandingCreditsPanel } from "@/app/(dashboard)/accounting/components/OutstandingCreditsPanel";
import * as api from "@/lib/accounting-reconciliation";

jest.mock("@/lib/accounting-reconciliation", () => ({
  ...jest.requireActual("@/lib/accounting-reconciliation"),
  fetchOutstandingCredits: jest.fn(),
  applyOutstandingCredits: jest.fn(),
}));

jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
  };
});

const mockedFetch = api.fetchOutstandingCredits as jest.Mock;
const mockedApply = api.applyOutstandingCredits as jest.Mock;

function credit(overrides: Partial<api.OutstandingCreditItem> = {}): api.OutstandingCreditItem {
  return {
    line_id: "line-1",
    move_id: "move-1",
    move_name: "PAY/2026/00001",
    ref: null,
    date: "2026-04-01",
    due_date: null,
    partner_id: "partner-1",
    open_amount: "75.000000",
    source: "payment",
    currency: "USD",
    suggested_amount: "75.000000",
    ...overrides,
  };
}

describe("OutstandingCreditsPanel", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
    mockedApply.mockReset();
  });

  it("renders nothing while there are no candidates", async () => {
    mockedFetch.mockResolvedValue([]);
    const { container } = render(
      <OutstandingCreditsPanel invoiceId="inv-1" canApply onApplied={jest.fn()} />,
    );
    await waitFor(() => expect(mockedFetch).toHaveBeenCalledWith("inv-1"));
    expect(container).toBeEmptyDOMElement();
  });

  it("lists a candidate with its suggested amount prefilled", async () => {
    mockedFetch.mockResolvedValue([credit()]);
    render(<OutstandingCreditsPanel invoiceId="inv-1" canApply onApplied={jest.fn()} />);

    expect(await screen.findByText("PAY/2026/00001")).toBeInTheDocument();
    expect(screen.getByText("Payment")).toBeInTheDocument();
    const input = screen.getByDisplayValue("75") as HTMLInputElement;
    expect(input).toBeInTheDocument();
  });

  it("applies the edited amount and refreshes the invoice on success", async () => {
    mockedFetch.mockResolvedValue([credit()]);
    mockedApply.mockResolvedValue({});
    const onApplied = jest.fn();
    render(<OutstandingCreditsPanel invoiceId="inv-1" canApply onApplied={onApplied} />);

    const input = await screen.findByDisplayValue("75");
    fireEvent.change(input, { target: { value: "30" } });
    fireEvent.click(screen.getByRole("button", { name: /apply/i }));

    await waitFor(() =>
      expect(mockedApply).toHaveBeenCalledWith("inv-1", { line_ids: ["line-1"], amount: "30" }),
    );
    await waitFor(() => expect(onApplied).toHaveBeenCalled());
  });

  it("shows an error instead of crashing when apply fails", async () => {
    mockedFetch.mockResolvedValue([credit()]);
    mockedApply.mockRejectedValue(new Error("study_mismatch"));
    render(<OutstandingCreditsPanel invoiceId="inv-1" canApply onApplied={jest.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: /apply/i }));

    expect(await screen.findByText("study_mismatch")).toBeInTheDocument();
  });

  it("disables Apply when the caller lacks permission", async () => {
    mockedFetch.mockResolvedValue([credit()]);
    render(<OutstandingCreditsPanel invoiceId="inv-1" canApply={false} onApplied={jest.fn()} />);

    const button = await screen.findByRole("button", { name: /apply/i });
    expect(button).toBeDisabled();
  });
});
