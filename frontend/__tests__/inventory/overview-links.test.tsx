/**
 * Every figure on the Overview is a way in (NAP-199).
 *
 * The cards were a dead end. A card could say three transfers were late and
 * give no way to see which three — the operator had to open the board and work
 * it out themselves, which is the job the number was supposed to have done.
 * Internal transfers had no link at all: three counts and nothing to click,
 * left over from before that board existed.
 */
import { render, screen, fireEvent } from "@/test-utils";
import { InventoryOverview } from "@/app/(dashboard)/inventory/components/InventoryOverview";

const push = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn() }),
  usePathname: () => "/inventory",
  useSearchParams: () => new URLSearchParams(),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchStockQuantSummary: jest.fn(),
    fetchStockLocationPage: jest.fn(),
    fetchStockLocations: jest.fn(),
    fetchTransferPage: jest.fn(),
    fetchOperationTypeOverview: jest.fn(),
  };
});

import {
  fetchOperationTypeOverview,
  fetchStockQuantSummary,
  fetchStockLocationPage,
  fetchTransferPage,
} from "@/lib/inventory";

/** The Overview's tiles read counts, not rows: a total from each list. */
const counted = (total: number) => ({
  items: [],
  total,
  page: 1,
  size: 1,
  pages: 1,
});
const summary = (quantity: string) => ({
  rows: 0,
  quantity,
  reserved_quantity: "0",
  available_quantity: quantity,
});

const TYPES = [
  {
    picking_type_id: "pt-int",
    name: "Internal Transfers",
    code: "internal",
    warehouse_name: "WH",
    process_count: 4,
    late_count: 3,
    backorder_count: 2,
  },
  {
    picking_type_id: "pt-in",
    name: "Receipts",
    code: "incoming",
    warehouse_name: "WH",
    process_count: 1,
    late_count: 0,
    backorder_count: 0,
  },
];

beforeEach(() => {
  jest.clearAllMocks();
  (fetchStockQuantSummary as jest.Mock).mockResolvedValue(summary("140"));
  (fetchStockLocationPage as jest.Mock).mockResolvedValue(counted(1));
  // Two open receipts: the tile reads the list's total, not rows it counted.
  (fetchTransferPage as jest.Mock).mockResolvedValue(counted(2));
  (fetchOperationTypeOverview as jest.Mock).mockResolvedValue(TYPES);
});

/** Render, and wait until the cards are on screen. */
const ready = async () => {
  render(<InventoryOverview />);
  await screen.findByText("Internal Transfers");
};

// ── The operation cards ───────────────────────────────────────────────────────

it("gives internal transfers a board like every other type", async () => {
  /* The regression: `internal` had no board when the Overview was written, so
     its card rendered three numbers and disabled the link. The board arrived
     with NAP-185 and the card never caught up. */
  await ready();
  fireEvent.click(screen.getByRole("button", { name: "4" }));

  expect(push).toHaveBeenCalledWith(
    "/inventory/internal-transfers?picking_type_id=pt-int",
  );
});

it("takes the late count to the late ones", async () => {
  await ready();
  fireEvent.click(screen.getByRole("button", { name: /3 late/i }));

  expect(push).toHaveBeenCalledWith(
    "/inventory/internal-transfers?picking_type_id=pt-int&view=late",
  );
});

it("takes the backorder count to the backorders", async () => {
  await ready();
  fireEvent.click(screen.getByRole("button", { name: /2 backorders/i }));

  expect(push).toHaveBeenCalledWith(
    "/inventory/internal-transfers?picking_type_id=pt-int&view=backorders",
  );
});

it("leaves a zero alone", async () => {
  /* A click landing on an empty list teaches people the numbers lie. Receipts
     here has no late ones and no backorders. */
  await ready();

  expect(screen.queryByRole("button", { name: /0 late/i })).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /0 backorders/i }),
  ).not.toBeInTheDocument();
  // Still shown, so the row of cards keeps its shape as work moves through it.
  expect(screen.getByText(/0 late/i)).toBeInTheDocument();
});

it("takes the card title to the whole board", async () => {
  /* The top of the card's hierarchy: the title is every transfer of that kind,
     the count below is this type's open work, and late/backorders narrow it
     further. Unfiltered on purpose — a warehouse can hold several types of one
     direction, and "Internal Transfers" as a heading means the board, not this
     row's type. */
  await ready();
  fireEvent.click(screen.getByRole("button", { name: "Internal Transfers" }));

  expect(push).toHaveBeenCalledWith("/inventory/internal-transfers");
});

it("keeps the warehouse out of the link", async () => {
  // It is context for the title, not part of it — clicking the card's heading
  // should not depend on where the pointer landed.
  await ready();
  const title = screen.getByRole("button", { name: "Internal Transfers" });

  expect(title).not.toHaveTextContent("WH");
  // One per card, and both fixtures share a warehouse — the point is that it
  // sits outside the button, not how many there are.
  expect(screen.getAllByText(/· WH/).length).toBe(2);
});

// ── The stat tiles ────────────────────────────────────────────────────────────

it("counts open work, and opens exactly what it counted", async () => {
  /* The tile said "open receipts" while counting drafts only, then linked to an
     unfiltered board — so the figure and the list it opened disagreed. Both
     mean draft-and-confirmed now. */
  await ready();

  const tile = screen.getByRole("button", { name: /To Receive/ });
  expect(tile).toHaveTextContent("2");

  fireEvent.click(tile);
  expect(push).toHaveBeenCalledWith("/inventory/receipts?view=open");
});

it("sends On Hand to where stock is counted", async () => {
  await ready();
  fireEvent.click(screen.getByRole("button", { name: /On Hand/ }));

  expect(push).toHaveBeenCalledWith("/inventory/physical-inventory");
});

it("sends Shelves to the shelves screen", async () => {
  await ready();
  fireEvent.click(screen.getByRole("button", { name: /Shelves/ }));

  expect(push).toHaveBeenCalledWith("/inventory/config/locations");
});
