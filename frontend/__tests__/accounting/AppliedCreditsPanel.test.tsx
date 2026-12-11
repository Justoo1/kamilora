/**
 * "Less payment" panel: applied reconciliation partials with Unreconcile.
 * The reason is a recorded audit value, so it's a real Modal form, never
 * `window.prompt` (CLAUDE.md).
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AppliedCreditsPanel } from "@/app/(dashboard)/accounting/components/AppliedCreditsPanel";
import * as api from "@/lib/accounting-reconciliation";

jest.mock("@/lib/accounting-reconciliation", () => ({
  ...jest.requireActual("@/lib/accounting-reconciliation"),
  fetchAppliedCredits: jest.fn(),
  unreconcile: jest.fn(),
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

const mockedFetch = api.fetchAppliedCredits as jest.Mock;
const mockedUnreconcile = api.unreconcile as jest.Mock;

function applied(overrides: Partial<api.AppliedCreditItem> = {}): api.AppliedCreditItem {
  return {
    partial_id: "partial-1",
    counterpart_line_id: "line-2",
    move_name: "PAY/2026/00001",
    ref: null,
    date: "2026-04-01",
    amount: "60.000000",
    matching_code: "A17",
    source: "payment",
    created_by: null,
    created_at: "2026-04-01T00:00:00Z",
    ...overrides,
  };
}

describe("AppliedCreditsPanel", () => {
  beforeEach(() => {
    mockedFetch.mockReset();
    mockedUnreconcile.mockReset();
  });

  it("renders nothing when nothing has been applied", async () => {
    mockedFetch.mockResolvedValue([]);
    const { container } = render(
      <AppliedCreditsPanel
        invoiceId="inv-1"
        currency="USD"
        canUnreconcile
        onUnreconciled={jest.fn()}
      />,
    );
    await waitFor(() => expect(mockedFetch).toHaveBeenCalledWith("inv-1"));
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the matching code and lets the user unreconcile with a reason", async () => {
    mockedFetch.mockResolvedValue([applied()]);
    mockedUnreconcile.mockResolvedValue(undefined);
    const onUnreconciled = jest.fn();
    render(
      <AppliedCreditsPanel
        invoiceId="inv-1"
        currency="USD"
        canUnreconcile
        onUnreconciled={onUnreconciled}
      />,
    );

    expect(await screen.findByText("A17")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /unreconcile/i }));

    // Required reason, no window.prompt: a real form inside the modal.
    const confirmButtons = screen.getAllByRole("button", { name: /unreconcile/i });
    fireEvent.click(confirmButtons[confirmButtons.length - 1]);
    expect(mockedUnreconcile).not.toHaveBeenCalled();
    expect(await screen.findByText(/reason is required/i)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/why is this being unreconciled/i), {
      target: { value: "wrong invoice" },
    });
    fireEvent.click(screen.getAllByRole("button", { name: /unreconcile/i }).pop()!);

    await waitFor(() =>
      expect(mockedUnreconcile).toHaveBeenCalledWith({
        partial_ids: ["partial-1"],
        reason: "wrong invoice",
      }),
    );
    await waitFor(() => expect(onUnreconciled).toHaveBeenCalled());
  });

  it("disables Unreconcile without permission", async () => {
    mockedFetch.mockResolvedValue([applied()]);
    render(
      <AppliedCreditsPanel
        invoiceId="inv-1"
        currency="USD"
        canUnreconcile={false}
        onUnreconciled={jest.fn()}
      />,
    );
    expect(await screen.findByRole("button", { name: /unreconcile/i })).toBeDisabled();
  });
});
