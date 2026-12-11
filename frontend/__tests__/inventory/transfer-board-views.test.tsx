/**
 * The narrowed views an Overview card links into (NAP-199).
 *
 * A card could say three transfers were late and give no way to see which
 * three. The counts now link through, which is only useful if the board lands
 * on the same set the card counted — a figure that disagrees with the list it
 * opens is worse than no figure.
 *
 * The board used to apply those definitions itself, over every transfer it had
 * loaded. It now pages on the server, so the server applies them — the same
 * code path as the card's count — and the board's job is to ask for the view
 * it was sent, page by page.
 */
import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { TransferListContent } from "@/app/(dashboard)/inventory/components/TransferListContent";

let params = new URLSearchParams();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/inventory/receipts",
  useSearchParams: () => params,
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
    fetchTransferPage: jest.fn(),
    fetchPickingTypes: jest.fn(),
  };
});

import { fetchPickingTypes, fetchTransferPage } from "@/lib/inventory";

const yesterday = new Date();
yesterday.setDate(yesterday.getDate() - 1);
const tomorrow = new Date();
tomorrow.setDate(tomorrow.getDate() + 1);

const row = (over: Record<string, unknown>) => ({
  id: "x",
  name: "WH/IN/00000",
  origin: null,
  partner_id: null,
  partner_name: null,
  user_name: null,
  state: "draft",
  scheduled_date: tomorrow.toISOString(),
  date_done: null,
  backorder_id: null,
  backorder_name: null,
  move_count: 1,
  picking_type_id: "pt1",
  picking_type_code: "incoming",
  ...over,
});

const ROWS = [
  row({ id: "a", name: "LATE-OPEN", scheduled_date: yesterday.toISOString() }),
  row({ id: "c", name: "ON-TIME" }),
];

const page = (items: unknown[], over: Record<string, unknown> = {}) => ({
  items,
  total: items.length,
  page: 1,
  size: 50,
  pages: 1,
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  params = new URLSearchParams();
  (fetchTransferPage as jest.Mock).mockResolvedValue(page(ROWS));
  (fetchPickingTypes as jest.Mock).mockResolvedValue([]);
});

const shows = async (name: string | RegExp) =>
  waitFor(() => expect(screen.getByText(name)).toBeInTheDocument());

/** What the board asked the server for, last. */
const lastAsked = () =>
  (fetchTransferPage as jest.Mock).mock.calls.at(-1)?.[1] ?? {};

it("asks for everything when no view is asked for", async () => {
  render(<TransferListContent kind="receipts" />);
  await shows("LATE-OPEN");
  expect(lastAsked()).toEqual(
    expect.objectContaining({ page: 1, size: 50, view: undefined }),
  );
});

/* The definitions live on the server now, next to the Overview card's counts
 * (`pickings_query` and `operation_type_overview`), so the card and the list
 * it opens cannot drift apart. The board's job is to ask for the right one. */
it.each(["late", "backorders", "open"])(
  "asks the server for the %s view the card linked to",
  async (view) => {
    params = new URLSearchParams(`view=${view}`);
    render(<TransferListContent kind="receipts" />);

    await shows("LATE-OPEN");
    expect(lastAsked()).toEqual(expect.objectContaining({ view }));
  },
);

it("ignores a view it does not know rather than sending it on", async () => {
  params = new URLSearchParams("view=everything");
  render(<TransferListContent kind="receipts" />);

  await shows("LATE-OPEN");
  expect(lastAsked().view).toBeUndefined();
});

it("says which narrowing is on, and lets it go", async () => {
  params = new URLSearchParams("view=late");
  render(<TransferListContent kind="receipts" />);

  // Otherwise a half-empty board looks like missing data rather than a filter.
  await waitFor(() =>
    expect(screen.getByRole("button", { name: /^Late/ })).toBeInTheDocument(),
  );
});

it("sends the Draft chip as draft and confirmed, starting from page one", async () => {
  params = new URLSearchParams("page=3");
  (fetchTransferPage as jest.Mock).mockResolvedValue(
    page(ROWS, { total: 160, pages: 4, page: 3 }),
  );
  render(<TransferListContent kind="receipts" />);
  await shows("LATE-OPEN");
  expect(lastAsked().page).toBe(3);

  fireEvent.click(screen.getByRole("button", { name: "Draft" }));

  await waitFor(() =>
    expect(lastAsked()).toEqual(
      expect.objectContaining({ page: 1, states: ["draft", "confirmed"] }),
    ),
  );
});

it("turns the page on the server and keeps the rows up meanwhile", async () => {
  (fetchTransferPage as jest.Mock).mockResolvedValueOnce(
    page(ROWS, { total: 120, pages: 3 }),
  );
  let release: (value: unknown) => void = () => {};
  (fetchTransferPage as jest.Mock).mockImplementationOnce(
    () => new Promise((resolve) => (release = resolve)),
  );
  render(<TransferListContent kind="receipts" />);
  await shows("LATE-OPEN");
  expect(screen.getByText("1–50 of 120")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Next page" }));

  // Page two is on its way; page one is still on screen, not a spinner.
  await waitFor(() => expect(lastAsked().page).toBe(2));
  expect(screen.getByText("LATE-OPEN")).toBeInTheDocument();

  release(page([row({ id: "z", name: "PAGE-TWO" })], { total: 120, pages: 3, page: 2 }));
  await shows("PAGE-TWO");
  expect(screen.getByText("51–100 of 120")).toBeInTheDocument();
});

/* ── Why the board is empty ──────────────────────────────────────────────────
 *
 * "No internal transfers yet. Create one to move stock between your own
 * locations." is true on a fresh tenant and useless there. The seed creates
 * incoming and outgoing operation types and no internal one, so New Transfer
 * opens a form with an empty Operation Type dropdown and the trail ends. The
 * board has to tell those two emptinesses apart.
 */

const opType = (code: string) => ({ id: `pt-${code}`, name: code, code });

it("names the missing operation type when there is none", async () => {
  (fetchTransferPage as jest.Mock).mockResolvedValue(page([]));
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    opType("incoming"),
    opType("outgoing"),
  ]);

  render(<TransferListContent kind="internal-transfers" />);

  await shows(/no internal transfers operation type yet/i);
  expect(
    screen.getByRole("link", { name: /create one under operation types/i }),
  ).toHaveAttribute("href", "/inventory/config/operation-types");
});

it("keeps the ordinary empty line once the type exists", async () => {
  (fetchTransferPage as jest.Mock).mockResolvedValue(page([]));
  (fetchPickingTypes as jest.Mock).mockResolvedValue([opType("internal")]);

  render(<TransferListContent kind="internal-transfers" />);

  /* There is somewhere to go now, so the advice is the plain one again. */
  await shows("No internal transfers yet.");
  expect(
    screen.queryByRole("link", { name: /operation types/i }),
  ).not.toBeInTheDocument();
});

it("does not blame the operation type when the board simply has rows", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([]);

  render(<TransferListContent kind="receipts" />);

  /* Rows came back, so nothing is empty and nothing needs explaining — and
     the lookup should not run at all. */
  await shows("LATE-OPEN");
  expect(fetchPickingTypes).not.toHaveBeenCalled();
});

it("puts a receipt's purchase order beside its reference", async () => {
  (fetchTransferPage as jest.Mock).mockResolvedValue(
    page([
      row({ id: "r1", name: "WH/IN/00007", purchase_order_id: "po1", purchase_order_name: "PO00012" }),
      row({ id: "r2", name: "WH/IN/00008", origin: "Delivery note 4471" }),
    ]),
  );
  render(<TransferListContent kind="receipts" />);
  await shows("WH/IN/00007");
  const withOrder = screen.getByText("WH/IN/00007").closest("tr")!;
  expect(withOrder).toHaveTextContent("PO00012");
  // Typed text stays off the row, as before (NAP-214).
  expect(screen.getByText("WH/IN/00008").closest("tr")!).not.toHaveTextContent("4471");
});
