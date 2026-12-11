import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TestSystemFormContent } from "@/app/(dashboard)/tests/components/TestSystemFormContent";

/**
 * Maternal and Paternal Chip ID offer the colony's chips as you type (Nii,
 * 2026-10-09): from the third character, matched on chip ID or ID number,
 * the right sex or none recorded, picked with a click so a mistyped digit
 * cannot record a parent that does not exist. No dropdown arrow.
 */

jest.mock("next/navigation", () => ({ useRouter: () => ({ push: jest.fn() }) }));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "test_management", permissions: ["read", "create", "update"] }],
      },
      accessToken: "t",
    },
  }),
}));
jest.mock("@/lib/hr", () => ({
  getSpeciesList: jest.fn(async () => [{ id: "s1", name: "Marmoset" }]),
  createSpecies: jest.fn(),
}));

const getTestSystems = jest.fn();
const createTestSystem = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getTestSystems: (params: unknown) => getTestSystems(params),
  createTestSystem: (body: unknown) => createTestSystem(body),
  getColonyStatuses: jest.fn(async () => []),
  getLocations: jest.fn(async () => []),
  getSpeciesPolicies: jest.fn(async () => []),
}));

const animal = (id: string, name: string, chip: string, sex: string | null) => ({
  id,
  name,
  chip_id: chip,
  sex,
  species: { id: "s1", name: "Marmoset" },
});
const dam = (id: string, name: string, chip: string) => animal(id, name, chip, "female");

beforeEach(() => {
  jest.clearAllMocks();
  getTestSystems.mockResolvedValue({
    items: [dam("a1", "F2393", "956000016208001"), dam("a2", "F2401", "956000016208777")],
    total: 2,
    page: 1,
    size: 10,
  });
  createTestSystem.mockResolvedValue({ id: "a9", name: "TS00099" });
});

it("offers the colony's dams after three characters and fills the picked chip", async () => {
  render(<TestSystemFormContent />);
  const maternal = (await screen.findByLabelText("Maternal Chip ID")) as HTMLInputElement;

  fireEvent.change(maternal, { target: { value: "F2" } });
  // Two characters: nothing is asked for yet.
  await new Promise((r) => setTimeout(r, 300));
  expect(getTestSystems).not.toHaveBeenCalled();

  fireEvent.change(maternal, { target: { value: "F23" } });
  const list = await screen.findByRole("listbox");
  await waitFor(() =>
    expect(getTestSystems).toHaveBeenCalledWith({ q: "F23", size: 25, include_archived: true }),
  );
  fireEvent.mouseDown(within(list).getByText("956000016208001 · F2393"));
  expect(maternal).toHaveValue("956000016208001");
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
});

it("offers sires, and animals with no sex recorded, but never a female", async () => {
  getTestSystems.mockResolvedValue({
    items: [
      animal("m1", "M2273", "956000016207771", "male"),
      animal("u1", "TS00001", "956000016207772", null),
      dam("f1", "F2393", "956000016208001"),
    ],
    total: 3,
    page: 1,
    size: 25,
  });
  render(<TestSystemFormContent />);
  const paternal = (await screen.findByLabelText("Paternal Chip ID")) as HTMLInputElement;
  fireEvent.change(paternal, { target: { value: "95600" } });
  const list = await screen.findByRole("listbox");
  const options = within(list).getAllByRole("option").map((o) => o.textContent);
  expect(options).toEqual([
    "956000016207771 · M2273",
    "956000016207772 · TS00001 (sex not recorded)",
  ]);
});

it("still takes a chip typed by hand when nothing matches", async () => {
  getTestSystems.mockResolvedValue({ items: [], total: 0, page: 1, size: 25 });
  render(<TestSystemFormContent />);
  const paternal = (await screen.findByLabelText("Paternal Chip ID")) as HTMLInputElement;
  fireEvent.change(paternal, { target: { value: "9560000162099" } });
  await waitFor(() => expect(getTestSystems).toHaveBeenCalled());
  // Bought-in sires are not in the colony; the typed chip stays.
  expect(paternal).toHaveValue("9560000162099");
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
});
