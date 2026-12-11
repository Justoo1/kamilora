/**
 * Strains: the species is editable (Nii, 2026-10-15).
 *
 * What a user leans on: Edit on a strain offers its species as a searchable
 * pick beside the name; saving sends the species only when it changed, so a
 * plain rename stays a rename (an in-use strain can still be renamed while
 * the server refuses to move it); and the Add row's species is the same kind
 * of pick.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { StrainsContent } from "@/app/(dashboard)/tests/components/StrainsContent";

const getStrains = jest.fn();
const updateStrain = jest.fn();
const createStrain = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/tests/config",
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u-1", email: "vet@test.com", full_name: "A Vet", groups: [] },
      accessToken: "token",
    },
  }),
}));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getStrains: () => getStrains(),
  updateStrain: (id: string, body: unknown) => updateStrain(id, body),
  createStrain: (body: unknown) => createStrain(body),
  deleteStrain: jest.fn(),
}));
jest.mock("@/lib/hr", () => ({
  getSpeciesList: async () => [
    { id: "s-dog", name: "Beagle Dog" },
    { id: "s-rat", name: "Rat" },
  ],
}));

beforeEach(() => {
  jest.clearAllMocks();
  getStrains.mockResolvedValue([
    { id: "st1", name: "Sprague-Dawley", is_active: true, species_id: "s-dog", species: { id: "s-dog", name: "Beagle Dog" } },
  ]);
  updateStrain.mockResolvedValue({});
  createStrain.mockResolvedValue({});
});

describe("editing a strain", () => {
  it("offers the species beside the name and sends it once changed", async () => {
    render(<StrainsContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Sprague-Dawley" }));

    const species = screen.getByLabelText("Species");
    expect(species).toHaveTextContent("Beagle Dog");
    fireEvent.click(species);
    fireEvent.mouseDown(await screen.findByText("Rat"));
    expect(species).toHaveTextContent("Rat");

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(updateStrain).toHaveBeenCalledWith("st1", { name: "Sprague-Dawley", species_id: "s-rat" }),
    );
    await waitFor(() => expect(screen.queryByRole("textbox", { name: "Strain name" })).not.toBeInTheDocument());
  });

  it("opens the species list over the page, not inside the table", async () => {
    /* Nii, 2026-10-23: "when editing a strain, and modifying the species, the
       dropdown gets inside the container". The table scrolls sideways on a
       narrow screen, which clips anything that hangs out of it. */
    render(<StrainsContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Sprague-Dawley" }));
    fireEvent.click(screen.getByLabelText("Species"));

    const option = await screen.findByText("Rat");
    expect(option.closest("table")).toBeNull();
    expect(option.closest("[data-floating-list]")).not.toBeNull();
  });

  it("sends no species on a plain rename", async () => {
    render(<StrainsContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Sprague-Dawley" }));
    expect(screen.getByLabelText("Species")).toHaveTextContent("Beagle Dog");
    fireEvent.change(screen.getByRole("textbox", { name: "Strain name" }), { target: { value: "Wistar" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(updateStrain).toHaveBeenCalledWith("st1", { name: "Wistar" }));
  });
});

it("adds a strain under a species picked from a searchable list", async () => {
  render(<StrainsContent />);
  await screen.findByRole("button", { name: "Edit Sprague-Dawley" });
  fireEvent.click(screen.getByRole("button", { name: "Add strain" }));

  const species = screen.getByLabelText("Species");
  expect(species.tagName).toBe("BUTTON");
  expect(species).toHaveTextContent("Pick a species");
  fireEvent.click(species);
  fireEvent.mouseDown(await screen.findByText("Rat"));
  fireEvent.change(screen.getByLabelText("Strain name"), { target: { value: "Wistar" } });
  const [, submit] = screen.getAllByRole("button", { name: "Add strain" });
  fireEvent.click(submit);

  await waitFor(() => expect(createStrain).toHaveBeenCalledWith({ species_id: "s-rat", name: "Wistar" }));
});
