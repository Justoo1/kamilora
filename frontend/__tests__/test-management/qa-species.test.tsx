import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { SpeciesPoliciesContent } from "@/app/(dashboard)/tests/components/SpeciesPoliciesContent";
import { AnimalHeaderForm } from "@/app/(dashboard)/tests/components/AnimalHeaderForm";
import type { TestSystem } from "@/lib/test-management";

/**
 * QA round, species policies and strains (2026-10-12):
 * - "Weights in" starts on kg and saves it;
 * - an empty Set up has nothing to save, so the row stays "Set up";
 * - an unused species can be deleted by whoever may delete one in HR;
 * - Strain is on the animal's form, filtered by its species, and locked once
 *   recorded for anyone without "amend identity".
 */

const upsertSpeciesPolicy = jest.fn();
const deleteSpecies = jest.fn();
const getStrains = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getSpeciesPolicies: async () => [],
  // This deployment keeps no TB tests (FEATURE_TB_TEST_TAB=false).
  getEnabledRecordTypes: async () => ["temperatures", "vaccinations", "physical-exams"],
  upsertSpeciesPolicy: (body: unknown) => upsertSpeciesPolicy(body),
  deleteSpecies: (id: string) => deleteSpecies(id),
  getStrains: (params: unknown) => getStrains(params),
  getColonyStatuses: async () => [],
  getLocations: async () => [],
  getTestSystems: async () => ({ items: [], total: 0, page: 1, size: 10, pages: 1 }),
  createTestSystem: jest.fn(),
  updateTestSystem: jest.fn(),
}));
jest.mock("@/lib/hr", () => ({
  getSpeciesList: async () => [
    { id: "s1", name: "Rat" },
    { id: "s2", name: "Beagle Dog" },
  ],
  createSpecies: jest.fn(),
}));

let mockGroups: { app_name: string; permissions: string[] }[] = [];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: mockGroups },
      accessToken: "t",
    },
  }),
}));

const MANAGER = { app_name: "test_management", permissions: ["read", "create", "update", "configure"] };
const USER = { app_name: "test_management", permissions: ["read", "create", "update"] };
const HR_DELETE = { app_name: "hr_training_config", permissions: ["read", "create", "update", "delete"] };

beforeEach(() => {
  jest.clearAllMocks();
  mockGroups = [MANAGER];
  getStrains.mockResolvedValue([{ id: "st1", name: "Sprague-Dawley", is_active: true, species_id: "s1" }]);
});

async function openSetUp() {
  render(<SpeciesPoliciesContent />);
  fireEvent.click(await screen.findByRole("button", { name: "Set up policy for Rat" }));
  return within(await screen.findByRole("dialog"));
}

describe("a species policy", () => {
  it("says which records apply: rodents are not vaccinated", async () => {
    // User feedback, 2026-11-19.
    upsertSpeciesPolicy.mockResolvedValue({});
    const dialog = await openSetUp();
    const vaccinations = await dialog.findByLabelText("Vaccinations");
    expect(vaccinations).toBeChecked();
    // A type the deployment has switched off is not asked about.
    await waitFor(() => expect(dialog.queryByLabelText("TB Testing")).not.toBeInTheDocument());
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();

    fireEvent.click(vaccinations);
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(upsertSpeciesPolicy).toHaveBeenCalledWith(
        expect.objectContaining({ species_id: "s1", not_applicable_record_types: ["vaccinations"] }),
      ),
    );
  });

  it("starts on kg, offering kg and g only", async () => {
    const dialog = await openSetUp();
    const unit = dialog.getByLabelText("Weights in") as HTMLSelectElement;
    expect(unit).toHaveValue("kilograms");
    expect(Array.from(unit.options).map((o) => o.textContent)).toEqual(["kg", "g"]);
  });

  it("has nothing to save until a value is entered, and then saves kg", async () => {
    upsertSpeciesPolicy.mockResolvedValue({});
    const dialog = await openSetUp();
    expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(dialog.getByText(/Enter at least one value to save a policy\./)).toBeVisible();
    fireEvent.change(dialog.getByLabelText("Rest after a study (days)"), { target: { value: "30" } });
    expect(dialog.getByRole("button", { name: "Save" })).toBeEnabled();
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(upsertSpeciesPolicy).toHaveBeenCalledWith(
        expect.objectContaining({ species_id: "s1", rest_days_after_study: 30, weight_unit: "kilograms" }),
      ),
    );
  });
});

describe("deleting a species", () => {
  it("is offered to someone who may delete species in HR, and says why it is refused", async () => {
    mockGroups = [MANAGER, HR_DELETE];
    deleteSpecies.mockRejectedValue(new Error("Rat is used by 2 test systems, so it cannot be deleted."));
    render(<SpeciesPoliciesContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Rat" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Delete “Rat”?")).toBeVisible();
    fireEvent.click(dialog.getByRole("button", { name: "Delete" }));
    expect(await dialog.findByText("Rat is used by 2 test systems, so it cannot be deleted.")).toBeVisible();
    expect(deleteSpecies).toHaveBeenCalledWith("s1");
  });

  it("is not offered without HR's right", async () => {
    render(<SpeciesPoliciesContent />);
    await screen.findByRole("button", { name: "Set up policy for Rat" });
    expect(screen.queryByRole("button", { name: "Delete Rat" })).not.toBeInTheDocument();
  });
});

const ANIMAL = {
  id: "a1",
  name: "R-1",
  species: { id: "s1", name: "Rat" },
  strain: null,
  sex: "male",
  status: null,
  location: null,
  maternal_chip_id: null,
  paternal_chip_id: null,
  born_in_house: null,
  date_of_birth: null,
  date_of_death: null,
  chip_id: null,
  temperament: null,
  additional_notes: null,
  is_active: true,
} as unknown as TestSystem;

describe("the animal's strain", () => {
  it("is picked from the strains of the species chosen", async () => {
    mockGroups = [USER];
    render(<AnimalHeaderForm onSaved={jest.fn()} onCancel={jest.fn()} />);
    await screen.findByRole("option", { name: "Rat" });
    fireEvent.change(screen.getByLabelText(/^Species/), { target: { value: "s1" } });
    await waitFor(() => expect(getStrains).toHaveBeenCalledWith({ species_id: "s1" }));
    expect(await screen.findByRole("option", { name: "Sprague-Dawley" })).toBeInTheDocument();
  });

  it("can be filled in by a User when none is recorded", async () => {
    mockGroups = [USER];
    render(<AnimalHeaderForm animal={ANIMAL} onSaved={jest.fn()} onCancel={jest.fn()} />);
    expect(await screen.findByRole("option", { name: "Sprague-Dawley" })).toBeInTheDocument();
    expect(screen.getByLabelText(/^Strain/)).toBeEnabled();
  });

  it("is locked for a User once recorded", async () => {
    mockGroups = [USER];
    render(
      <AnimalHeaderForm
        animal={{ ...ANIMAL, strain: { id: "st1", name: "Sprague-Dawley" } } as TestSystem}
        onSaved={jest.fn()}
        onCancel={jest.fn()}
      />,
    );
    const strain = screen.getByLabelText(/^Strain/);
    expect(strain).toBeDisabled();
    expect(strain).toHaveValue("Sprague-Dawley");
    // As stored, not title-cased: the capitalize was meant for Sex.
    expect(strain).not.toHaveClass("capitalize");
    expect(screen.getByLabelText(/^Sex/)).toHaveValue("Male");
  });
});
