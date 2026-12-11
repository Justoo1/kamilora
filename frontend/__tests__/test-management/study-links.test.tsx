import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";

/**
 * The Study Records tab collects Routine Health Check, Name of the Study
 * Date, Substance type, Dose route, Client, Date of Initiation, Date of Study
 * Close and Pain Category (Nii, 2026-10-09). Name of the Study Date offers
 * Projects' study numbers as you type; the backend links the record when
 * the name is one of them.
 */

const list = jest.fn();
const create = jest.fn();

jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  studyAssignments: {
    list: () => list(),
    create: (id: string, body: unknown) => create(id, body),
    update: jest.fn(),
    remove: jest.fn(),
  },
  getClientOptions: () => getClientOptions(),
  getStudyOptions: async () => [
    { id: "s1", study_number: "S-2026-002", title: "PK 4", label: "S-2026-002 · PK 4" },
    { id: "s2", study_number: "DEMO-S-001", title: "Tox 12", label: "DEMO-S-001 · Tox 12" },
    { id: "s3", study_number: null, title: "Marmoset PK pilot", label: "Marmoset PK pilot" },
  ],
}));
const getClientOptions = jest.fn();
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
  list.mockResolvedValue([
    {
      id: "r1",
      test_system_id: "a1",
      study_number: "DEMO-S-001",
      study_date: null,
      study_reference_id: "s2",
      study: { id: "s2", name: "DEMO-S-001 · Tox 12" },
      sponsor: { id: "p1", name: "Acme Pharma" },
      dose_route: "IV",
      substance_type: "controlled",
      substance_id: null,
      substance: null,
      substance_name: null,
      initiated_on: "2026-03-01",
      closed_on: null,
      pain_category: "c",
      is_routine_check: false,
    },
    {
      id: "r2",
      test_system_id: "a1",
      study_number: "Routine health check",
      study_date: null,
      study_reference_id: null,
      study: null,
      sponsor: null,
      dose_route: null,
      substance_type: null,
      substance_id: null,
      substance: null,
      substance_name: null,
      initiated_on: "2026-05-04",
      closed_on: "2026-05-04",
      pain_category: "b",
      is_routine_check: true,
    },
  ]);
  create.mockResolvedValue({ id: "r3" });
  getClientOptions.mockResolvedValue([{ id: "p1", name: "Acme Pharma" }]);
});

it("asks the listed fields, in order", async () => {
  render(<RecordsTab testSystemId="a1" kind="studies" />);
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  const dialog = await screen.findByRole("dialog");
  const labels = Array.from(dialog.querySelectorAll("form label")).map(
    (l) => (l.querySelector(":scope > span") ?? l).textContent?.trim(),
  );
  expect(labels).toEqual([
    "Routine Health Check",
    "Name of the Study Date *",
    "Substance type",
    "Dose route",
    "Client",
    "Date of Initiation",
    "Date of Study Close",
    "Pain Category",
  ]);
});

it("lists the study fields as columns", async () => {
  render(<RecordsTab testSystemId="a1" kind="studies" />);
  const table = within(await screen.findByRole("table"));
  const headers = table.getAllByRole("columnheader").map((th) => th.textContent).filter(Boolean);
  expect(headers).toEqual([
    "Name of the Study Date",
    "Routine Health Check",
    "Substance type",
    "Dose route",
    "Client",
    "Date of Initiation",
    "Date of Study Close",
    "Pain Category",
  ]);
  expect(table.getByText("DEMO-S-001")).toBeVisible();
  expect(table.getByText("Acme Pharma")).toBeVisible();
  expect(table.getByText("Yes")).toBeVisible();
});

it("lists clients from this module, not the Contacts app", async () => {
  // The Contacts app's list needs a Contacts role; a technician without one
  // got a 403 and an empty Client picker (how-to dry run, 2026-10-12).
  render(<RecordsTab testSystemId="a1" kind="studies" />);
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  const dialog = within(await screen.findByRole("dialog"));
  await screen.findByRole("option", { name: "Acme Pharma" });
  expect(dialog.getByLabelText("Client")).toBeVisible();
  expect(getClientOptions).toHaveBeenCalled();
});

it("offers Projects' studies while typing the name, by number or title, with no arrow", async () => {
  render(<RecordsTab testSystemId="a1" kind="studies" />);
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  const dialog = within(await screen.findByRole("dialog"));
  const name = dialog.getByLabelText("Name of the Study Date *") as HTMLInputElement;
  expect(name).toBeRequired();
  // A plain box: no datalist, so no dropdown arrow.
  expect(name).not.toHaveAttribute("list");

  // A study not numbered yet is found by its title.
  fireEvent.change(name, { target: { value: "pk" } });
  const list = await screen.findByRole("listbox");
  expect(within(list).getAllByRole("option").map((o) => o.textContent)).toEqual([
    "S-2026-002 · PK 4",
    "Marmoset PK pilot",
  ]);
  fireEvent.mouseDown(within(list).getByText("Marmoset PK pilot"));
  expect(name).toHaveValue("Marmoset PK pilot");

  fireEvent.change(name, { target: { value: "demo" } });
  fireEvent.mouseDown(within(await screen.findByRole("listbox")).getByText("DEMO-S-001 · Tox 12"));
  expect(name).toHaveValue("DEMO-S-001");
  fireEvent.click(dialog.getByLabelText("Routine Health Check"));
  fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));

  await waitFor(() => expect(create).toHaveBeenCalled());
  const body = create.mock.calls[0][1] as Record<string, unknown>;
  expect(body.study_number).toBe("DEMO-S-001");
  expect(body.is_routine_check).toBe(true);
  expect(body).not.toHaveProperty("study_reference_id");
});
