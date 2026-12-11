import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";
import { PhysicalExamsTab } from "@/app/(dashboard)/tests/components/PhysicalExamsTab";
import { SpeciesPoliciesContent } from "@/app/(dashboard)/tests/components/SpeciesPoliciesContent";
import { WeightImportContent } from "@/app/(dashboard)/tests/components/WeightImportContent";
import { TestSystemDetailContent } from "@/app/(dashboard)/tests/components/TestSystemDetailContent";

/**
 * QA round, forms and modals (2026-10-12):
 * - required fields carry an asterisk;
 * - a save's refusal shows in the popup that made it, under the field where it
 *   can be told, and a number or date the server would refuse is caught first;
 * - no date of the animal's can be before its date of birth;
 * - an archived animal shows one Archived tag;
 * - Import Weights hands out its template.
 */

const weightsCreate = jest.fn();
const vaccinationsCreate = jest.fn();
const examsCreate = jest.fn();
const upsertSpeciesPolicy = jest.fn();
const fetchWeightImportTemplate = jest.fn();
const getTestSystem = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  weights: { list: async () => [], create: (...a: unknown[]) => weightsCreate(...a), update: jest.fn(), remove: jest.fn() },
  vaccinations: {
    list: async () => [],
    create: (...a: unknown[]) => vaccinationsCreate(...a),
    update: jest.fn(),
    remove: jest.fn(),
  },
  getVaccines: async () => [
    { id: "vx1", name: "Rabies", sequence: 10, is_active: true },
    { id: "vx2", name: "Bordetella", sequence: 20, is_active: true },
  ],
  studyAssignments: { list: async () => [], create: jest.fn(), update: jest.fn(), remove: jest.fn() },
  physicalExams: { list: async () => [], create: (...a: unknown[]) => examsCreate(...a), update: jest.fn(), remove: jest.fn() },
  getSpeciesPolicies: async () => [],
  upsertSpeciesPolicy: (body: unknown) => upsertSpeciesPolicy(body),
  fetchWeightImportTemplate: () => fetchWeightImportTemplate(),
  getTestSystem: (id: string) => getTestSystem(id),
  getLocations: async () => [],
  getStudyOptions: async () => [],
  getClientOptions: async () => [],
}));
jest.mock("@/lib/hr", () => ({
  getSpeciesList: async () => [{ id: "s1", name: "Rat" }],
  createSpecies: jest.fn(),
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: async () => [{ id: "u1", email: "me@lab.test", full_name: "Me", active: true }],
}));
jest.mock("next/navigation", () => ({ useRouter: () => ({ push: jest.fn() }) }));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>;
  Link.displayName = "Link";
  return Link;
});
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "test_management", permissions: ["read", "create", "update", "configure"] }],
      },
      accessToken: "t",
    },
  }),
}));

beforeEach(() => {
  jest.clearAllMocks();
  weightsCreate.mockResolvedValue({ id: "w1" });
  vaccinationsCreate.mockResolvedValue({ id: "v1" });
});

async function openPopup(kind: "weights" | "vaccinations", birthDate?: string) {
  render(<RecordsTab testSystemId="a1" kind={kind} weightUnit="grams" birthDate={birthDate} />);
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  return within(await screen.findByRole("dialog"));
}

describe("required fields", () => {
  it("are marked with an asterisk", async () => {
    const dialog = await openPopup("vaccinations");
    expect(dialog.getByLabelText("Date *")).toBeVisible();
    expect(dialog.getByLabelText("Vaccine *")).toBeVisible();
  });
});

describe("the vaccination form", () => {
  // Date, Next due date, Performed By and the vaccine given, in place of
  // Date, Duration and Unit (user feedback, 2026-11-18).
  it("asks which vaccine, who gave it and when the next is due", async () => {
    const dialog = await openPopup("vaccinations");
    expect(dialog.getByLabelText("Next due date")).toBeVisible();
    expect(dialog.getByLabelText("Performed By")).toBeVisible();
    expect(dialog.queryByLabelText(/Duration/)).not.toBeInTheDocument();
    expect(dialog.queryByLabelText(/^Unit/)).not.toBeInTheDocument();
    // The list from Configuration.
    expect(await dialog.findByRole("option", { name: "Rabies" })).toBeInTheDocument();
    expect(dialog.getByRole("option", { name: "Bordetella" })).toBeInTheDocument();
  });

  it("sends the vaccine and the next due date", async () => {
    const dialog = await openPopup("vaccinations");
    await dialog.findByRole("option", { name: "Bordetella" });
    fireEvent.change(dialog.getByLabelText("Date *"), { target: { value: "2026-01-10" } });
    fireEvent.change(dialog.getByLabelText("Next due date"), { target: { value: "2027-01-10" } });
    fireEvent.change(dialog.getByLabelText("Vaccine *"), { target: { value: "vx2" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));

    await waitFor(() => expect(vaccinationsCreate).toHaveBeenCalled());
    expect(vaccinationsCreate.mock.calls[0][1]).toMatchObject({
      given_on: "2026-01-10",
      next_due_on: "2027-01-10",
      vaccine_id: "vx2",
    });
  });

  it("will not save without a vaccine", async () => {
    const dialog = await openPopup("vaccinations");
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    expect(await dialog.findByText("Required.")).toBeVisible();
    expect(vaccinationsCreate).not.toHaveBeenCalled();
  });

  it("leaves the next due date out for a one-off", async () => {
    const dialog = await openPopup("vaccinations");
    await dialog.findByRole("option", { name: "Rabies" });
    fireEvent.change(dialog.getByLabelText("Vaccine *"), { target: { value: "vx1" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));

    await waitFor(() => expect(vaccinationsCreate).toHaveBeenCalled());
    expect(vaccinationsCreate.mock.calls[0][1]).not.toHaveProperty("next_due_on");
  });

  it("refuses a next due date before the vaccination", async () => {
    const dialog = await openPopup("vaccinations");
    await dialog.findByRole("option", { name: "Rabies" });
    fireEvent.change(dialog.getByLabelText("Date *"), { target: { value: "2026-01-10" } });
    fireEvent.change(dialog.getByLabelText("Next due date"), { target: { value: "2026-01-09" } });
    fireEvent.change(dialog.getByLabelText("Vaccine *"), { target: { value: "vx1" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    expect(await dialog.findByText("Next due date must be on or after Date.")).toBeVisible();
    expect(vaccinationsCreate).not.toHaveBeenCalled();
  });
});

describe("a value the server would refuse", () => {
  it("is said under its field, in the popup, and not sent", async () => {
    const dialog = await openPopup("weights");
    fireEvent.change(dialog.getByLabelText("Weight (grams) *"), { target: { value: "-5" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    expect(await dialog.findByText("Weight (grams) must be greater than 0.")).toBeVisible();
    expect(weightsCreate).not.toHaveBeenCalled();
  });

  it("shows the server's refusal inside the popup, and not after it closes", async () => {
    weightsCreate.mockRejectedValue(new Error("The date is before M2519's date of birth, 03/06/2024."));
    const dialog = await openPopup("weights");
    fireEvent.change(dialog.getByLabelText("Weight (grams) *"), { target: { value: "45" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    expect(await dialog.findByText(/before M2519's date of birth/)).toBeVisible();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByText(/before M2519's date of birth/)).not.toBeInTheDocument();
  });
});

describe("dates before the date of birth", () => {
  it("are greyed out in the picker and refused by the form", async () => {
    const dialog = await openPopup("weights", "2024-03-06");
    const date = dialog.getByLabelText("Date *");
    expect(date).toHaveAttribute("min", "2024-03-06");
    fireEvent.change(dialog.getByLabelText("Weight (grams) *"), { target: { value: "45" } });
    fireEvent.change(date, { target: { value: "2024-03-01" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    expect(await dialog.findByText("The date is before the date of birth, 03/06/2024.")).toBeVisible();
    expect(weightsCreate).not.toHaveBeenCalled();
  });

  it("limit the physical exam's date too", async () => {
    render(<PhysicalExamsTab testSystemId="a1" birthDate="2024-03-06" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const date = dialog.getByLabelText("Date *");
    expect(date).toHaveAttribute("min", "2024-03-06");
    fireEvent.change(date, { target: { value: "2024-01-01" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    expect(await dialog.findByText("The date is before the date of birth, 03/06/2024.")).toBeVisible();
    expect(examsCreate).not.toHaveBeenCalled();
  });
});

describe("the species policy popup", () => {
  it("checks its numbers and shows the server's refusal inside it", async () => {
    upsertSpeciesPolicy.mockRejectedValue(new Error("Something the server said."));
    render(<SpeciesPoliciesContent />);
    fireEvent.click(await screen.findByRole("button", { name: "Set up policy for Rat" }));
    const dialog = within(await screen.findByRole("dialog"));
    fireEvent.change(dialog.getByLabelText("Physical exam every (months)"), { target: { value: "0" } });
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText(/Physical exam every must be a whole number of months/)).toBeVisible();
    expect(upsertSpeciesPolicy).not.toHaveBeenCalled();
    fireEvent.change(dialog.getByLabelText("Physical exam every (months)"), { target: { value: "12" } });
    fireEvent.click(dialog.getByRole("button", { name: "Save" }));
    expect(await dialog.findByText("Something the server said.")).toBeVisible();
  });
});

it("offers the weight import's template", async () => {
  fetchWeightImportTemplate.mockResolvedValue(new Blob(["x"]));
  global.URL.createObjectURL = jest.fn(() => "blob:x");
  global.URL.revokeObjectURL = jest.fn();
  render(<WeightImportContent />);
  fireEvent.click(screen.getByRole("button", { name: "Download template" }));
  await waitFor(() => expect(fetchWeightImportTemplate).toHaveBeenCalledTimes(1));
});

it("tags an archived animal Archived once", async () => {
  getTestSystem.mockResolvedValue({
    id: "a1",
    name: "F2393",
    is_active: false,
    is_available: false,
    unavailable_reason: "Archived",
    species: { id: "s1", name: "Rat" },
    status: null,
    location: null,
    sex: "female",
    date_of_birth: null,
    date_of_death: null,
    chip_id: null,
    born_in_house: null,
    maternal_chip_id: null,
    paternal_chip_id: null,
    times_dosed: 0,
    times_bled: 0,
    additional_notes: null,
    temperament: null,
    weight_unit: "kilograms",
    current_weight_grams: null,
    age_years: null,
    age_months: null,
    highest_pain_category: null,
    last_physical_on: null,
    physical_due_on: null,
  });
  render(<TestSystemDetailContent id="a1" />);
  await screen.findByRole("heading", { name: "F2393" });
  expect(screen.getAllByText("Archived")).toHaveLength(1);
});
