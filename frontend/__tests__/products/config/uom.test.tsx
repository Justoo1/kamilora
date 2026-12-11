import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import UoMPage from "@/app/(dashboard)/products/config/uom/page";

/**
 * Units of measure, one category at a time.
 *
 * A category is created with its base unit, and every other unit is added from
 * inside its category, measured against a base unit the form names. The server
 * enforces both (test_uom_categories.py); this is that the screen asks for
 * them up front instead of leaving the refusal to be the first explanation.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/products/config/uom"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { id: "u1", is_admin: true, groups: [] }, accessToken: "t" } }),
}));
jest.mock("@/lib/products", () => ({
  fetchUoMs: jest.fn(),
  fetchUoMCategories: jest.fn(),
  createUoM: jest.fn(),
  updateUoM: jest.fn(),
  deleteUoM: jest.fn(),
  createUoMCategory: jest.fn(),
  updateUoMCategory: jest.fn(),
  deleteUoMCategory: jest.fn(),
  // Pure formatting — use the real one so the table renders what users see.
  formatUomDecimal: jest.requireActual("@/lib/products").formatUomDecimal,
}));

import {
  fetchUoMs,
  fetchUoMCategories,
  createUoM,
  createUoMCategory,
} from "@/lib/products";

const unit = (over: Record<string, unknown>) => ({
  factor: "1", factor_inv: "1", rounding: "0.01", uom_type: "reference", active: true, is_seed: false,
  ...over,
});

const CATEGORIES = [
  { id: "c1", name: "Weight", active: true, is_seed: true },
  { id: "c2", name: "sam", active: true, is_seed: false },
  // Made before a base unit was required with the category.
  { id: "c3", name: "Old", active: true, is_seed: false },
];

const UNITS = [
  unit({ id: "u1", category_id: "c1", name: "kg", is_seed: true }),
  unit({ id: "u2", category_id: "c1", name: "g", uom_type: "smaller", factor: "1000", factor_inv: "0.001", is_seed: true }),
  unit({ id: "u3", category_id: "c1", name: "t", uom_type: "bigger", factor: "0.001", factor_inv: "1000", is_seed: true }),
  unit({ id: "u4", category_id: "c2", name: "sergio" }),
  unit({ id: "u5", category_id: "c2", name: "megasergio", uom_type: "bigger", factor: "0.1", factor_inv: "10" }),
];

beforeEach(() => {
  jest.clearAllMocks();
  (fetchUoMCategories as jest.Mock).mockResolvedValue(CATEGORIES);
  (fetchUoMs as jest.Mock).mockResolvedValue({ items: UNITS, total: UNITS.length, page: 1, size: 100, pages: 1 });
});

const section = (name: string) => screen.getByRole("region", { name });

/** Categories start folded; open one by its header. */
const expand = (name: string) =>
  fireEvent.click(within(section(name)).getByRole("button", { name: new RegExp(`^${name} `) }));

it("shows each category with its base unit and what every other unit is worth", async () => {
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  const weight = within(section("Weight"));
  expect(weight.getByText(/base unit:/i)).toHaveTextContent("Base unit: kg");
  expect(weight.getByText("1000 g = 1 kg")).toBeInTheDocument();
  expect(weight.getByText("1 t = 1000 kg")).toBeInTheDocument();
  expect(within(section("sam")).getByText("1 megasergio = 10 sergio")).toBeInTheDocument();
  // Archived categories are asked for too, so they can be brought back.
  expect(fetchUoMCategories).toHaveBeenCalledWith({ include_archived: true });
});

it("creates a category together with its base unit", async () => {
  (createUoMCategory as jest.Mock).mockResolvedValue({ id: "c4", name: "Area", active: true });
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  fireEvent.click(screen.getByRole("button", { name: /new category/i }));
  fireEvent.change(screen.getByLabelText(/category name/i), { target: { value: "Area" } });
  fireEvent.change(screen.getByLabelText(/base unit name/i), { target: { value: "m²" } });
  fireEvent.change(screen.getByLabelText(/^rounding$/i), { target: { value: "1" } });
  fireEvent.click(screen.getByRole("button", { name: /create category/i }));

  await waitFor(() =>
    expect(createUoMCategory).toHaveBeenCalledWith({
      name: "Area",
      reference_uom: { name: "m²", rounding: "1" },
    }),
  );
  // Reloaded, so the new base unit shows up with its category.
  await waitFor(() => expect(fetchUoMs).toHaveBeenCalledTimes(2));
});

it("will not create a category without its base unit", async () => {
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  fireEvent.click(screen.getByRole("button", { name: /new category/i }));
  fireEvent.change(screen.getByLabelText(/category name/i), { target: { value: "Area" } });
  fireEvent.click(screen.getByRole("button", { name: /create category/i }));

  expect(await screen.findByText("The base unit needs a name.")).toBeInTheDocument();
  expect(createUoMCategory).not.toHaveBeenCalled();
});

it("adds a unit from inside its category, measured against the base unit", async () => {
  (createUoM as jest.Mock).mockResolvedValue({});
  render(<UoMPage />);
  await screen.findByRole("region", { name: "sam" });

  fireEvent.click(within(section("sam")).getByRole("button", { name: /add unit/i }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("Add a unit to sam")).toBeInTheDocument();

  // Reference is not offered: sam already has its base unit.
  const type = dialog.getByLabelText("Compared with sergio") as HTMLSelectElement;
  expect([...type.options].map((o) => o.text)).toEqual(["Bigger than sergio", "Smaller than sergio"]);

  fireEvent.change(dialog.getByLabelText(/^name/i), { target: { value: "gigasergio" } });
  fireEvent.change(dialog.getByLabelText("How many sergio are in one gigasergio?"), { target: { value: "100" } });
  expect(dialog.getByText("1 gigasergio = 100 sergio")).toBeInTheDocument();

  fireEvent.click(dialog.getByRole("button", { name: /^add unit$/i }));
  await waitFor(() =>
    expect(createUoM).toHaveBeenCalledWith(
      expect.objectContaining({ category_id: "c2", name: "gigasergio", uom_type: "bigger", factor_inv: "100" }),
    ),
  );
});

it("maps a smaller unit's answer to factor", async () => {
  (createUoM as jest.Mock).mockResolvedValue({});
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  fireEvent.click(within(section("Weight")).getByRole("button", { name: /add unit/i }));
  const dialog = within(screen.getByRole("dialog"));
  fireEvent.change(dialog.getByLabelText(/^name/i), { target: { value: "mg" } });
  fireEvent.change(dialog.getByLabelText("Compared with kg"), { target: { value: "smaller" } });
  fireEvent.change(dialog.getByLabelText("How many mg make one kg?"), { target: { value: "1000000" } });
  fireEvent.click(dialog.getByRole("button", { name: /^add unit$/i }));

  await waitFor(() =>
    expect(createUoM).toHaveBeenCalledWith(
      expect.objectContaining({ category_id: "c1", name: "mg", uom_type: "smaller", factor: "1000000" }),
    ),
  );
  expect((createUoM as jest.Mock).mock.calls[0][0].factor_inv).toBeUndefined();
});

it("asks an older category without a base unit for one before anything else", async () => {
  (createUoM as jest.Mock).mockResolvedValue({});
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Old" });

  const old = within(section("Old"));
  expect(old.getByText(/Old has no base unit yet/)).toBeInTheDocument();
  expect(old.queryByRole("button", { name: /add unit/i })).not.toBeInTheDocument();

  fireEvent.click(old.getByRole("button", { name: /set base unit/i }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("Set the base unit of Old")).toBeInTheDocument();
  expect(dialog.queryByLabelText(/compared with/i)).not.toBeInTheDocument();

  fireEvent.change(dialog.getByLabelText(/^name/i), { target: { value: "each" } });
  fireEvent.click(dialog.getByRole("button", { name: /set base unit/i }));
  await waitFor(() =>
    expect(createUoM).toHaveBeenCalledWith(
      expect.objectContaining({ category_id: "c3", name: "each", uom_type: "reference" }),
    ),
  );
});

it("keeps a base unit with its category, and seeded categories in place", async () => {
  render(<UoMPage />);
  await screen.findByRole("region", { name: "sam" });
  expand("sam");

  const sam = within(section("sam"));
  expect(sam.queryByRole("button", { name: "Delete sergio" })).not.toBeInTheDocument();
  expect(sam.getByRole("button", { name: "Delete megasergio" })).toBeInTheDocument();
  expect(sam.getByRole("button", { name: "Delete sam" })).toBeInTheDocument();
  expect(within(section("Weight")).queryByRole("button", { name: "Delete Weight" })).not.toBeInTheDocument();
});

it("will not take a rounding or a size below zero", async () => {
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  fireEvent.click(within(section("Weight")).getByRole("button", { name: /add unit/i }));
  const dialog = within(screen.getByRole("dialog"));
  const rounding = dialog.getByLabelText(/^rounding$/i);
  const size = dialog.getByLabelText("How many kg are in one of this unit?");

  // `false` means the key was cancelled, so no minus reaches either field.
  expect(fireEvent.keyDown(rounding, { key: "-" })).toBe(false);
  expect(fireEvent.keyDown(size, { key: "-" })).toBe(false);

  // A pasted negative is refused on save.
  fireEvent.change(dialog.getByLabelText(/^name/i), { target: { value: "mg" } });
  fireEvent.change(dialog.getByLabelText("How many kg are in one mg?"), { target: { value: "5" } });
  fireEvent.change(rounding, { target: { value: "-0.01" } });
  fireEvent.click(dialog.getByRole("button", { name: /^add unit$/i }));

  expect(await dialog.findByText("Rounding must be greater than zero.")).toBeInTheDocument();
  expect(createUoM).not.toHaveBeenCalled();
});

it("folds every category until it is opened", async () => {
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  const header = within(section("Weight")).getByRole("button", { name: /^Weight / });
  expect(header).toHaveAttribute("aria-expanded", "false");
  // The header still says what is inside.
  expect(header).toHaveTextContent("Base unit: kg");
  expect(header).toHaveTextContent("3 units");
  expect(within(section("Weight")).getByText("1000 g = 1 kg")).not.toBeVisible();

  fireEvent.click(header);

  expect(header).toHaveAttribute("aria-expanded", "true");
  expect(within(section("Weight")).getByText("1000 g = 1 kg")).toBeVisible();
});

it("opens whatever a search matches", async () => {
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  fireEvent.change(screen.getByPlaceholderText(/search categories or units/i), { target: { value: "megas" } });

  const sam = within(section("sam"));
  expect(sam.getByRole("button", { name: /^sam / })).toHaveAttribute("aria-expanded", "true");
  expect(sam.getByText("1 megasergio = 10 sergio")).toBeVisible();
  expect(screen.queryByRole("region", { name: "Weight" })).not.toBeInTheDocument();
});

it("opens and folds every category at once", async () => {
  render(<UoMPage />);
  await screen.findByRole("region", { name: "Weight" });

  fireEvent.click(screen.getByRole("button", { name: "Expand all" }));
  for (const name of ["Weight", "sam", "Old"]) {
    expect(within(section(name)).getByRole("button", { name: new RegExp(`^${name} `) })).toHaveAttribute("aria-expanded", "true");
  }

  fireEvent.click(screen.getByRole("button", { name: "Collapse all" }));
  expect(within(section("Weight")).getByRole("button", { name: /^Weight / })).toHaveAttribute("aria-expanded", "false");
});

it("opens the category a unit was just added to", async () => {
  (createUoM as jest.Mock).mockResolvedValue({});
  render(<UoMPage />);
  await screen.findByRole("region", { name: "sam" });

  fireEvent.click(within(section("sam")).getByRole("button", { name: /add unit/i }));
  const dialog = within(screen.getByRole("dialog"));
  fireEvent.change(dialog.getByLabelText(/^name/i), { target: { value: "gigasergio" } });
  fireEvent.change(dialog.getByLabelText("How many sergio are in one gigasergio?"), { target: { value: "100" } });
  fireEvent.click(dialog.getByRole("button", { name: /^add unit$/i }));

  await waitFor(() =>
    expect(within(section("sam")).getByRole("button", { name: /^sam / })).toHaveAttribute("aria-expanded", "true"),
  );
});
