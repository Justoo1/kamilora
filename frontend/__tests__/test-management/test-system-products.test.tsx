import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TestSystemProductsContent } from "@/app/(dashboard)/tests/components/TestSystemProductsContent";

/**
 * Which products are live animals (NAP-212), as a short list of the flagged
 * ones with a search to add more — not the whole catalogue (Nii, 2026-10-06).
 */

const getTestSystemProducts = jest.fn();
const searchProductOptions = jest.fn();
const updateTestSystemProduct = jest.fn();
let permissions = ["read", "configure"];

jest.mock("next/navigation", () => ({ useRouter: () => ({ push: jest.fn() }) }));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions }] },
      accessToken: "t",
    },
  }),
}));
jest.mock("@/lib/hr", () => ({ getSpeciesList: async () => [{ id: "s1", name: "Marmoset" }, { id: "s2", name: "Beagle Dog" }] }));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getTestSystemProducts: () => getTestSystemProducts(),
  searchProductOptions: (q: string) => searchProductOptions(q),
  // This module's own save, under configure: the Products app's update needed
  // a Products role too (how-to dry run, 2026-10-12).
  updateTestSystemProduct: (id: string, changes: unknown) => updateTestSystemProduct(id, changes),
}));

const flagged = {
  id: "p1",
  name: "Marmoset, male, 350 g",
  default_code: "MARM-M",
  is_test_system: true,
  species_id: "s1",
  species: { id: "s1", name: "Marmoset" },
  sex: "male",
};

beforeEach(() => {
  jest.clearAllMocks();
  permissions = ["read", "configure"];
  getTestSystemProducts.mockResolvedValue([flagged]);
  searchProductOptions.mockResolvedValue([]);
  updateTestSystemProduct.mockImplementation(async (id: string, changes: Record<string, unknown>) => ({ id, ...changes }));
});

it("lists only the products flagged as test systems", async () => {
  render(<TestSystemProductsContent />);
  const table = within(await screen.findByRole("table"));
  expect(table.getByText("Marmoset, male, 350 g")).toBeVisible();
  expect(table.getByLabelText("Species for Marmoset, male, 350 g")).toHaveValue("s1");
  expect(table.getByLabelText("Sex for Marmoset, male, 350 g")).toHaveValue("male");
  expect(getTestSystemProducts).toHaveBeenCalledTimes(1);
});

it("finds a product by name and adds it as a test system", async () => {
  searchProductOptions.mockResolvedValue([
    { id: "p2", name: "Beagle, female", default_code: "BGL-F", is_test_system: false, species_id: null, species: null, sex: null },
    flagged,
  ]);
  render(<TestSystemProductsContent />);
  await screen.findByRole("table");
  fireEvent.change(screen.getByLabelText("Find a product to add"), { target: { value: "bea" } });
  const option = await screen.findByRole("option", { name: /Beagle, female/ });
  // The one already listed is not offered again.
  expect(screen.queryByRole("option", { name: /Marmoset, male/ })).not.toBeInTheDocument();
  fireEvent.click(within(option).getByRole("button"));
  await waitFor(() => expect(updateTestSystemProduct).toHaveBeenCalledWith("p2", { is_test_system: true }));
  expect(searchProductOptions).toHaveBeenCalledWith("bea");
});

it("flags a missing species and clears species and sex when the flag comes off", async () => {
  getTestSystemProducts.mockResolvedValue([{ ...flagged, species_id: null, species: null, sex: null }]);
  render(<TestSystemProductsContent />);
  const table = within(await screen.findByRole("table"));
  expect(table.getByText("Species needed")).toBeVisible();
  fireEvent.click(table.getByRole("button", { name: "Remove Marmoset, male, 350 g from test systems" }));
  await waitFor(() =>
    expect(updateTestSystemProduct).toHaveBeenCalledWith("p1", { is_test_system: false, species_id: null, sex: null }),
  );
});

it("is read-only without configure", async () => {
  permissions = ["read"];
  render(<TestSystemProductsContent />);
  const table = within(await screen.findByRole("table"));
  expect(screen.queryByLabelText("Find a product to add")).not.toBeInTheDocument();
  expect(table.queryByRole("combobox")).not.toBeInTheDocument();
  expect(table.getByText("Marmoset")).toBeVisible();
});
