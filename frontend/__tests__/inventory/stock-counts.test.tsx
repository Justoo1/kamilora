import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import StockCountsPage from "@/app/(dashboard)/inventory/counts/page";
import StockCountDetailPage from "@/app/(dashboard)/inventory/counts/[id]/page";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/counts"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
  useParams: jest.fn(() => ({ id: "c1" })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/components/shared/ProductCombobox", () => ({
  ProductCombobox: ({
    onSelect,
  }: {
    onSelect: (r: { variant_id: string; display_name: string }) => void;
  }) => (
    <button
      onClick={() => onSelect({ variant_id: "v9", display_name: "Shellac" })}
    >
      pick-product
    </button>
  ),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchStockCounts: jest.fn(),
    fetchStockLocations: jest.fn(),
    createStockCount: jest.fn(),
    getStockCount: jest.fn(),
    setStockCountLine: jest.fn(),
    addStockCountLine: jest.fn(),
    deleteStockCountLine: jest.fn(),
    applyStockCount: jest.fn(),
    cancelStockCount: jest.fn(),
  };
});

import {
  addStockCountLine,
  applyStockCount,
  cancelStockCount,
  createStockCount,
  deleteStockCountLine,
  fetchStockCounts,
  fetchStockLocations,
  getStockCount,
  setStockCountLine,
} from "@/lib/inventory";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

const asReadOnly = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "inventory", permissions: ["read"] }],
    },
    accessToken: "t",
  },
});

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l9", name: "Vendors", complete_name: "Vendors", usage: "supplier" },
];

const LINE = (over: Record<string, unknown> = {}) => ({
  id: "ln1",
  product_id: "v1",
  product_name: "Varnish",
  product_default_code: "VRN",
  lot_id: null,
  system_quantity: "10.000000",
  counted_quantity: null,
  discrepancy: null,
  ...over,
});

const COUNT = (over: Record<string, unknown> = {}) => ({
  id: "c1",
  name: "CNT/00001",
  location_id: "l1",
  location_name: "WH/Stock",
  state: "draft",
  user_id: "u1",
  user_name: "Ama Mensah",
  applied_by_id: null,
  applied_by_name: null,
  date_done: null,
  line_count: 1,
  uncounted_count: 1,
  lines: [LINE()],
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
  (fetchStockCounts as jest.Mock).mockResolvedValue({
    items: [
      {
        id: "c1",
        name: "CNT/00001",
        location_id: "l1",
        location_name: "WH/Stock",
        state: "draft",
        user_id: "u1",
        user_name: "Ama Mensah",
        applied_by_id: null,
        applied_by_name: null,
        date_done: null,
        line_count: 4,
        uncounted_count: 1,
      },
    ],
    total: 1,
    page: 1,
    size: 100,
    pages: 1,
  });
  (getStockCount as jest.Mock).mockResolvedValue(COUNT());
});

// ── List ─────────────────────────────────────────────────────────────────────

it("shows how far through each sheet is", async () => {
  render(<StockCountsPage />);
  const row = (await screen.findByText("CNT/00001")).closest(
    "tr",
  ) as HTMLElement;

  expect(within(row).getByText("WH/Stock")).toBeInTheDocument();
  // 4 lines, 1 uncounted — so 3 counted.
  expect(within(row).getByText("3 / 4")).toBeInTheDocument();
  expect(within(row).getByText("In progress")).toBeInTheDocument();
});

it("only offers internal locations when opening a count", async () => {
  render(<StockCountsPage />);
  await screen.findByText("CNT/00001");
  fireEvent.click(screen.getByRole("button", { name: /new count/i }));

  const select = await screen.findByLabelText("Shelf", { selector: "select" });
  expect(within(select).getByText("WH/Stock")).toBeInTheDocument();
  expect(within(select).queryByText("Vendors")).not.toBeInTheDocument();
});

it("opens the new sheet straight away", async () => {
  (createStockCount as jest.Mock).mockResolvedValue({ id: "c2" });
  render(<StockCountsPage />);
  await screen.findByText("CNT/00001");
  fireEvent.click(screen.getByRole("button", { name: /new count/i }));

  fireEvent.change(
    await screen.findByLabelText("Shelf", { selector: "select" }),
    { target: { value: "l1" } },
  );
  fireEvent.click(screen.getByRole("button", { name: /open count/i }));

  await waitFor(() =>
    expect(createStockCount).toHaveBeenCalledWith({
      locationId: "l1",
      addAllProducts: true,
    }),
  );
  await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/inventory/counts/c2"));
});

it("hides new count from a read-only user", async () => {
  mockUseAuth.mockReturnValue(asReadOnly());
  render(<StockCountsPage />);
  await screen.findByText("CNT/00001");

  expect(
    screen.queryByRole("button", { name: /new count/i }),
  ).not.toBeInTheDocument();
});

// ── Detail ───────────────────────────────────────────────────────────────────

it("shows the system figure and leaves the difference blank until counted", async () => {
  render(<StockCountDetailPage />);
  const row = (await screen.findByText("Varnish")).closest("tr") as HTMLElement;

  expect(within(row).getByText("10")).toBeInTheDocument();
  // Two em-dashes would be ambiguous, so assert the input is empty instead.
  expect(within(row).getByLabelText(/counted quantity for varnish/i)).toHaveValue(
    null,
  );
});

it("saves a counted figure when the field loses focus", async () => {
  (setStockCountLine as jest.Mock).mockResolvedValue(
    COUNT({
      uncounted_count: 0,
      lines: [LINE({ counted_quantity: "8.000000", discrepancy: "-2.000000" })],
    }),
  );
  render(<StockCountDetailPage />);
  const input = await screen.findByLabelText(/counted quantity for varnish/i);

  fireEvent.change(input, { target: { value: "8" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(setStockCountLine).toHaveBeenCalledWith("c1", "ln1", "8"),
  );
  expect(await screen.findByText("-2")).toBeInTheDocument();
});

it("clearing the box un-counts the line rather than counting zero", async () => {
  (getStockCount as jest.Mock).mockResolvedValue(
    COUNT({
      uncounted_count: 0,
      lines: [LINE({ counted_quantity: "8.000000", discrepancy: "-2.000000" })],
    }),
  );
  (setStockCountLine as jest.Mock).mockResolvedValue(COUNT());
  render(<StockCountDetailPage />);
  const input = await screen.findByLabelText(/counted quantity for varnish/i);

  fireEvent.change(input, { target: { value: "" } });
  fireEvent.blur(input);

  // null, not "0" — the distinction the whole feature turns on.
  await waitFor(() =>
    expect(setStockCountLine).toHaveBeenCalledWith("c1", "ln1", null),
  );
});

it("warns that uncounted lines will be left alone", async () => {
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");
  expect(screen.getByText(/1 line not counted/i)).toBeInTheDocument();
});

it("will not apply a sheet with nothing counted", async () => {
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");
  expect(screen.getByRole("button", { name: /apply count/i })).toBeDisabled();
});

it("reports how many lines actually moved stock", async () => {
  (getStockCount as jest.Mock).mockResolvedValue(
    COUNT({
      uncounted_count: 0,
      lines: [LINE({ counted_quantity: "8.000000", discrepancy: "-2.000000" })],
    }),
  );
  (applyStockCount as jest.Mock).mockResolvedValue({
    count: COUNT({ state: "done", uncounted_count: 0 }),
    adjusted_count: 1,
    skipped_count: 0,
  });
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /apply count/i }));

  expect(await screen.findByText(/1 line changed on-hand/i)).toBeInTheDocument();
});

it("adds a product the location shows none of", async () => {
  (addStockCountLine as jest.Mock).mockResolvedValue(COUNT());
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: "pick-product" }));

  await waitFor(() =>
    expect(addStockCountLine).toHaveBeenCalledWith("c1", "v9"),
  );
});

it("removes a line", async () => {
  (deleteStockCountLine as jest.Mock).mockResolvedValue(
    COUNT({ line_count: 0, uncounted_count: 0, lines: [] }),
  );
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /remove varnish/i }));

  await waitFor(() =>
    expect(deleteStockCountLine).toHaveBeenCalledWith("c1", "ln1"),
  );
});

it("cancels the sheet", async () => {
  (cancelStockCount as jest.Mock).mockResolvedValue(COUNT({ state: "cancel" }));
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /cancel count/i }));

  await waitFor(() => expect(cancelStockCount).toHaveBeenCalledWith("c1"));
  expect(await screen.findByText("Cancelled")).toBeInTheDocument();
});

it("an applied sheet is read-only", async () => {
  (getStockCount as jest.Mock).mockResolvedValue(
    COUNT({
      state: "done",
      uncounted_count: 0,
      applied_by_name: "Kofi Owusu",
      lines: [LINE({ counted_quantity: "8.000000", discrepancy: "-2.000000" })],
    }),
  );
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");

  expect(screen.getByText("Kofi Owusu")).toBeInTheDocument();
  expect(
    screen.queryByLabelText(/counted quantity for varnish/i),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /apply count/i }),
  ).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "pick-product" })).not.toBeInTheDocument();
});

it("a read-only user cannot edit a draft sheet", async () => {
  mockUseAuth.mockReturnValue(asReadOnly());
  render(<StockCountDetailPage />);
  await screen.findByText("Varnish");

  expect(
    screen.queryByLabelText(/counted quantity for varnish/i),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /apply count/i }),
  ).not.toBeInTheDocument();
});

it("surfaces a failure instead of losing it", async () => {
  (setStockCountLine as jest.Mock).mockRejectedValue(
    new Error("This count has been applied and can no longer be changed."),
  );
  render(<StockCountDetailPage />);
  const input = await screen.findByLabelText(/counted quantity for varnish/i);

  fireEvent.change(input, { target: { value: "8" } });
  fireEvent.blur(input);

  expect(
    await screen.findByText(/can no longer be changed/i),
  ).toBeInTheDocument();
});
