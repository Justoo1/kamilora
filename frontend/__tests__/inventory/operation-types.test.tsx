import { render, screen, fireEvent, waitFor } from "@/test-utils";
import OperationTypesPage from "@/app/(dashboard)/inventory/config/operation-types/page";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/config/operation-types"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchPickingTypes: jest.fn(),
    fetchWarehouses: jest.fn(),
    fetchStockLocations: jest.fn(),
    createPickingType: jest.fn(),
    updatePickingType: jest.fn(),
    deletePickingType: jest.fn(),
  };
});

import {
  createPickingType,
  deletePickingType,
  fetchPickingTypes,
  fetchStockLocations,
  fetchWarehouses,
  updatePickingType,
} from "@/lib/inventory";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

const asOperator = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "inventory", permissions: ["read", "create", "update"] }],
    },
    accessToken: "t",
  },
});

const type = (over: Record<string, unknown> = {}) => ({
  id: "t1",
  name: "Receipts",
  code: "incoming",
  sequence: 1,
  sequence_code: "IN",
  sequence_number: 4,
  warehouse_id: "w1",
  warehouse_name: "Main Warehouse",
  default_location_src_id: "v1",
  default_location_dest_id: "l1",
  ...over,
});

const LOCATIONS = [
  { id: "v1", name: "Vendors", complete_name: "Vendors", usage: "supplier" },
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l2", name: "Input", complete_name: "WH/Input", usage: "internal" },
];

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchPickingTypes as jest.Mock).mockResolvedValue([type()]);
  (fetchWarehouses as jest.Mock).mockResolvedValue([
    { id: "w1", name: "Main Warehouse", code: "WH", is_default: true },
  ]);
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
});

it("lists a type with its warehouse, type of operation and endpoints", async () => {
  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  expect(screen.getByText("Receipt")).toBeInTheDocument();
  expect(screen.getByText(/Vendors → WH\/Stock/)).toBeInTheDocument();
});

it("shows how many references a type has issued", async () => {
  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  expect(screen.getByLabelText(/issued count for Receipts/i)).toHaveValue(4);
});

it("moves the counter forward for a migration", async () => {
  (updatePickingType as jest.Mock).mockResolvedValue(
    type({ sequence_number: 4500 }),
  );

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  const input = screen.getByLabelText(/issued count for Receipts/i);
  fireEvent.change(input, { target: { value: "4500" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updatePickingType).toHaveBeenCalledWith("t1", {
      sequence_number: 4500,
    }),
  );
});

it("surfaces the server refusing a backward counter", async () => {
  (updatePickingType as jest.Mock).mockRejectedValue(
    new Error("Receipts has already issued 4 reference(s)."),
  );

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  const input = screen.getByLabelText(/issued count for Receipts/i);
  fireEvent.change(input, { target: { value: "1" } });
  fireEvent.blur(input);

  expect(await screen.findByText(/already issued 4/i)).toBeInTheDocument();
});

it("creates a second incoming type", async () => {
  (createPickingType as jest.Mock).mockResolvedValue(type({ id: "t2" }));

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Returns" } });
  fireEvent.change(screen.getByLabelText("Reference Sequence"), {
    target: { value: "ret" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  await waitFor(() =>
    expect(createPickingType).toHaveBeenCalledWith({
      name: "Returns",
      code: "incoming",
      warehouse_id: "w1",
      // Upper-cased as you type — it's part of a reference, not a label.
      sequence_code: "RET",
    }),
  );
});

it("surfaces a duplicate sequence code", async () => {
  (createPickingType as jest.Mock).mockRejectedValue(
    new Error("'Receipts' already uses the code IN in this warehouse."),
  );

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Dup" } });
  fireEvent.change(screen.getByLabelText("Reference Sequence"), {
    target: { value: "IN" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  expect(await screen.findByText(/already uses the code IN/i)).toBeInTheDocument();
});

it("edits a sequence code in place", async () => {
  (updatePickingType as jest.Mock).mockResolvedValue(type({ sequence_code: "GI" }));

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  const input = screen.getByLabelText(/sequence code for Receipts/i);
  fireEvent.change(input, { target: { value: "gi" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updatePickingType).toHaveBeenCalledWith("t1", { sequence_code: "GI" }),
  );
});

it("shows why a delete was refused", async () => {
  (deletePickingType as jest.Mock).mockRejectedValue(
    new Error("Receipts has 4 transfer(s) using it."),
  );

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  fireEvent.click(screen.getByLabelText(/delete Receipts/i));
  fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));

  expect(await screen.findByText(/4 transfer\(s\) using it/i)).toBeInTheDocument();
});

it("points at warehouses when there are none", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([]);
  (fetchWarehouses as jest.Mock).mockResolvedValue([]);

  render(<OperationTypesPage />);

  expect(await screen.findByText(/no operation types yet/i)).toBeInTheDocument();
  // A link, not prose — a dead end is worse than no button.
  const link = screen.getByRole("link", { name: /create a warehouse first/i });
  expect(link).toHaveAttribute("href", "/inventory/config/warehouses");
  expect(
    screen.queryByRole("button", { name: /new operation type/i }),
  ).not.toBeInTheDocument();
});

it("is read-only without configure rights", async () => {
  mockUseAuth.mockReturnValue(asOperator());

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  expect(
    screen.queryByRole("button", { name: /new operation type/i }),
  ).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/sequence code for/i)).not.toBeInTheDocument();
  expect(screen.getByText(/need inventory configuration rights/i)).toBeInTheDocument();
});

// ── Odoo's field set (view_picking_type_form) ─────────────────────────────────

it("offers all three types of operation", async () => {
  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));

  const picker = screen.getByLabelText(/type of operation/i);
  expect(picker).toHaveTextContent("Receipt");
  expect(picker).toHaveTextContent("Delivery");
  expect(picker).toHaveTextContent("Internal Transfer");
});

it("shows only the location ends the chosen type actually sets", async () => {
  // Odoo's Locations group: a source is required for outgoing and internal, a
  // destination for incoming and internal. The other end is the operation
  // type's virtual counterparty and not a choice.
  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");
  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));

  // Receipt — destination only.
  expect(screen.queryByLabelText(/default source shelf/i)).not.toBeInTheDocument();
  expect(screen.getByLabelText(/default destination shelf/i)).toBeInTheDocument();

  // Delivery — source only.
  fireEvent.change(screen.getByLabelText(/type of operation/i), {
    target: { value: "outgoing" },
  });
  expect(screen.getByLabelText(/default source shelf/i)).toBeInTheDocument();
  expect(
    screen.queryByLabelText(/default destination shelf/i),
  ).not.toBeInTheDocument();

  // Internal Transfer — both, because both ends are ours.
  fireEvent.change(screen.getByLabelText(/type of operation/i), {
    target: { value: "internal" },
  });
  expect(screen.getByLabelText(/default source shelf/i)).toBeInTheDocument();
  expect(screen.getByLabelText(/default destination shelf/i)).toBeInTheDocument();
});

it("re-offers the sequence code when the type of operation changes", async () => {
  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");
  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));

  expect(screen.getByLabelText(/reference sequence/i)).toHaveValue("IN");

  fireEvent.change(screen.getByLabelText(/type of operation/i), {
    target: { value: "internal" },
  });
  expect(screen.getByLabelText(/reference sequence/i)).toHaveValue("INT");
});

it("keeps a hand-typed sequence code when the type changes", async () => {
  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");
  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));

  fireEvent.change(screen.getByLabelText(/reference sequence/i), {
    target: { value: "RET" },
  });
  fireEvent.change(screen.getByLabelText(/type of operation/i), {
    target: { value: "outgoing" },
  });

  // Only the untouched default is replaced — a deliberate code is theirs.
  expect(screen.getByLabelText(/reference sequence/i)).toHaveValue("RET");
});

it("creates an internal type with both default locations", async () => {
  (createPickingType as jest.Mock).mockResolvedValue(
    type({ id: "t3", code: "internal" }),
  );

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));
  fireEvent.change(screen.getByLabelText("Name"), {
    target: { value: "Put Away" },
  });
  fireEvent.change(screen.getByLabelText(/type of operation/i), {
    target: { value: "internal" },
  });
  fireEvent.change(screen.getByLabelText(/default source shelf/i), {
    target: { value: "l2" },
  });
  fireEvent.change(screen.getByLabelText(/default destination shelf/i), {
    target: { value: "l1" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  await waitFor(() =>
    expect(createPickingType).toHaveBeenCalledWith({
      name: "Put Away",
      code: "internal",
      warehouse_id: "w1",
      sequence_code: "INT",
      default_location_src_id: "l2",
      default_location_dest_id: "l1",
    }),
  );
});

it("omits an unset end so the server fills in its own default", async () => {
  (createPickingType as jest.Mock).mockResolvedValue(type({ id: "t4" }));

  render(<OperationTypesPage />);
  await screen.findByText("Main Warehouse");

  fireEvent.click(screen.getByRole("button", { name: /new operation type/i }));
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Returns" } });
  fireEvent.change(screen.getByLabelText("Reference Sequence"), {
    target: { value: "RET" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^create$/i }));

  await waitFor(() =>
    expect(createPickingType).toHaveBeenCalledWith({
      name: "Returns",
      code: "incoming",
      warehouse_id: "w1",
      sequence_code: "RET",
    }),
  );
});

/* ── Each control under the heading that describes it ────────────────────────
 *
 * The header row listed "Issued" then "Two-step" while the cells below were
 * written the other way round, so the two-step tick box sat under a column
 * headed by a count and the issued counter under a column headed by a yes/no.
 * The counts matched, which is why nothing looked broken — you had to read the
 * table to see it, and then it made no sense at all: a checkbox called "Send,
 * then receive" filed under Issued, and a number box under Two-step.
 */

const columnOf = (cell: HTMLElement) => {
  const row = cell.closest("tr") as HTMLTableRowElement;
  return [...row.cells].indexOf(cell.closest("td") as HTMLTableCellElement);
};

const headingAt = (index: number) =>
  (
    [
      ...(document.querySelector("thead tr") as HTMLTableRowElement).cells,
    ][index] as HTMLTableCellElement
  ).textContent?.trim();

it("files the two-step tick box under Two-step", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    type({ code: "internal", name: "Internal Transfers", two_step: false }),
  ]);
  render(<OperationTypesPage />);

  const box = await screen.findByLabelText(/two-step for internal transfers/i);

  expect(headingAt(columnOf(box))).toBe("Two-step");
});

it("files the issued counter under Issued", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    type({ code: "internal", name: "Internal Transfers", two_step: false }),
  ]);
  render(<OperationTypesPage />);

  const counter = await screen.findByLabelText(
    /issued count for internal transfers/i,
  );

  expect(headingAt(columnOf(counter))).toBe("Issued");
});

it("says what each of the two columns means", async () => {
  /* Internal, so Two-step is on screen to be asked about at all. */
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    type({ code: "internal", name: "Internal Transfers" }),
  ]);
  render(<OperationTypesPage />);
  await screen.findByDisplayValue("Internal Transfers");

  /* Neither heading explains itself: "Issued" reads as a status and
     "Two-step" as a quantity. Both carry a sentence on hover. */
  const heads = [
    ...(document.querySelector("thead tr") as HTMLTableRowElement).cells,
  ];
  const issued = heads.find((h) => h.textContent?.trim() === "Issued");
  const twoStep = heads.find((h) => h.textContent?.trim() === "Two-step");

  expect(issued?.getAttribute("title")).toMatch(/numbered so far/i);
  expect(twoStep?.getAttribute("title")).toMatch(/wait in transit/i);
});

/* ── The column appears only when something can use it ───────────────────────
 *
 * Nothing but an internal type can travel in two steps, so on a warehouse with
 * only Receipts and Deliveries the column was a heading over a row of dashes —
 * a question asked of rows that cannot answer it.
 */

const headings = () =>
  [
    ...(document.querySelector("thead tr") as HTMLTableRowElement).cells,
  ].map((c) => c.textContent?.trim());

it("hides Two-step when no type can travel in two steps", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    type({ id: "a", name: "Receipts", code: "incoming" }),
    type({ id: "b", name: "Deliveries", code: "outgoing", sequence_code: "OUT" }),
  ]);
  render(<OperationTypesPage />);
  await screen.findByDisplayValue("Receipts");

  expect(headings()).not.toContain("Two-step");
  /* And nothing left behind where the cells used to be. */
  expect(screen.queryByText("—")).not.toBeInTheDocument();
});

it("shows Two-step as soon as one type can", async () => {
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    type({ id: "a", name: "Receipts", code: "incoming" }),
    type({
      id: "b",
      name: "Internal Transfers",
      code: "internal",
      sequence_code: "INT",
      two_step: true,
    }),
  ]);
  render(<OperationTypesPage />);
  await screen.findByDisplayValue("Internal Transfers");

  expect(headings()).toContain("Two-step");
  expect(
    screen.getByLabelText(/two-step for internal transfers/i),
  ).toBeChecked();
});
