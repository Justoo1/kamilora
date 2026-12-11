/**
 * One animal order: both of Odoo's parts, the status from its request, and
 * the Animal Orderer raising that request with the product last used for the
 * strain already picked. Print opens the Animal Request form.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { LookupPicker } from "@/app/(dashboard)/supply/components/LookupPicker";
import { AnimalOrderDetailContent } from "@/app/(dashboard)/supply/components/AnimalOrderDetailContent";
import * as supply from "@/lib/supply-ordering";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchAnimalOrder: jest.fn(),
  fetchProductSuggestion: jest.fn(),
  fetchPrefill: jest.fn(),
  raiseAnimalOrderRequest: jest.fn(),
  fetchAnimalRequestPdf: jest.fn(),
  deleteAnimalOrder: jest.fn(),
  lookupProducts: jest.fn(async () => []),
  lookupVendors: jest.fn(async () => []),
}));

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, back: jest.fn() }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => iso, formatDateTime: (iso: string) => iso }),
}));

const fetchAnimalOrder = supply.fetchAnimalOrder as jest.Mock;
const fetchProductSuggestion = supply.fetchProductSuggestion as jest.Mock;
const fetchPrefill = supply.fetchPrefill as jest.Mock;
const raiseAnimalOrderRequest = supply.raiseAnimalOrderRequest as jest.Mock;
const fetchAnimalRequestPdf = supply.fetchAnimalRequestPdf as jest.Mock;

const ORDER: supply.AnimalOrder = {
  id: "a1",
  study_id: "s1",
  study_number: "1126-0042",
  study_title: "28-day oral toxicity in rats",
  is_glp: true,
  study_director_id: "u1",
  study_director_name: "Dana Director",
  species_id: "sp1",
  species_label: "Rat",
  strain_id: "st1",
  strain_label: "Sprague-Dawley",
  male_count: 6,
  female_count: 4,
  male_characteristics: ["200 - 250 g", "JVC"],
  female_characteristics: [],
  duration_id: "d1",
  duration_label: "4 weeks",
  date_needed: "2026-11-20",
  date_release: null,
  date_study_start: "2026-12-01",
  request_number: null,
  room_id: null,
  room_name: null,
  date_scheduled_arrival: null,
  item_request_id: null,
  item_request_name: null,
  vendor_name: null,
  purchase_order_name: null,
  animal_orderer_name: null,
  item_request_created_at: null,
  created_by_name: "Riley Requester",
  created_at: null,
  state: "submitted",
  status_label: "Submitted by Study Director",
  can_edit: true,
  can_edit_orderer: true,
  can_raise_request: true,
  can_delete: false,
};

beforeEach(() => {
  jest.clearAllMocks();
  fetchAnimalOrder.mockResolvedValue(ORDER);
  fetchProductSuggestion.mockResolvedValue({ product_id: "v-rat", display_name: "Sprague-Dawley rat, male" });
  fetchPrefill.mockResolvedValue({
    product_id: "v-rat",
    product_name: "Sprague-Dawley rat, male",
    vendor_id: "p-hilltop",
    vendor_name: "Hilltop Lab Animals",
    unit_price: "38.000000",
    product_code: "HLA-SD-M",
    currency: null,
    has_supplier: true,
  });
});

it("shows both parts of the order and its status", async () => {
  render(<AnimalOrderDetailContent orderId="a1" />);
  expect(await screen.findByText("Submitted by Study Director")).toBeInTheDocument();
  expect(screen.getByText("GLP")).toBeInTheDocument();
  const director = screen.getByRole("region", { name: "Study director" });
  expect(within(director).getByText("Dana Director")).toBeInTheDocument();
  expect(within(director).getByText("Riley Requester")).toBeInTheDocument();
  expect(within(director).getByText("200 - 250 g; JVC")).toBeInTheDocument();
  const orderer = screen.getByRole("region", { name: "Animal Orderer" });
  expect(within(orderer).getByText("Not raised yet")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
});

it("raises the item request with the product last used for the strain already picked", async () => {
  raiseAnimalOrderRequest.mockResolvedValue({ ...ORDER, item_request_id: "r1", item_request_name: "IR00007" });
  render(<AnimalOrderDetailContent orderId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Raise item request" }));

  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/10 animals \(6 M \+ 4 F\)/)).toBeInTheDocument();
  expect(await within(dialog).findByText("The product last ordered for Sprague-Dawley.")).toBeInTheDocument();
  expect(await within(dialog).findByText("Hilltop Lab Animals")).toBeInTheDocument();
  expect(within(dialog).getByLabelText(/^Unit price/)).toHaveValue(38);
  expect(fetchPrefill).toHaveBeenCalledWith({ product_id: "v-rat", quantity: "10" });

  fireEvent.click(within(dialog).getByRole("button", { name: "Raise item request" }));
  await waitFor(() =>
    expect(raiseAnimalOrderRequest).toHaveBeenCalledWith("a1", {
      product_id: "v-rat",
      vendor_id: "p-hilltop",
      unit_price: "38",
    }),
  );
});

/* Nii, 2026-10-22: the dialog "is so small, it makes the dropdown for
   product weird", and its sentence needs no "as Odoo's did". */
it("raises in a dialog wide enough for its pickers, whose lists open in place", async () => {
  render(<AnimalOrderDetailContent orderId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Raise item request" }));

  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveClass("max-w-xl");
  expect(within(dialog).getByText(/The request asks for the purchase order on approval.$/)).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent("Odoo");
});

it("opens a picker's list in place when asked, over the page otherwise", () => {
  const search = jest.fn(async () => []);
  const { rerender } = render(
    <LookupPicker inputId="p" value={null} onChange={jest.fn()} search={search} placeholder="Search" inline />,
  );
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "rat" } });
  expect(screen.getByRole("listbox")).toHaveClass("relative");
  expect(screen.getByRole("listbox")).not.toHaveClass("absolute");

  rerender(<LookupPicker inputId="p" value={null} onChange={jest.fn()} search={search} placeholder="Search" />);
  expect(screen.getByRole("listbox")).toHaveClass("absolute");
});

it("prints the Animal Request form", async () => {
  const open = jest.spyOn(window, "open").mockImplementation(() => null);
  const createObjectURL = jest.fn(() => "blob:animal-request");
  Object.defineProperty(URL, "createObjectURL", { value: createObjectURL, configurable: true });
  fetchAnimalRequestPdf.mockResolvedValue(new Blob(["%PDF"], { type: "application/pdf" }));
  render(<AnimalOrderDetailContent orderId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Print Animal Request" }));
  await waitFor(() => expect(open).toHaveBeenCalledWith("blob:animal-request", "_blank", "noopener"));
  expect(fetchAnimalRequestPdf).toHaveBeenCalledWith("a1");
  open.mockRestore();
});

it("offers raising the request only to an Animal Orderer, and delete only when allowed", async () => {
  fetchAnimalOrder.mockResolvedValue({ ...ORDER, can_raise_request: false, can_delete: true });
  render(<AnimalOrderDetailContent orderId="a1" />);
  expect(await screen.findByText("Not raised yet: an Animal Orderer raises it")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Raise item request" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
});

it("goes to the board as soon as the order is deleted, without fetching it again", async () => {
  // Refetching the order just deleted is a 404, retried twice: the dialog hung
  // for seconds and "Could not load this animal order." flashed first.
  fetchAnimalOrder.mockResolvedValue({ ...ORDER, can_delete: true });
  (supply.deleteAnimalOrder as jest.Mock).mockResolvedValue(undefined);
  render(<AnimalOrderDetailContent orderId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/supply/animal-orders"));
  expect(supply.deleteAnimalOrder).toHaveBeenCalledWith("a1");
  expect(fetchAnimalOrder).toHaveBeenCalledTimes(1);
});
