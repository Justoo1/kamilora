/**
 * "Likely matches" on a bank line: shows each suggestion with its reasons;
 * an exact-amount one can be matched in one click (the ordinary reconcile
 * call), one whose amount differs cannot; none says to choose below.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { SuggestedMatches } from "@/app/(dashboard)/accounting/bank-reconciliation/[id]/components/SuggestedMatches";
import type { BankMatchSuggestion } from "@/lib/accounting";

jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
    useOptionalSettings: () => null,
  };
});

function suggestion(overrides: Partial<BankMatchSuggestion> = {}): BankMatchSuggestion {
  return {
    move_line_id: "ml-1",
    move_id: "m-1",
    move_ref: "INV-0042",
    date: "2026-03-10",
    partner_name: "Acme Labs",
    net_amount: "1250.00",
    score: 100,
    exact_amount: true,
    reasons: ["Memo mentions INV-0042", "Same amount", "Same day"],
    ...overrides,
  };
}

it("matches an exact-amount suggestion on click and shows why it fits", async () => {
  const onMatch = jest.fn().mockResolvedValue(undefined);
  render(
    <SuggestedMatches
      loading={false}
      suggestions={[
        suggestion(),
        suggestion({
          move_line_id: "ml-2",
          move_ref: "INV-0050",
          exact_amount: false,
          score: 45,
          reasons: ["Amount differs by 12.50", "2 days apart"],
        }),
      ]}
      onMatch={onMatch}
    />,
  );

  expect(screen.getByText("Memo mentions INV-0042 · Same amount · Same day")).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "Match" })).toHaveLength(1);
  expect(screen.getByText("Amount differs")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Match" }));
  await waitFor(() => expect(onMatch).toHaveBeenCalledWith("ml-1"));
});

it("says when nothing is likely", () => {
  render(<SuggestedMatches loading={false} suggestions={[]} onMatch={jest.fn()} />);
  expect(screen.getByText(/No likely match/)).toBeInTheDocument();
});
