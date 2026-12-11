import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import JournalEntriesPage from "@/app/(dashboard)/accounting/journal-entries/page";

/**
 * Journal Entries and the Inventory Valuation journal.
 *
 * Stock postings are `misc` entries in their own journal (STJ). The Type
 * dropdown names them "Inventory Valuation" and picks them out by journal —
 * keeping them out of "Miscellaneous" — and an entry links back to the
 * receipt or delivery that posted it.
 */

let mockSearchParams = new URLSearchParams();
const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/accounting/journal-entries"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

// useUrlFilters writes filters to the URL with history.replaceState — no
// navigation — so that is where a filter change shows up.
const replaceState = jest.spyOn(window.history, "replaceState");

// The page formats dates and money through the company settings (QA CB-04/05).
jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      decimalAccuracy: 2,
      defaultCurrency: "USD",
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
      formatNumber: (n: number, opts?: Intl.NumberFormatOptions) => fmt.formatNumber(n, s, opts),
    }),
  };
});

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/accounting", () => {
  const actual = jest.requireActual("@/lib/accounting");
  return {
    ...actual,
    getJournalEntries: jest.fn(),
    fetchJournalEntry: jest.fn(),
    fetchJournals: jest.fn(),
    fetchAccounts: jest.fn(),
  };
});

jest.mock("@/lib/partners", () => ({
  getPartners: jest.fn(async () => ({ items: [], total: 0, page: 1, size: 100, pages: 1 })),
}));

import { fetchJournalEntry, fetchJournals, fetchAccounts, getJournalEntries } from "@/lib/accounting";

const JOURNALS = [
  { id: "j-misc", code: "MISC", name: "Miscellaneous", type: "misc" },
  { id: "j-stj", code: "STJ", name: "Inventory Valuation", type: "misc" },
];

const entry = (over: Record<string, unknown> = {}) => ({
  id: "e1",
  name: "STJ/2026/00001",
  journal_id: "j-stj",
  partner_id: null,
  partner_name: "Summit Plastics",
  date: "2026-09-30",
  ref: "WH/IN/00012",
  move_type: "misc",
  state: "posted",
  lines: [],
  source_number: null,
  document_type: "receipt",
  document_id: "p12",
  ...over,
});

const pageOf = (items: unknown[]) => ({ items, total: items.length, page: 1, size: 25, pages: 1 });

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  mockSearchParams = new URLSearchParams();
  (fetchJournals as jest.Mock).mockResolvedValue(JOURNALS);
  (fetchAccounts as jest.Mock).mockResolvedValue([]);
  (getJournalEntries as jest.Mock).mockResolvedValue(pageOf([entry()]));
  (fetchJournalEntry as jest.Mock).mockResolvedValue(entry());
});

const lastCall = () => (getJournalEntries as jest.Mock).mock.calls.at(-1)?.[0] ?? {};
// The Type filter is a SearchableSelect (CLAUDE.md, "Dropdowns must be
// searchable"): open it, then pick the option by its label.
const pickType = (label: string) => {
  fireEvent.click(within(screen.getByLabelText("Filter by type")).getByRole("button"));
  fireEvent.mouseDown(screen.getByText(label, { selector: "li > span" }));
};

it("offers Inventory Valuation as a type, and asks for the stock journal", async () => {
  const { rerender } = render(<JournalEntriesPage />);
  await screen.findByText("STJ/2026/00001");

  pickType("Inventory Valuation");
  expect(replaceState).toHaveBeenCalledWith(null, "", expect.stringContaining("type=stock"));
  rerender(<JournalEntriesPage />);

  await waitFor(() =>
    expect(lastCall()).toEqual(expect.objectContaining({ journal_id: "j-stj" })),
  );
  expect(lastCall().move_type).toBeUndefined();
});

it("keeps stock entries out of Miscellaneous", async () => {
  const { rerender } = render(<JournalEntriesPage />);
  await screen.findByText("STJ/2026/00001");

  pickType("Miscellaneous");
  expect(replaceState).toHaveBeenCalledWith(null, "", expect.stringContaining("type=misc"));
  rerender(<JournalEntriesPage />);

  await waitFor(() =>
    expect(lastCall()).toEqual(
      expect.objectContaining({ move_type: "misc", exclude_journal_id: "j-stj" }),
    ),
  );
});

it("tags a stock entry as Inventory Valuation in the list", async () => {
  render(<JournalEntriesPage />);
  const row = (await screen.findByText("STJ/2026/00001")).closest("tr") as HTMLElement;

  await waitFor(() =>
    expect(within(row).getByText("Inventory Valuation", { selector: "span" })).toBeInTheDocument(),
  );
});

it("opens the receipt from the entry number, as an invoice entry opens its invoice", async () => {
  render(<JournalEntriesPage />);
  fireEvent.click(await screen.findByRole("button", { name: "STJ/2026/00001" }));

  expect(mockPush).toHaveBeenCalledWith("/inventory/receipts/p12");
});

it("links a stock entry back to the receipt that posted it", async () => {
  render(<JournalEntriesPage />);
  const row = (await screen.findByText("STJ/2026/00001")).closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByText("Summit Plastics"));

  expect(await screen.findByRole("link", { name: /open receipt/i })).toHaveAttribute(
    "href",
    "/inventory/receipts/p12",
  );
});
