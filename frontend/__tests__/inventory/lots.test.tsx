import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import LotsPage from "@/app/(dashboard)/inventory/lots/page";

/* Scanning is hidden behind `SHOW_SCANNING` while there is no scanner
   hardware in the building, but the engine behind it is untouched and these
   tests still cover it. Turning the flag on here keeps that coverage alive
   rather than deleting it and hoping somebody rewrites it if the hardware
   arrives. */
jest.mock("@/lib/inventory-ui-flags", () => ({
  ...jest.requireActual("@/lib/inventory-ui-flags"),
  SHOW_SCANNING: true,
}));

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory/lots"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  // The page seeds its search from `?q=` so the global scanner can land on
  // something specific (NAP-190).
  useSearchParams: jest.fn(() => new URLSearchParams()),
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
    fetchLots: jest.fn(),
    fetchLotsSummary: jest.fn(),
    fetchLotTraceability: jest.fn(),
    createLot: jest.fn(),
    updateLot: jest.fn(),
    deleteLot: jest.fn(),
    resolveScan: jest.fn(),
    getInventorySettings: jest.fn(),
    updateInventorySettings: jest.fn(),
  };
});

import {
  createLot,
  deleteLot,
  fetchLotTraceability,
  fetchLots,
  fetchLotsSummary,
  getInventorySettings,
  resolveScan,
  updateInventorySettings,
  updateLot,
} from "@/lib/inventory";
import { useSearchParams } from "next/navigation";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

const LOT = (over: Record<string, unknown> = {}) => ({
  id: "lot1",
  name: "A-100",
  product_id: "v1",
  product_name: "Nitrile Gloves M",
  product_default_code: "GLV-M",
  tracking: "lot",
  expiration_date: null,
  ref: null,
  on_hand: "40.000000",
  expired: false,
  days_to_expiry: null,
  units_per_batch: null,
  on_hand_packs: null,
  ...over,
});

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
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchLots as jest.Mock).mockResolvedValue(page([LOT()]));
  (fetchLotsSummary as jest.Mock).mockResolvedValue({ rows: 1, expired: 0 });
  (fetchLotTraceability as jest.Mock).mockResolvedValue([]);
  (getInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
    expiry_horizon_days: null,
  });
});

it("lists a batch with what is on hand", async () => {
  render(<LotsPage />);
  const row = (await screen.findByText("A-100")).closest("tr") as HTMLElement;

  expect(within(row).getByText("Nitrile Gloves M")).toBeInTheDocument();
  expect(within(row).getByText("40")).toBeInTheDocument();
  expect(within(row).getByText("Lot")).toBeInTheDocument();
});

it("marks a serial as a serial, not a lot", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(
    page([LOT({ name: "SN-1", tracking: "serial", on_hand: "1.000000" })]),
  );
  render(<LotsPage />);
  const row = (await screen.findByText("SN-1")).closest("tr") as HTMLElement;
  expect(within(row).getByText("Serial")).toBeInTheDocument();
});

it("flags an expired batch and counts them", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(
    page([
      LOT({ expired: true, days_to_expiry: -3, expiration_date: "2026-08-17" }),
    ]),
  );
  // The header's count is every expired batch the filter matches — the
  // server's figure — not the ones that happen to be on this page.
  (fetchLotsSummary as jest.Mock).mockResolvedValue({ rows: 60, expired: 7 });
  render(<LotsPage />);
  await screen.findByText("A-100");

  expect(await screen.findByText("7 expired")).toBeInTheDocument();
  expect(screen.getByText("expired")).toBeInTheDocument();
});

it("pages the register on the server", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(
    page([LOT()], { total: 130, pages: 3 }),
  );
  render(<LotsPage />);
  await screen.findByText("A-100");
  expect(screen.getByText("1–50 of 130")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Next page" }));

  await waitFor(() =>
    expect(fetchLots).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 2, size: 50 }),
    ),
  );
});

it("says an expiry is close without calling it expired", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(
    page([LOT({ days_to_expiry: 12, expiration_date: "2026-09-01" })]),
  );
  render(<LotsPage />);
  await screen.findByText("A-100");

  expect(screen.getByText("12d")).toBeInTheDocument();
  expect(screen.queryByText("expired")).not.toBeInTheDocument();
});

it("asks the server for only what is expiring", async () => {
  /* A flag, not a window. The server measures each batch against its own
     product category's horizon (NAP-208), so sending 30 from here would put
     the register out of step with the card that links to it. */
  render(<LotsPage />);
  await screen.findByText("A-100");

  fireEvent.click(screen.getByLabelText(/nearing expiry/i));

  await waitFor(() =>
    expect(fetchLots).toHaveBeenLastCalledWith(
      expect.objectContaining({ expiringOnly: true }),
    ),
  );
});

it("asks the server for only what is in stock", async () => {
  render(<LotsPage />);
  await screen.findByText("A-100");

  fireEvent.click(screen.getByLabelText(/in stock only/i));

  await waitFor(() =>
    expect(fetchLots).toHaveBeenLastCalledWith(
      expect.objectContaining({ inStockOnly: true }),
    ),
  );
});

it("shows where a batch has been, oldest first", async () => {
  (fetchLotTraceability as jest.Mock).mockResolvedValue([
    {
      id: "t1",
      date: "2026-08-01T10:00:00Z",
      reference: "LAB/IN/00001",
      picking_id: "p1",
      partner_name: "Medline Supplies",
      quantity: "40.000000",
      location_name: "Vendors",
      location_dest_name: "LAB/Stock",
      state: "done",
      user_name: "Ama Mensah",
    },
    {
      id: "t2",
      date: "2026-08-05T10:00:00Z",
      reference: "LAB/OUT/00001",
      picking_id: "p2",
      partner_name: "Riverside Clinic",
      quantity: "6.000000",
      location_name: "LAB/Stock",
      location_dest_name: "Customers",
      state: "done",
      user_name: "Kofi Owusu",
    },
  ]);
  render(<LotsPage />);
  await screen.findByText("A-100");

  fireEvent.click(screen.getByRole("button", { name: /history/i }));

  // The question this screen exists to answer.
  expect(
    await screen.findByText("Riverside Clinic"),
  ).toBeInTheDocument();
  expect(screen.getByText("Medline Supplies")).toBeInTheDocument();
  expect(screen.getByText("by Kofi Owusu")).toBeInTheDocument();
});

it("says plainly when a batch has never moved", async () => {
  render(<LotsPage />);
  await screen.findByText("A-100");
  fireEvent.click(screen.getByRole("button", { name: /history/i }));

  expect(
    await screen.findByText(/has not moved yet/i),
  ).toBeInTheDocument();
});

it("surfaces a load failure", async () => {
  (fetchLots as jest.Mock).mockRejectedValue(new Error("Boom"));
  render(<LotsPage />);
  expect(await screen.findByText("Boom")).toBeInTheDocument();
});

// ── Setting an expiry date, which had no control at all before ───────────────

it("saves an expiry date typed against a batch", async () => {
  (updateLot as jest.Mock).mockResolvedValue(
    LOT({ expiration_date: "2027-01-31", days_to_expiry: 160 }),
  );
  render(<LotsPage />);
  const input = await screen.findByLabelText(/expiry date for a-100/i);

  fireEvent.change(input, { target: { value: "2027-01-31" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updateLot).toHaveBeenCalledWith("lot1", {
      expirationDate: "2027-01-31",
    }),
  );
});

it("clearing the date sends null rather than an empty string", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(
    page([LOT({ expiration_date: "2027-01-31" })]),
  );
  (updateLot as jest.Mock).mockResolvedValue(LOT());
  render(<LotsPage />);
  const input = await screen.findByLabelText(/expiry date for a-100/i);

  fireEvent.change(input, { target: { value: "" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updateLot).toHaveBeenCalledWith("lot1", { expirationDate: null }),
  );
});

it("does not save a date that was not changed", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(
    page([LOT({ expiration_date: "2027-01-31" })]),
  );
  render(<LotsPage />);
  const input = await screen.findByLabelText(/expiry date for a-100/i);

  fireEvent.change(input, { target: { value: "2027-01-31" } });
  fireEvent.blur(input);

  await waitFor(() => expect(updateLot).not.toHaveBeenCalled());
});

it("creates a batch ahead of the goods arriving", async () => {
  (createLot as jest.Mock).mockResolvedValue(LOT());
  render(<LotsPage />);
  await screen.findByText("A-100");
  fireEvent.click(screen.getByRole("button", { name: /new batch/i }));

  fireEvent.click(await screen.findByRole("button", { name: "pick-product" }));
  fireEvent.change(screen.getByLabelText(/batch \/ serial number/i), {
    target: { value: "B-200" },
  });
  fireEvent.change(screen.getByLabelText(/expires/i), {
    target: { value: "2027-03-01" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

  await waitFor(() =>
    expect(createLot).toHaveBeenCalledWith({
      productId: "v9",
      name: "B-200",
      expirationDate: "2027-03-01",
      ref: null,
    }),
  );
});

it("will not save a batch without a product and a number", async () => {
  render(<LotsPage />);
  await screen.findByText("A-100");
  fireEvent.click(screen.getByRole("button", { name: /new batch/i }));

  const save = await screen.findByRole("button", { name: /^save$/i });
  expect(save).toBeDisabled();

  fireEvent.click(screen.getByRole("button", { name: "pick-product" }));
  expect(save).toBeDisabled();

  fireEvent.change(screen.getByLabelText(/batch \/ serial number/i), {
    target: { value: "B-200" },
  });
  expect(save).toBeEnabled();
});

it("surfaces why a batch cannot be deleted", async () => {
  (deleteLot as jest.Mock).mockRejectedValue(
    new Error("This lot still holds stock."),
  );
  render(<LotsPage />);
  await screen.findByText("A-100");

  fireEvent.click(screen.getByRole("button", { name: /delete a-100/i }));

  expect(await screen.findByText(/still holds stock/i)).toBeInTheDocument();
});

// ── Scanning (NAP-190) ───────────────────────────────────────────────────────

it("seeds the search from ?q= so the global scanner can land on one batch", async () => {
  (useSearchParams as jest.Mock).mockReturnValue(
    new URLSearchParams("q=A-100"),
  );
  (fetchLots as jest.Mock).mockResolvedValue(page([LOT()]));

  render(<LotsPage />);
  await screen.findByText("A-100");
  expect(screen.getByDisplayValue("A-100")).toBeInTheDocument();

  (useSearchParams as jest.Mock).mockReturnValue(new URLSearchParams());
});

it("arrives filtered when the overview card sends you here (NAP-208)", async () => {
  /* The card names four batches and then links here. Landing on an unfiltered
     register and leaving somebody to find those four is the version of this
     that gets the card ignored. */
  (useSearchParams as jest.Mock).mockReturnValue(
    new URLSearchParams("expiring=1"),
  );
  (fetchLots as jest.Mock).mockResolvedValue(page([LOT()]));

  render(<LotsPage />);
  await screen.findByText("A-100");

  await waitFor(() =>
    expect(fetchLots).toHaveBeenLastCalledWith(
      expect.objectContaining({ expiringOnly: true }),
    ),
  );
  expect(screen.getByLabelText(/nearing expiry/i)).toBeChecked();

  (useSearchParams as jest.Mock).mockReturnValue(new URLSearchParams());
});

it("hides the scan box until asked for it", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(page([LOT()]));
  render(<LotsPage />);
  await screen.findByText("A-100");

  expect(screen.queryByLabelText("Scan a barcode")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /^scan$/i }));
  expect(await screen.findByLabelText("Scan a barcode")).toBeInTheDocument();
});

it("filters to a scanned batch", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(page([LOT()]));
  (resolveScan as jest.Mock).mockResolvedValue({
    code: "A-100",
    kind: "lot",
    id: "lot1",
    label: "A-100",
    product_id: "v1",
    product_tmpl_id: "t1",
    product_name: "Nitrile Gloves M",
    tracking: "lot",
    expired: false,
  });

  render(<LotsPage />);
  await screen.findByText("A-100");
  fireEvent.click(screen.getByRole("button", { name: /^scan$/i }));
  const input = await screen.findByLabelText("Scan a barcode");
  fireEvent.change(input, { target: { value: "A-100" } });
  fireEvent.keyDown(input, { key: "Enter" });

  await waitFor(() =>
    expect(screen.getByDisplayValue("A-100")).toBeInTheDocument(),
  );
});

it("refuses a shelf here — this is the batch register", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(page([LOT()]));
  (resolveScan as jest.Mock).mockResolvedValue({
    code: "BAY-3",
    kind: "location",
    id: "l2",
    label: "WH/Stock/Bay 3",
    product_id: null,
    product_tmpl_id: null,
  });

  render(<LotsPage />);
  await screen.findByText("A-100");
  fireEvent.click(screen.getByRole("button", { name: /^scan$/i }));
  const input = await screen.findByLabelText("Scan a barcode");
  fireEvent.change(input, { target: { value: "BAY-3" } });
  fireEvent.keyDown(input, { key: "Enter" });

  expect(
    await screen.findByText(/scan a batch label or a product/i),
  ).toBeInTheDocument();
});

// ── The expiry warning window, edited where it is used (NAP-208) ─────────────
//
// It was three clicks deep under Configuration › Warehouse Management, which
// is nowhere near the question it answers. "Why is this batch flagged and not
// that one" gets asked on this screen, so it is answerable here.

it("shows the built-in default rather than an empty box", async () => {
  /* A blank field with no hint reads as "nothing happens", which is exactly
     wrong: batches are already being warned about at 30 days. */
  render(<LotsPage />);
  await screen.findByText("A-100");

  const field = screen.getByLabelText(/expiry warning, days ahead/i);

  expect(field).toHaveValue(null);
  expect(field).toHaveAttribute("placeholder", "30");
});

it("saves the window on blur, not on every keystroke", async () => {
  /* A PUT per digit sends four requests to set 3650, and the one that lands
     last wins rather than the one typed last. */
  (updateInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
    expiry_horizon_days: 90,
  });
  render(<LotsPage />);
  await screen.findByText("A-100");

  const field = screen.getByLabelText(/expiry warning, days ahead/i);
  fireEvent.change(field, { target: { value: "90" } });
  expect(updateInventorySettings).not.toHaveBeenCalled();

  fireEvent.blur(field);

  await waitFor(() =>
    expect(updateInventorySettings).toHaveBeenCalledWith({
      expiry_horizon_days: 90,
    }),
  );
});

it("clears back to the default with an explicit null", async () => {
  /* Emptying the box has to mean "go back to 30", and omitting the field would
     mean "leave it as it was" — the server keeps those apart. */
  (getInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
    expiry_horizon_days: 90,
  });
  (updateInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
    expiry_horizon_days: null,
  });
  render(<LotsPage />);
  await screen.findByText("A-100");

  const field = screen.getByLabelText(/expiry warning, days ahead/i);
  await waitFor(() => expect(field).toHaveValue(90));

  fireEvent.change(field, { target: { value: "" } });
  fireEvent.blur(field);

  await waitFor(() =>
    expect(updateInventorySettings).toHaveBeenCalledWith({
      expiry_horizon_days: null,
    }),
  );
});

it("re-runs the filter when the window it uses changes", async () => {
  /* Otherwise the list in front of you was filtered with the old number and
     silently disagrees with the box above it. */
  (updateInventorySettings as jest.Mock).mockResolvedValue({
    id: "s1",
    storage_locations: true,
    expiry_horizon_days: 90,
  });
  render(<LotsPage />);
  await screen.findByText("A-100");
  fireEvent.click(screen.getByLabelText(/nearing expiry/i));
  await waitFor(() =>
    expect(fetchLots).toHaveBeenLastCalledWith(
      expect.objectContaining({ expiringOnly: true }),
    ),
  );
  const before = (fetchLots as jest.Mock).mock.calls.length;

  const field = screen.getByLabelText(/expiry warning, days ahead/i);
  fireEvent.change(field, { target: { value: "90" } });
  fireEvent.blur(field);

  await waitFor(() =>
    expect((fetchLots as jest.Mock).mock.calls.length).toBeGreaterThan(before),
  );
});

it("puts back what was there when the window is out of range", async () => {
  render(<LotsPage />);
  await screen.findByText("A-100");

  const field = screen.getByLabelText(/expiry warning, days ahead/i);
  fireEvent.change(field, { target: { value: "9999" } });
  fireEvent.blur(field);

  expect(
    await screen.findByText(/whole number of days, 0 to 3650/i),
  ).toBeInTheDocument();
  expect(updateInventorySettings).not.toHaveBeenCalled();
  expect(field).toHaveValue(null);
});

it("is not offered to somebody without configure", async () => {
  /* Read-only would be a lie: they cannot change it, and a greyed box invites
     them to try. */
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: {
        id: "u2",
        is_admin: false,
        groups: [
          { app_name: "inventory", permissions: ["read", "create", "update"] },
        ],
      },
      accessToken: "t",
    },
  });
  render(<LotsPage />);
  await screen.findByText("A-100");

  expect(
    screen.queryByLabelText(/expiry warning, days ahead/i),
  ).not.toBeInTheDocument();
});

// ── On-hand read back in batches (NAP-211) ───────────────────────────────────
//
// A product that comes 500 to a batch: ten batches arrive, three tips come
// out, and the shelf has to say "9 batches + 497" — not 4997 with the batches
// forgotten, and not 9.994 batches, which is arithmetically right and
// operationally useless.

it("shows the batch breakdown under the unit count", async () => {
  (fetchLots as jest.Mock).mockResolvedValue(
    page([
      LOT({
        on_hand: "4997.000000",
        units_per_batch: "500.000000",
        on_hand_packs: "9 batches + 497",
      }),
    ]),
  );
  render(<LotsPage />);
  await screen.findByText("A-100");

  // Units stay the number on top — every other figure in the module is in
  // units, and the batches are the sentence somebody says out loud.
  expect(screen.getByText("4997")).toBeInTheDocument();
  expect(screen.getByText("9 batches + 497")).toBeInTheDocument();
});

it("says nothing about batches when the product has no size", async () => {
  /* Most products have no size set and keep reading as a plain quantity. */
  (fetchLots as jest.Mock).mockResolvedValue(page([LOT()]));
  render(<LotsPage />);
  await screen.findByText("A-100");

  expect(screen.getByText("40")).toBeInTheDocument();
  expect(screen.queryByText(/batches/)).not.toBeInTheDocument();
});
