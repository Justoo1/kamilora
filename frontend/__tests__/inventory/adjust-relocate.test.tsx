import { render, screen, fireEvent, waitFor } from "@/test-utils";
import PhysicalInventoryPage from "@/app/(dashboard)/inventory/physical-inventory/page";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory/physical-inventory"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  // The page seeds its search from `?q=` so the global scanner can land on
  // something specific (NAP-190).
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchStockQuantPage: jest.fn(),
    fetchStockQuantSummary: jest.fn(),
    fetchStockQuantGroups: jest.fn(),
    fetchStockLocations: jest.fn(),
    adjustQuant: jest.fn(),
    announceStockAlerts: jest.fn(),
    countStockAt: jest.fn(),
    relocateQuant: jest.fn(),
  };
});

import {
  adjustQuant,
  announceStockAlerts,
  fetchStockLocations,
  fetchStockQuantPage,
  relocateQuant,
} from "@/lib/inventory";
import { serveQuants } from "@/test-fixtures/quant-server";

// The Count Stock In modal picks a product through the shared combobox. Stub it
// down to a single button so these tests are about the count, not about search.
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

const QUANT = {
  id: "q1",
  product_id: "v1",
  product_name: "Varnish",
  product_default_code: "VRN",
  product_tmpl_id: "t1",
  location_id: "l1",
  location_name: "WH/Stock",
  lot_id: null,
  quantity: "10.000000",
  reserved_quantity: "0.000000",
  available_quantity: "10.000000",
  in_date: null,
};

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l2", name: "Cellar", complete_name: "WH/Stock/Cellar", usage: "internal" },
];

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  serveQuants([QUANT]);
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
});

// ── Adjust ────────────────────────────────────────────────────────────────────

it("prefills the adjust modal with what the system currently says", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /adjust/i }));

  expect(await screen.findByText("Adjust Quantity")).toBeInTheDocument();
  expect(screen.getByLabelText(/counted quantity/i)).toHaveValue(10);
});

it("sends the counted total, not a delta", async () => {
  (adjustQuant as jest.Mock).mockResolvedValue({ quant: QUANT, delta: "-2" });

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /adjust/i }));
  await screen.findByText("Adjust Quantity");

  fireEvent.change(screen.getByLabelText(/counted quantity/i), {
    target: { value: "8" },
  });
  fireEvent.click(screen.getByRole("button", { name: /apply count/i }));

  await waitFor(() => expect(adjustQuant).toHaveBeenCalledWith("q1", "8"));
  // A count can leave it short: ask (2026-10-20).
  await waitFor(() => expect(announceStockAlerts).toHaveBeenCalledWith(["v1"]));
});

it("refetches after an adjustment, since a row can be pruned", async () => {
  (adjustQuant as jest.Mock).mockResolvedValue({ quant: null, delta: "-10" });

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  expect(fetchStockQuantPage).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole("button", { name: /adjust/i }));
  await screen.findByText("Adjust Quantity");
  fireEvent.click(screen.getByRole("button", { name: /apply count/i }));

  await waitFor(() => expect(fetchStockQuantPage).toHaveBeenCalledTimes(2));
});

it("surfaces an adjust failure instead of closing silently", async () => {
  (adjustQuant as jest.Mock).mockRejectedValue(
    new Error("Counted quantity cannot be negative."),
  );

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /adjust/i }));
  await screen.findByText("Adjust Quantity");
  fireEvent.click(screen.getByRole("button", { name: /apply count/i }));

  expect(await screen.findByText(/cannot be negative/i)).toBeInTheDocument();
});

// ── Relocate ──────────────────────────────────────────────────────────────────

it("offers every internal location except the one it's already on", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /relocate/i }));
  await screen.findByText("Relocate Stock");

  const select = screen.getByLabelText(/destination/i);
  expect(select).toHaveTextContent("WH/Stock/Cellar");
  expect(select).not.toHaveTextContent(/^WH\/Stock$/);
});

it("relocates the full quantity by default", async () => {
  (relocateQuant as jest.Mock).mockResolvedValue({
    source_quant: null,
    destination_quant: { ...QUANT, id: "q2", location_id: "l2" },
    quantity: "10",
  });

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /relocate/i }));
  await screen.findByText("Relocate Stock");

  fireEvent.change(screen.getByLabelText(/destination/i), {
    target: { value: "l2" },
  });
  fireEvent.click(screen.getByRole("button", { name: /move stock/i }));

  await waitFor(() => expect(relocateQuant).toHaveBeenCalledWith("q1", "l2", "10"));
  // The shelf it left can now be short.
  await waitFor(() => expect(announceStockAlerts).toHaveBeenCalledWith(["v1"]));
});

it("relocates a partial quantity", async () => {
  (relocateQuant as jest.Mock).mockResolvedValue({
    source_quant: { ...QUANT, quantity: "6" },
    destination_quant: { ...QUANT, id: "q2", quantity: "4" },
    quantity: "4",
  });

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /relocate/i }));
  await screen.findByText("Relocate Stock");

  fireEvent.change(screen.getByLabelText(/destination/i), {
    target: { value: "l2" },
  });
  fireEvent.change(screen.getByLabelText(/^quantity$/i), {
    target: { value: "4" },
  });
  fireEvent.click(screen.getByRole("button", { name: /move stock/i }));

  await waitFor(() => expect(relocateQuant).toHaveBeenCalledWith("q1", "l2", "4"));
});

it("asks for a destination before submitting", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /relocate/i }));
  await screen.findByText("Relocate Stock");

  fireEvent.click(screen.getByRole("button", { name: /move stock/i }));

  expect(await screen.findByText(/pick a destination/i)).toBeInTheDocument();
  expect(relocateQuant).not.toHaveBeenCalled();
});

it("surfaces a relocate failure", async () => {
  (relocateQuant as jest.Mock).mockRejectedValue(
    new Error("Only 10 available at WH/Stock; cannot relocate 99."),
  );

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /relocate/i }));
  await screen.findByText("Relocate Stock");
  fireEvent.change(screen.getByLabelText(/destination/i), {
    target: { value: "l2" },
  });
  fireEvent.click(screen.getByRole("button", { name: /move stock/i }));

  expect(await screen.findByText(/cannot relocate 99/i)).toBeInTheDocument();
});

// ── Permissions ───────────────────────────────────────────────────────────────

it("hides both actions from a read-only user", async () => {
  mockUseAuth.mockReturnValue(asReadOnly());

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");

  expect(
    screen.queryByRole("button", { name: /adjust/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /relocate/i }),
  ).not.toBeInTheDocument();
});

// ── Count stock in: removed (NAP-214) ───────────────────────────────────────

it("no longer offers Count Stock In", async () => {
  /* Adjust is the one way to set a number on this screen now.

     Worth recording, because it is not a pure simplification: `adjust_quant`
     takes a quant id and so only corrects a row that already exists. Stock can
     no longer be counted in at a shelf the system shows as empty — it has to
     arrive on a receipt first. That is the normal way stock enters; it only
     bites on an opening balance.

     Reverting the removal in physical-inventory/page.tsx makes this fail. */
  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");

  expect(
    screen.queryByRole("button", { name: /count stock in/i }),
  ).not.toBeInTheDocument();

  // The control: Adjust is still there, so this is not passing against a
  // screen that failed to render any actions at all.
  expect(screen.getAllByRole("button", { name: /adjust/i }).length).toBeGreaterThan(0);
});
