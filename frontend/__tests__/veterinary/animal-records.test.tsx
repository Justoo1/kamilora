import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AnimalRecords, recordPathForCareType } from "@/app/(dashboard)/veterinary/components/AnimalRecords";
import { VeterinaryCareTab } from "@/app/(dashboard)/tests/components/VeterinaryCareTab";

/**
 * An animal's health records, entered from Veterinary Care (user feedback,
 * 2026-11-18). The forms are Test System Management's; here they read and
 * write through Veterinary Care's routes and are gated by its rights:
 * - a technician (`record`) adds and corrects, and deletes nothing;
 * - a record added from a case is sent with that case;
 * - a care type opens the case on the record it usually ends in.
 */

const list = jest.fn();
const create = jest.fn();
const remove = jest.fn();
const vetRecordApi = jest.fn();
const recordTypes = jest.fn();
jest.mock("@/lib/veterinary", () => ({
  ...jest.requireActual("@/lib/veterinary"),
  fetchAnimalRecordTypes: () => recordTypes(),
  vetRecordApi: (path: string, caseId?: string) => vetRecordApi(path, caseId),
  fetchAnimalSummary: async () => ({
    id: "a1",
    name: "D-001",
    date_of_birth: "2024-03-06",
    location: "Cage 12",
  }),
}));
const tmsVaccinationsList = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  vaccinations: {
    list: (...a: unknown[]) => tmsVaccinationsList(...a),
    create: jest.fn(),
    update: jest.fn(),
    remove: jest.fn(),
  },
  getRecordTypes: () => recordTypes(),
  getVaccines: async () => [{ id: "vx1", name: "Rabies", sequence: 10, is_active: true }],
  getLocations: async () => [],
  getProcedureTypes: async () => [],
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: async () => [{ id: "u1", email: "me@lab.test", full_name: "Me", active: true }],
}));
jest.mock("next/navigation", () => ({ useRouter: () => ({ push: jest.fn() }) }));

let permissions: string[] = [];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        // No Test System Management right that could write.
        groups: [
          { app_name: "veterinary", permissions },
          { app_name: "test_management", permissions: ["read"] },
        ],
      },
      accessToken: "t",
    },
  }),
}));

const ROW = {
  id: "v1",
  test_system_id: "a1",
  vaccine: { id: "vx1", name: "Rabies" },
  vaccine_type: "rabies",
  given_on: "2026-03-01",
  next_due_on: "2027-03-01",
  administered_by: { id: "u1", name: "Me" },
  comment: null,
  case: null,
};

beforeEach(() => {
  jest.clearAllMocks();
  permissions = ["read", "create", "update", "record"];
  // Every type, as a deployment with no switch set offers.
  recordTypes.mockResolvedValue(undefined);
  list.mockResolvedValue([ROW]);
  create.mockResolvedValue({ ...ROW, id: "v2" });
  vetRecordApi.mockReturnValue({ list, create, update: jest.fn(), remove, review: jest.fn() });
});

it("reads the animal's records through Veterinary Care, not Test System Management", async () => {
  render(<AnimalRecords animalId="a1" initialPath="vaccinations" />);

  expect(await screen.findByText("Rabies")).toBeVisible();
  expect(vetRecordApi).toHaveBeenCalledWith("vaccinations", undefined);
  expect(list).toHaveBeenCalledWith("a1");
  expect(tmsVaccinationsList).not.toHaveBeenCalled();
});

it("offers every record type and switches between them", async () => {
  render(<AnimalRecords animalId="a1" />);
  const types = within(screen.getByRole("tablist", { name: "Record types" }));
  expect(types.getAllByRole("tab").map((t) => t.textContent)).toEqual([
    "Body Temperature",
    "Blood Collection",
    "Worming",
    "Vaccinations",
    "TB Testing",
    "Fecal",
    "Procedures",
    "Supplementation",
    "Veterinary Treatment",
    "Notable Events",
    "Birth Records",
    "Cage Movements",
    "Physical",
    "Dental",
  ]);

  fireEvent.click(types.getByRole("tab", { name: "Dental" }));
  await waitFor(() => expect(vetRecordApi).toHaveBeenCalledWith("dental-records", undefined));
  fireEvent.click(types.getByRole("tab", { name: "Physical" }));
  await waitFor(() => expect(vetRecordApi).toHaveBeenCalledWith("physical-exams", undefined));
});

it("lets a technician add and edit, and not delete", async () => {
  render(<AnimalRecords animalId="a1" initialPath="vaccinations" />);
  await screen.findByText("Rabies");

  expect(screen.getByRole("button", { name: /Add New Line/ })).toBeVisible();
  expect(screen.getByRole("button", { name: "Edit vaccination" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Delete vaccination" })).not.toBeInTheDocument();
});

it("shows a manager the delete button", async () => {
  permissions = ["read", "create", "update", "record", "delete"];
  render(<AnimalRecords animalId="a1" initialPath="vaccinations" />);
  await screen.findByText("Rabies");
  expect(screen.getByRole("button", { name: "Delete vaccination" })).toBeVisible();
});

it("shows somebody who only reads no buttons at all", async () => {
  permissions = ["read"];
  render(<AnimalRecords animalId="a1" initialPath="vaccinations" />);
  await screen.findByText("Rabies");
  expect(screen.queryByRole("button", { name: /Add New Line/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit vaccination" })).not.toBeInTheDocument();
});

it("sends a record added from a case with that case", async () => {
  render(<AnimalRecords animalId="a1" caseId="c1" initialPath="vaccinations" />);
  await screen.findByText("Rabies");
  expect(vetRecordApi).toHaveBeenCalledWith("vaccinations", "c1");

  fireEvent.click(screen.getByRole("button", { name: /Add New Line/ }));
  const dialog = within(await screen.findByRole("dialog"));
  await dialog.findByRole("option", { name: "Rabies" });
  fireEvent.change(dialog.getByLabelText("Vaccine *"), { target: { value: "vx1" } });
  fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));

  await waitFor(() => expect(create).toHaveBeenCalled());
  expect(create.mock.calls[0][0]).toBe("a1");
  expect(create.mock.calls[0][1]).toMatchObject({ vaccine_id: "vx1" });
});

it("limits dates to the animal's date of birth, as its own page does", async () => {
  render(<AnimalRecords animalId="a1" initialPath="vaccinations" />);
  await screen.findByText("Rabies");
  fireEvent.click(screen.getByRole("button", { name: /Add New Line/ }));
  const dialog = within(await screen.findByRole("dialog"));
  await waitFor(() => expect(dialog.getByLabelText("Date *")).toHaveAttribute("min", "2024-03-06"));
});

it("opens a case on the record its care type usually ends in", () => {
  expect(recordPathForCareType("vaccination")).toBe("vaccinations");
  expect(recordPathForCareType("checkup")).toBe("physical-exams");
  expect(recordPathForCareType("dental")).toBe("dental-records");
  // Grooming, emergency, a facility's own care type: the first tab.
  expect(recordPathForCareType("grooming")).toBeUndefined();
  expect(recordPathForCareType(undefined)).toBeUndefined();
});

/* A region that keeps no TB tests or wormings sets FEATURE_TB_TEST_TAB=false
   and FEATURE_WORMING_TAB=false (user feedback, 2026-11-19). */
describe("record types switched off for the deployment", () => {
  const OFFERED = ["temperatures", "vaccinations", "physical-exams"];

  it("are not offered in Veterinary Care", async () => {
    recordTypes.mockResolvedValue(OFFERED);
    render(<AnimalRecords animalId="a1" />);
    await waitFor(() =>
      expect(screen.queryByRole("tab", { name: "TB Testing" })).not.toBeInTheDocument(),
    );
    expect(screen.queryByRole("tab", { name: "Worming" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Vaccinations" })).toBeVisible();
  });

  it("are not offered on the animal's Veterinary Care tab", async () => {
    recordTypes.mockResolvedValue(OFFERED);
    render(<VeterinaryCareTab testSystemId="a1" />);
    await waitFor(() =>
      expect(screen.queryByRole("tab", { name: "TB Testing" })).not.toBeInTheDocument(),
    );
    expect(screen.getAllByRole("tab")).toHaveLength(3);
  });
});
