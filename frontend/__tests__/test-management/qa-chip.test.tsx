import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AnimalHeaderForm } from "@/app/(dashboard)/tests/components/AnimalHeaderForm";
import type { TestSystem } from "@/lib/test-management";

/**
 * A chip ID is at least 4 characters (Nii, 2026-10-12), said before the
 * request as the server says it after. An animal carrying an older short chip
 * still saves other edits.
 */

const createTestSystem = jest.fn();
const updateTestSystem = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getStrains: async () => [],
  getColonyStatuses: async () => [],
  getLocations: async () => [],
  getTestSystems: async () => ({ items: [], total: 0, page: 1, size: 10, pages: 1 }),
  createTestSystem: (body: unknown) => createTestSystem(body),
  updateTestSystem: (id: string, body: unknown) => updateTestSystem(id, body),
}));
jest.mock("@/lib/hr", () => ({
  getSpeciesList: async () => [{ id: "s1", name: "Rat" }],
  createSpecies: jest.fn(),
}));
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

const MESSAGE = "A chip ID is at least 4 characters.";

beforeEach(() => {
  jest.clearAllMocks();
  createTestSystem.mockResolvedValue({ id: "a1" });
  updateTestSystem.mockResolvedValue({ id: "a1" });
});

it("refuses a chip ID under four characters before saving", async () => {
  render(<AnimalHeaderForm onSaved={jest.fn()} onCancel={jest.fn()} />);
  await screen.findByRole("option", { name: "Rat" });
  fireEvent.change(screen.getByLabelText(/^Species/), { target: { value: "s1" } });
  fireEvent.change(screen.getByLabelText(/^Chip ID/), { target: { value: "A12" } });
  fireEvent.click(screen.getByRole("button", { name: "Create test system" }));
  expect(await screen.findByText(MESSAGE)).toBeVisible();
  expect(createTestSystem).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText(/^Chip ID/), { target: { value: "A123" } });
  fireEvent.click(screen.getByRole("button", { name: "Create test system" }));
  await waitFor(() => expect(createTestSystem).toHaveBeenCalled());
});

it("still saves an animal whose older chip is short, when the chip is left alone", async () => {
  const animal = {
    id: "a1",
    name: "R-1",
    species: { id: "s1", name: "Rat" },
    strain: null,
    sex: null,
    status: null,
    location: null,
    chip_id: "12",
    is_active: true,
  } as unknown as TestSystem;
  render(<AnimalHeaderForm animal={animal} onSaved={jest.fn()} onCancel={jest.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(updateTestSystem).toHaveBeenCalled());
  expect(screen.queryByText(MESSAGE)).not.toBeInTheDocument();
});
