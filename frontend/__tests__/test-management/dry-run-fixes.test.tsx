import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { LocationsContent } from "@/app/(dashboard)/tests/components/LocationsContent";
import { StrainsContent } from "@/app/(dashboard)/tests/components/StrainsContent";
import { TestSystemListContent } from "@/app/(dashboard)/tests/components/TestSystemListContent";
import { WeightImportContent } from "@/app/(dashboard)/tests/components/WeightImportContent";
import { OverviewContent } from "@/app/(dashboard)/tests/components/OverviewContent";

/**
 * What the how-to guide's dry run found on the screens (2026-10-12), each
 * pinned so it stays fixed:
 * - deleting a catalogue entry asks first, and an in-use refusal shows in the dialog;
 * - renaming a strain closes its row, as the other catalogues do;
 * - a list opened from a species card says so, and can be widened again
 *   (since 2026-11-07 through the list's own species filter);
 * - the import's matched rows show dates in the company's format;
 * - a Viewer is not told to press a button they do not have;
 * - Configuration opened by its address shows a User no buttons the server refuses.
 */

const mockReplace = jest.fn();
let mockParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  useSearchParams: () => mockParams,
  useRouter: () => ({ push: jest.fn(), replace: mockReplace }),
  usePathname: () => "/tests/test-systems",
}));
jest.mock("next/link", () => {
  const Link = ({ children, href, className }: { children: React.ReactNode; href: string; className?: string }) => (
    <a href={href} className={className}>
      {children}
    </a>
  );
  Link.displayName = "Link";
  return Link;
});

let mockPermissions = ["read", "create", "update", "configure"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions: mockPermissions }] },
      accessToken: "t",
    },
  }),
}));

const getLocations = jest.fn();
const deleteLocation = jest.fn();
const getStrains = jest.fn();
const updateStrain = jest.fn();
const getTestSystems = jest.fn();
const importWeights = jest.fn();
const getSpeciesBoard = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getLocations: () => getLocations(),
  createLocation: jest.fn(),
  updateLocation: jest.fn(),
  deleteLocation: (id: string) => deleteLocation(id),
  getStrains: () => getStrains(),
  createStrain: jest.fn(),
  updateStrain: (id: string, body: unknown) => updateStrain(id, body),
  deleteStrain: jest.fn(),
  getTestSystems: (q: unknown) => getTestSystems(q),
  getSpeciesPolicies: async () => [{ id: "p1", species_id: "s1", display_name: "Marmoset", weight_unit: "grams" }],
  importWeights: (file: File, opts: unknown) => importWeights(file, opts),
  getSpeciesBoard: () => getSpeciesBoard(),
}));
jest.mock("@/lib/hr", () => ({
  getSpeciesList: async () => [
    { id: "s1", name: "Callithrix jacchus" },
    { id: "s2", name: "Beagle Dog" },
  ],
}));

beforeEach(() => {
  jest.clearAllMocks();
  mockParams = new URLSearchParams();
  mockPermissions = ["read", "create", "update", "configure"];
  getLocations.mockResolvedValue([
    { id: "l1", name: "Cage 142-3", is_active: true, notes: "Room 142" },
    { id: "l2", name: "Run B-3", is_active: true, notes: null },
  ]);
  getStrains.mockResolvedValue([
    { id: "st1", name: "Common marmoset", is_active: true, species_id: "s1", species: { id: "s1", name: "Callithrix jacchus" } },
  ]);
  updateStrain.mockResolvedValue({});
  getTestSystems.mockResolvedValue({ items: [], total: 0, page: 1, size: 25, pages: 1 });
});

describe("deleting a catalogue entry", () => {
  it("asks first, and deletes only once confirmed", async () => {
    deleteLocation.mockResolvedValue(undefined);
    render(<LocationsContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Run B-3" }));
    expect(deleteLocation).not.toHaveBeenCalled();
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Delete “Run B-3”?")).toBeVisible();
    fireEvent.click(dialog.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(deleteLocation).toHaveBeenCalledWith("l2"));
  });

  it("shows an in-use refusal in the dialog, and no Deactivate advice", async () => {
    deleteLocation.mockRejectedValue(
      new Error("Test systems are housed at that location. Move them out before deleting it."),
    );
    render(<LocationsContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Cage 142-3" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await dialog.findByText(/Move them out before deleting it\./)).toBeVisible();
    expect(screen.queryByText(/deactivate/i)).not.toBeInTheDocument();
  });
});

it("closes a strain's row once its new name is saved", async () => {
  render(<StrainsContent />);
  fireEvent.click(await screen.findByRole("button", { name: "Edit Common marmoset" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Strain name" }), {
    target: { value: "Common marmoset (C. jacchus)" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(updateStrain).toHaveBeenCalledWith("st1", { name: "Common marmoset (C. jacchus)" }));
  await waitFor(() => expect(screen.queryByRole("textbox", { name: "Strain name" })).not.toBeInTheDocument());
});

describe("the list opened from a species card", () => {
  it("names the species, by this module's name for it, and can be widened", async () => {
    mockParams = new URLSearchParams("species_id=s1");
    render(<TestSystemListContent />);
    await waitFor(() => expect(getTestSystems).toHaveBeenCalledWith(expect.objectContaining({ species_id: "s1" })));
    const filter = await screen.findByLabelText("Species");
    await waitFor(() => expect(filter).toHaveTextContent("Marmoset"));
    fireEvent.click(filter);
    fireEvent.mouseDown(await screen.findByText("Any species"));
    await waitFor(() =>
      expect(getTestSystems).toHaveBeenLastCalledWith(expect.objectContaining({ species_id: undefined })),
    );
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("narrows the plain list to a species from the list itself", async () => {
    render(<TestSystemListContent />);
    const filter = await screen.findByLabelText("Species");
    expect(filter).toHaveTextContent("Any species");
    fireEvent.click(filter);
    fireEvent.mouseDown(await screen.findByText("Beagle Dog"));
    await waitFor(() => expect(getTestSystems).toHaveBeenLastCalledWith(expect.objectContaining({ species_id: "s2" })));
    expect(window.location.search).toContain("species_id=s2");
  });
});

it("shows an imported row's date in the company's format", async () => {
  importWeights.mockResolvedValue({
    total_rows: 1,
    to_create: 1,
    to_update: 0,
    errors: 0,
    rows: [
      {
        row_number: 2,
        match_value: "M2519",
        test_system_id: "a1",
        test_system_name: "M2519",
        weighed_on: "2026-10-05",
        action: "create",
        error: null,
      },
    ],
  });
  const { container } = render(<WeightImportContent />);
  const input = container.querySelector("#weight-import-file") as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File(["x"], "weights.csv", { type: "text/csv" })] } });
  fireEvent.click(screen.getByRole("button", { name: "Preview" }));
  const table = within(await screen.findByRole("table"));
  expect(table.getByText("10/05/2026")).toBeVisible();
  expect(screen.getByText(/Dates are read in the company.s date format/)).toBeVisible();
});

describe("an empty colony", () => {
  it("tells somebody who can create to use New Test System", async () => {
    getSpeciesBoard.mockResolvedValue([]);
    render(<OverviewContent />);
    expect(await screen.findByText(/Use New Test System above/)).toBeVisible();
  });

  it("does not tell a Viewer to press a button they do not have", async () => {
    mockPermissions = ["read"];
    getSpeciesBoard.mockResolvedValue([]);
    render(<OverviewContent />);
    expect(await screen.findByText("No test systems have been recorded yet.")).toBeVisible();
    expect(screen.queryByText(/Use New Test System/)).not.toBeInTheDocument();
  });
});

describe("Configuration opened by its address", () => {
  it("tells a User it is for Managers and Admins, with no buttons", async () => {
    mockPermissions = ["read", "create", "update", "import_weights"];
    const { ConfigurationContent } = await import("@/app/(dashboard)/tests/components/ConfigurationContent");
    render(<ConfigurationContent />);
    expect(screen.getByText("Configuration is for Test System Super Users")).toBeVisible();
    expect(screen.queryByRole("tab", { name: "Locations" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add / })).not.toBeInTheDocument();
  });

  it("opens for a Manager", async () => {
    const { ConfigurationContent } = await import("@/app/(dashboard)/tests/components/ConfigurationContent");
    render(<ConfigurationContent />);
    expect(screen.getByRole("tab", { name: "Locations" })).toBeVisible();
    expect(screen.queryByText("Configuration is for Test System Super Users")).not.toBeInTheDocument();
  });
});
