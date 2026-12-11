import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";

/**
 * Four tabs reshaped to the users' list (the users' update list, 2026-09-14) and the
 * live Odoo form: TB readings as lines per hour with lot, expiry and dose
 * under the medication; procedure types from a catalogue that can be added
 * to in place; Veterinary Treatment as Prescribed · Frequency · Reason ·
 * Comment; Dental as Date · Reason · Comments with earlier reasons offered.
 */

const api = () => ({ list: jest.fn(), create: jest.fn(), update: jest.fn(), remove: jest.fn() });
const tb = api();
const vet = api();
const dental = api();
const procedures = api();
const createProcedureType = jest.fn();
const getProcedureTypes = jest.fn();

jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  tbTests: {
    list: () => tb.list(),
    create: (id: string, body: unknown) => tb.create(id, body),
    update: (id: string, rowId: string, body: unknown) => tb.update(id, rowId, body),
    remove: jest.fn(),
  },
  veterinaryTreatments: { list: () => vet.list(), create: jest.fn(), update: jest.fn(), remove: jest.fn() },
  dentalRecords: { list: () => dental.list(), create: jest.fn(), update: jest.fn(), remove: jest.fn() },
  procedures: {
    list: () => procedures.list(),
    create: (id: string, body: unknown) => procedures.create(id, body),
    update: jest.fn(),
    remove: jest.fn(),
  },
  getProcedureTypes: () => getProcedureTypes(),
  createProcedureType: (body: unknown) => createProcedureType(body),
  getLocations: async () => [],
  getSpeciesPolicies: async () => [],
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: async () => [{ id: "u1", email: "me@lab.test", full_name: "Me", active: true }],
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions: ["read", "create", "update"] }] },
      accessToken: "t",
    },
  }),
}));

beforeEach(() => {
  jest.clearAllMocks();
  tb.list.mockResolvedValue([
    {
      id: "t1",
      test_system_id: "a1",
      tested_on: "2026-04-02",
      medication: "Tuberculin PPD",
      lot_number: "L-77",
      expiration_date: "2027-01-31",
      dose: "0.1 ml",
      location: "Left eyelid",
      comment: null,
      performed_by: null,
      readings: [
        { id: "r1", hours: 24, observation: "No reaction", grading: "0" },
        { id: "r2", hours: 24, observation: "Slight redness", grading: "1" },
        { id: "r3", hours: 72, observation: "No reaction", grading: null },
      ],
    },
  ]);
  tb.create.mockResolvedValue({ id: "t2" });
  vet.list.mockResolvedValue([
    { id: "v1", test_system_id: "a1", treated_on: "2026-06-10", prescribed: "Meloxicam 0.1 mg/kg", frequency: "Once daily, 3 days", reason: "Lameness, right hind", comment: "Resolved", treated_by: null },
  ]);
  dental.list.mockResolvedValue([
    { id: "d1", test_system_id: "a1", recorded_on: "2026-05-04", reason: "Tartar removal", comment: null },
    { id: "d2", test_system_id: "a1", recorded_on: "2025-05-04", reason: "Routine check", comment: null },
  ]);
  procedures.list.mockResolvedValue([]);
  procedures.create.mockResolvedValue({ id: "p1" });
  getProcedureTypes.mockResolvedValue([{ id: "pt1", name: "Microchip check", sequence: 0, is_active: true }]);
  createProcedureType.mockResolvedValue({ id: "pt2", name: "Nail trim", sequence: 0, is_active: true });
});

describe("TB testing", () => {
  it("lists lot, expiry and dose under the medication, and the readings per hour", async () => {
    render(<RecordsTab testSystemId="a1" kind="tbTests" />);
    const table = within(await screen.findByRole("table"));
    const headers = table.getAllByRole("columnheader").map((th) => th.textContent).filter(Boolean);
    expect(headers.slice(0, 6)).toEqual(["Date", "TB Medication", "Lot Number", "Expiration Date", "Dose", "Location"]);
    expect(table.getByText("L-77")).toBeVisible();
    expect(table.getByText("0.1 ml")).toBeVisible();
    // Two 24-hour lines, each with its own grading; the 48-hour cell is blank.
    expect(table.getByText("No reaction · 0; Slight redness · 1")).toBeVisible();
    const row = table.getAllByRole("row")[1];
    const cells = within(row).getAllByRole("cell").map((c) => c.textContent);
    expect(cells[headers.indexOf("48 Hour Results")]).toBe("—");
    expect(cells[headers.indexOf("72 Hour Results")]).toBe("No reaction");
  });

  it("takes several Observation · Grading lines at each hour and sends them as readings", async () => {
    render(<RecordsTab testSystemId="a1" kind="tbTests" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Lot Number")).toBeVisible();
    expect(dialog.getByLabelText("Expiration Date")).toBeVisible();
    expect(dialog.getByLabelText("Dose")).toBeVisible();

    const addLines = dialog.getAllByRole("button", { name: "Add a line" });
    expect(addLines).toHaveLength(3); // 24, 48, 72
    fireEvent.click(addLines[0]);
    fireEvent.click(addLines[0]);
    fireEvent.click(addLines[2]);
    const obs24 = dialog.getAllByLabelText("24 hour observation");
    fireEvent.change(obs24[0], { target: { value: "No reaction" } });
    fireEvent.change(dialog.getAllByLabelText("24 hour grading")[0], { target: { value: "0" } });
    fireEvent.change(obs24[1], { target: { value: "Slight redness" } });
    fireEvent.change(dialog.getByLabelText("72 hour observation"), { target: { value: "Clear" } });
    fireEvent.change(dialog.getByLabelText("TB Medication"), { target: { value: "PPD" } });
    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));

    await waitFor(() => expect(tb.create).toHaveBeenCalled());
    const body = tb.create.mock.calls[0][1] as { readings: unknown[]; medication: string };
    expect(body.medication).toBe("PPD");
    expect(body.readings).toEqual([
      { hours: 24, observation: "No reaction", grading: "0" },
      { hours: 24, observation: "Slight redness", grading: "" },
      { hours: 72, observation: "Clear", grading: "" },
    ]);
  });

  it("edits with the saved readings already in the editor", async () => {
    render(<RecordsTab testSystemId="a1" kind="tbTests" />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit tb testing" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getAllByLabelText("24 hour observation")).toHaveLength(2);
    expect(dialog.getAllByLabelText("24 hour observation")[1]).toHaveValue("Slight redness");
    expect(dialog.getByLabelText("72 hour observation")).toHaveValue("No reaction");
  });
});

describe("Veterinary treatment", () => {
  it("is Prescribed · Frequency · Reason · Comment", async () => {
    render(<RecordsTab testSystemId="a1" kind="vetTreatments" />);
    const table = within(await screen.findByRole("table"));
    const headers = table.getAllByRole("columnheader").map((th) => th.textContent).filter(Boolean);
    expect(headers).toEqual(["Date", "Prescribed", "Frequency", "Reason", "Comment"]);
    expect(table.getByText("Meloxicam 0.1 mg/kg")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: /Add New Line/ }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Prescribed")).toBeVisible();
    expect(dialog.getByLabelText("Frequency")).toBeVisible();
    expect(dialog.getByLabelText("Comment")).toBeVisible();
    expect(dialog.queryByLabelText(/Treatment Medication/)).not.toBeInTheDocument();
  });
});

describe("Dental", () => {
  it("is Date · Reason · Comments, with earlier reasons offered when typing", async () => {
    render(<RecordsTab testSystemId="a1" kind="dental" />);
    const table = within(await screen.findByRole("table"));
    const headers = table.getAllByRole("columnheader").map((th) => th.textContent).filter(Boolean);
    expect(headers).toEqual(["Date", "Reason", "Comments"]);
    expect(table.queryByText(/Next due|Required|Completed/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Add New Line/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const reason = dialog.getByLabelText("Reason") as HTMLInputElement;
    const list = document.getElementById(reason.getAttribute("list")!) as HTMLDataListElement;
    expect(Array.from(list.options).map((o) => o.value).sort()).toEqual(["Routine check", "Tartar removal"]);
  });
});

describe("Procedures", () => {
  it("picks the type from the catalogue, and can add one without leaving the animal", async () => {
    render(<RecordsTab testSystemId="a1" kind="procedures" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = within(await screen.findByRole("dialog"));
    await screen.findByRole("option", { name: "Microchip check" });

    fireEvent.click(dialog.getByRole("button", { name: "New procedure type" }));
    const inner = within((await screen.findAllByRole("dialog"))[1]);
    fireEvent.change(inner.getByLabelText("Name"), { target: { value: "Nail trim" } });
    getProcedureTypes.mockResolvedValue([
      { id: "pt1", name: "Microchip check", sequence: 0, is_active: true },
      { id: "pt2", name: "Nail trim", sequence: 0, is_active: true },
    ]);
    fireEvent.click(inner.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createProcedureType).toHaveBeenCalledWith({ name: "Nail trim" }));
    await waitFor(() => expect(dialog.getByLabelText("Procedure Type")).toHaveValue("pt2"));

    fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(procedures.create).toHaveBeenCalled());
    expect((procedures.create.mock.calls[0][1] as Record<string, unknown>).procedure_type_id).toBe("pt2");
  });
});
