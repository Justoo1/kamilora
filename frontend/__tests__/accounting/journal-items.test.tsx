import { render, screen, fireEvent, waitFor } from "@/test-utils";
import JournalItemsPage from "@/app/(dashboard)/accounting/journal-items/page";

/**
 * The Journal Items list: the Matching column/badge opens the matching-group
 * drawer, and typing a code into the search box jumps straight to that group
 * instead of running a text search (spec 5.2).
 */

let mockSearchParams = new URLSearchParams();
const mockPush = jest.fn();
const mockReplace = jest.fn((url: string) => {
  mockSearchParams = new URLSearchParams(url.split("?")[1] ?? "");
});
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/accounting/journal-items"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: mockReplace })),
  useSearchParams: jest.fn(() => mockSearchParams),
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

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/accounting", () => ({
  ...jest.requireActual("@/lib/accounting"),
  fetchAccounts: jest.fn(async () => []),
}));

jest.mock("@/lib/partners", () => ({
  getPartners: jest.fn(async () => ({ items: [], total: 0, page: 1, size: 100, pages: 1 })),
}));

jest.mock("@/lib/accounting-reconciliation", () => ({
  ...jest.requireActual("@/lib/accounting-reconciliation"),
  fetchJournalItems: jest.fn(),
  fetchJournalItemMatchingGroup: jest.fn(),
  unreconcile: jest.fn(),
}));

import {
  fetchJournalItems,
  fetchJournalItemMatchingGroup,
  type JournalItemResponse,
} from "@/lib/accounting-reconciliation";

const mockedFetchItems = fetchJournalItems as jest.Mock;
const mockedFetchGroup = fetchJournalItemMatchingGroup as jest.Mock;

function item(overrides: Partial<JournalItemResponse> = {}): JournalItemResponse {
  return {
    id: "line-1",
    move_id: "move-1",
    move_name: "INV/2026/00001",
    move_state: "posted",
    journal_id: "j-1",
    journal_name: "Customer Invoices",
    account_id: "acc-1",
    account_code: "1100",
    account_name: "Accounts Receivable",
    partner_id: "p-1",
    partner_name: "Acme Corp",
    name: "Receivable — INV/2026/00001",
    ref: null,
    date: "2026-04-01",
    due_date: "2026-05-01",
    debit: "100.000000",
    credit: "0.000000",
    balance: "100.000000",
    amount_residual: "0.000000",
    reconciled: true,
    matching_number: "A17",
    ...overrides,
  };
}

function page(items: JournalItemResponse[]) {
  return { items, total: items.length, page: 1, size: 50, pages: 1 };
}

beforeEach(() => {
  window.history.replaceState(null, "", "/accounting/journal-items");
  mockSearchParams = new URLSearchParams();
  mockedFetchItems.mockReset();
  mockedFetchGroup.mockReset();
});

describe("JournalItemsPage", () => {
  it("lists journal items with their matching code", async () => {
    mockedFetchItems.mockResolvedValue(page([item()]));
    render(<JournalItemsPage />);

    expect(await screen.findByText("A17")).toBeInTheDocument();
    expect(screen.getByText("Acme Corp")).toBeInTheDocument();
  });

  it("opens the matching group drawer when the badge is clicked", async () => {
    mockedFetchItems.mockResolvedValue(page([item()]));
    mockedFetchGroup.mockResolvedValue([
      {
        id: "line-1",
        move_id: "move-1",
        account_id: "acc-1",
        partner_id: "p-1",
        debit: "100.000000",
        credit: "0.000000",
        amount_residual: "0.000000",
        reconciled: true,
        matching_number: "A17",
      },
      {
        id: "line-2",
        move_id: "move-2",
        account_id: "acc-1",
        partner_id: "p-1",
        debit: "0.000000",
        credit: "100.000000",
        amount_residual: "0.000000",
        reconciled: true,
        matching_number: "A17",
      },
    ]);

    render(<JournalItemsPage />);
    fireEvent.click(await screen.findByTitle("Open matching group"));

    await waitFor(() => expect(mockedFetchGroup).toHaveBeenCalledWith("line-1"));
    expect(await screen.findByText("Matching group")).toBeInTheDocument();
    expect(screen.getAllByText("Settled")).toHaveLength(2);
  });

  it("treats a typed matching code as a matching filter, not a text search", async () => {
    mockedFetchItems.mockResolvedValue(page([]));
    render(<JournalItemsPage />);

    await waitFor(() => expect(mockedFetchItems).toHaveBeenCalled());
    const search = screen.getByPlaceholderText(/search label, reference, account/i);
    fireEvent.change(search, { target: { value: "A123" } });

    // The debounced search box writes to the URL via history.replaceState
    // (useUrlFilters, not a router navigation) and updates its own React
    // state in the same call, so the page re-queries on its own — no rerender
    // needed (same pattern as use-url-filters.test.tsx's own assertions).
    await waitFor(() => expect(window.location.search).toContain("q=A123"));

    await waitFor(() =>
      expect(mockedFetchItems.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({ matching: "A123", q: undefined }),
      ),
    );
  });

  it("shows an empty state when nothing matches the filters", async () => {
    mockedFetchItems.mockResolvedValue(page([]));
    render(<JournalItemsPage />);
    expect(await screen.findByText("No journal items found")).toBeInTheDocument();
  });
});
