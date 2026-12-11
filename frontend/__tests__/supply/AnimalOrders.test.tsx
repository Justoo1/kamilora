/**
 * Animal Ordering opens on a board with Odoo's seven status columns and has
 * the same orders as a list. A card or a row opens the order; a card's request
 * number opens the item request behind it; New Animal Order is there for
 * anyone who may raise one (Nii, 2026-10-11).
 */

import { fireEvent, render, screen, within } from "@/test-utils";
import { AnimalOrdersContent } from "@/app/(dashboard)/supply/components/AnimalOrdersContent";
import * as supply from "@/lib/supply-ordering";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchAnimalOrders: jest.fn(),
  fetchAnimalOrderCounts: jest.fn(),
}));

const push = jest.fn();
const replace = jest.fn();
let searchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => "/supply/animal-orders",
  useSearchParams: () => searchParams,
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => iso }),
}));

let mockPermissions = ["read", "create", "update"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        is_admin: false,
        groups: [{ app_name: "supply_ordering", permissions: mockPermissions }],
      },
    },
  }),
}));

const fetchAnimalOrders = supply.fetchAnimalOrders as jest.Mock;
const fetchAnimalOrderCounts = supply.fetchAnimalOrderCounts as jest.Mock;

function animalOrder(overrides: Partial<supply.AnimalOrder>): supply.AnimalOrder {
  return {
    id: "a1",
    study_id: "s1",
    study_number: "1120-0060",
    study_title: "Mouse PK",
    is_glp: false,
    study_director_id: "u9",
    study_director_name: "Ryan Losson",
    species_id: "sp1",
    species_label: "Mouse",
    strain_id: "st1",
    strain_label: "Swiss",
    male_count: 72,
    female_count: 0,
    male_characteristics: ["25 - 30 g", "JVC"],
    female_characteristics: [],
    duration_id: null,
    duration_label: null,
    date_needed: "2026-11-21",
    date_release: null,
    date_study_start: null,
    request_number: null,
    room_id: null,
    room_name: "Room 12",
    date_scheduled_arrival: null,
    item_request_id: "r77",
    item_request_name: "IR00077",
    vendor_name: "Hilltop Lab Animals",
    purchase_order_name: "PO00012",
    animal_orderer_name: "Ryan Losson",
    item_request_created_at: null,
    created_by_name: "Ryan Losson",
    created_at: null,
    state: "delivered",
    status_label: "Delivered / Closed",
    can_edit: false,
    can_edit_orderer: false,
    can_raise_request: false,
    can_delete: false,
    ...overrides,
  };
}

const LABELS = [
  ["submitted", "Submitted by Study Director"],
  ["pending_approval", "Pending Management Approval"],
  ["approved", "Approved"],
  ["on_rfq", "On RFQ"],
  ["ordered", "Ordered"],
  ["delivered", "Delivered / Closed"],
  ["rejected", "Rejected / Closed"],
] as const;

const DELIVERED = animalOrder({});
const SUBMITTED = animalOrder({
  id: "a2",
  study_number: "2126-0874",
  species_label: "Dog",
  strain_label: "Beagle",
  male_count: 4,
  female_count: 4,
  male_characteristics: ["6 - 8 months"],
  state: "submitted",
  status_label: "Submitted by Study Director",
  item_request_id: null,
  item_request_name: null,
  room_name: null,
  is_glp: true,
});

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  searchParams = new URLSearchParams();
  mockPermissions = ["read", "create", "update"];
  fetchAnimalOrderCounts.mockResolvedValue({
    columns: LABELS.map(([state, label]) => ({
      state,
      label,
      count: state === "delivered" || state === "submitted" ? 1 : 0,
    })),
    total: 2,
  });
  fetchAnimalOrders.mockImplementation(async (params: supply.AnimalOrderListParams) => {
    const all = [DELIVERED, SUBMITTED];
    const items = params.state ? all.filter((o) => params.state!.includes(o.state)) : all;
    return { items, total: items.length, page: 1, size: params.size ?? 25, pages: 1 };
  });
});

it("opens on a board with Odoo's seven columns, each card under its status", async () => {
  render(<AnimalOrdersContent />);
  expect(screen.getByRole("heading", { name: "Animal Ordering" })).toBeInTheDocument();
  const regions = await screen.findAllByRole("region");
  expect(regions.map((r) => r.getAttribute("aria-label"))).toEqual(LABELS.map(([, l]) => l));

  const submitted = screen.getByRole("region", { name: "Submitted by Study Director" });
  expect(await within(submitted).findByText("2126-0874")).toBeInTheDocument();
  expect(within(submitted).getByText("4 M + 4 F")).toBeInTheDocument();
  expect(within(submitted).queryByText("1120-0060")).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "On RFQ" })).getByText("None")).toBeInTheDocument();
  // An empty column asks for nothing.
  expect(fetchAnimalOrders).not.toHaveBeenCalledWith(expect.objectContaining({ state: ["on_rfq"] }));
});

it("opens the order from anywhere on a card, and the request from its number", async () => {
  render(<AnimalOrdersContent />);
  const delivered = await screen.findByRole("region", { name: "Delivered / Closed" });
  const order = await within(delivered).findByRole("link", { name: "1120-0060" });
  expect(order).toHaveAttribute("href", "/supply/animal-orders/a1");
  expect(order).toHaveClass("after:absolute", "after:inset-0");
  expect(order.closest("article")).toHaveClass("relative");
  const request = within(delivered).getByRole("link", { name: "IR00077" });
  expect(request).toHaveAttribute("href", "/supply/requests/r77");
  expect(request).toHaveClass("relative", "z-10");
});

it("shows the same orders as a list, and a row opens its order", async () => {
  searchParams = new URLSearchParams("view=list");
  render(<AnimalOrdersContent />);
  const link = await screen.findByRole("link", { name: "1120-0060" });
  expect(link).toHaveAttribute("href", "/supply/animal-orders/a1");
  expect(screen.getByText("72 M")).toBeInTheDocument();
  expect(screen.getByText("25 - 30 g; JVC")).toBeInTheDocument();
  expect(screen.getByText("Room 12")).toBeInTheDocument();
  // In a table there is no card to stop a stretched link.
  expect(screen.getByRole("link", { name: "IR00077" })).not.toHaveClass("after:inset-0");
  fireEvent.click(screen.getByText("Beagle", { exact: false }));
  expect(push).toHaveBeenCalledWith("/supply/animal-orders/a2");
});

it("offers New Animal Order only to someone who may raise one", async () => {
  const { unmount } = render(<AnimalOrdersContent />);
  fireEvent.click(await screen.findByRole("button", { name: /New Animal Order/ }));
  expect(push).toHaveBeenCalledWith("/supply/animal-orders/new");
  unmount();

  mockPermissions = ["read"];
  render(<AnimalOrdersContent />);
  await screen.findAllByRole("region");
  expect(screen.queryByRole("button", { name: /New Animal Order/ })).not.toBeInTheDocument();
});

it("clears the search without leaving the list", async () => {
  // Clear used to drop `view` with the search and go back to the board.
  searchParams = new URLSearchParams("view=list&q=beagle");
  render(<AnimalOrdersContent />);
  fireEvent.click(await screen.findByRole("button", { name: "Clear" }));
  expect(window.location.search).toBe("?view=list");
});
