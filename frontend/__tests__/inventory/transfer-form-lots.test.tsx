/**
 * Choosing a batch when creating a delivery (NAP-194).
 *
 * The creation grid had no batch field at all, so a lot-tracked delivery could
 * only be given one by saving it, reopening the draft and editing each line.
 * Reservation now picks by earliest expiry on its own, which makes the field an
 * override rather than a requirement — but "ship that batch, not the one the
 * rule would pick" is a real request and there was no way to say it.
 */
import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import { TransferFormContent } from "@/app/(dashboard)/inventory/components/TransferFormContent";

const push = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn() }),
  usePathname: () => "/inventory/deliveries/new",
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

jest.mock("@/lib/sop-tracker", () => ({
  // A page, not a bare array — the form reads `.items` off it.
  listAllUsers: jest.fn(() => Promise.resolve([])),
  userListErrorMessage: () => null,
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    createTransfer: jest.fn(),
    // Deliveries load these for the "This delivery is for" picker (NAP-213).
    // Mocked here so the form's own fetch does not reach the api client.
    fetchIssuableStudies: jest.fn().mockResolvedValue([]),
    fetchIssuableRooms: jest.fn().mockResolvedValue([]),
    fetchLots: jest.fn(),
    fetchPickingTypes: jest.fn(),
    fetchStockLocations: jest.fn(),
  };
});

// A sale has to name its customer; one press stands in for the search.
jest.mock("@/components/shared/PartnerCombobox", () => ({
  PartnerCombobox: ({ onChange }: { onChange: (p: { id: string; name: string }) => void }) => (
    <button type="button" onClick={() => onChange({ id: "pa1", name: "Stratton Labware" })}>
      pick-partner
    </button>
  ),
}));

jest.mock("@/components/shared/ProductCombobox", () => ({
  ProductCombobox: ({
    onSelect,
  }: {
    onSelect: (r: { variant_id: string; display_name: string }) => void;
  }) => (
    <button
      onClick={() => onSelect({ variant_id: "v1", display_name: "Reagent B" })}
    >
      add-product
    </button>
  ),
}));

import {
  createTransfer,
  fetchLots,
  fetchPickingTypes,
  fetchStockLocations,
} from "@/lib/inventory";

const LOTS = [
  {
    id: "l-soon",
    name: "RGB-2411",
    product_id: "v1",
    expiration_date: "2026-09-01",
    on_hand: "40",
    expired: false,
  },
  {
    id: "l-late",
    name: "RGB-2502",
    product_id: "v1",
    expiration_date: "2027-02-01",
    on_hand: "80",
    expired: false,
  },
];

beforeEach(() => {
  jest.clearAllMocks();
  // A bare array, not a page — `fetchPickingTypes` filters it directly.
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    {
      id: "pt1",
      name: "Delivery Orders",
      code: "outgoing",
      warehouse_id: "w1",
      default_location_src_id: "loc1",
      default_location_dest_id: "cust",
      two_step: false,
    },
  ]);
  (fetchStockLocations as jest.Mock).mockResolvedValue([
    { id: "loc1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  ]);
  (fetchLots as jest.Mock).mockResolvedValue({ items: LOTS });
  (createTransfer as jest.Mock).mockResolvedValue({ id: "p1" });
});

const addProduct = async () => {
  render(<TransferFormContent kind="deliveries" />);
  fireEvent.click(await screen.findByText("add-product"));
  // A sale, so these batch tests do not also have to name a study.
  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });
  fireEvent.click(screen.getByText("pick-partner"));
};

it("offers the batches actually on the shelf", async () => {
  await addProduct();

  const select = await screen.findByLabelText(/batch or serial for Reagent B/i);
  // Only what `fetchLots` returned for this product at this location — the
  // picker must never offer a batch that is not there to pick.
  expect(within(select).getByText(/RGB-2411/)).toBeInTheDocument();
  expect(within(select).getByText(/RGB-2502/)).toBeInTheDocument();
});

it("defaults to letting the system choose", async () => {
  await addProduct();

  const select = (await screen.findByLabelText(
    /batch or serial for Reagent B/i,
  )) as HTMLSelectElement;
  // Empty, and labelled with what actually happens — not a blank the operator
  // has to interpret.
  expect(select.value).toBe("");
  expect(within(select).getByText(/auto — earliest expiry/i)).toBeInTheDocument();
});

it("shows what each batch is and how much is there", async () => {
  await addProduct();

  const select = await screen.findByLabelText(/batch or serial for Reagent B/i);
  // Expiry and quantity, because "which batch" is unanswerable from a bare
  // code — the two facts that decide it are the date and whether it covers you.
  expect(within(select).getByText(/RGB-2411 · exp 2026-09-01 · 40 on hand/)).toBeInTheDocument();
});

it("sends no batch when the default is left alone", async () => {
  await addProduct();
  await screen.findByLabelText(/batch or serial for Reagent B/i);

  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  const [, payload] = (createTransfer as jest.Mock).mock.calls[0];
  expect(payload.moves[0]).not.toHaveProperty("lot_id");
});

it("sends the batch the operator picked", async () => {
  await addProduct();
  const select = await screen.findByLabelText(/batch or serial for Reagent B/i);

  fireEvent.change(select, { target: { value: "l-late" } });
  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  const [, payload] = (createTransfer as jest.Mock).mock.calls[0];
  expect(payload.moves[0].lot_id).toBe("l-late");
});

it("keeps the column away when nothing on the document has batches", async () => {
  (fetchLots as jest.Mock).mockResolvedValue({ items: [] });
  await addProduct();

  // A warehouse that never uses batches should not carry an empty column on
  // every document.
  await waitFor(() => expect(fetchLots).toHaveBeenCalled());
  expect(
    screen.queryByLabelText(/batch or serial for Reagent B/i),
  ).not.toBeInTheDocument();
});
