import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { PhysicalExamsTab } from "@/app/(dashboard)/tests/components/PhysicalExamsTab";
import type { PhysicalExam } from "@/lib/test-management";

/**
 * The Physical tab lists Date · Examined and Recorded By · Assisted By, and
 * "Create Physical Exam" asks for the Odoo form's fields in its order (Nii,
 * 2026-10-09). Reviewed By and Reviewed Date are shown, filled only by
 * Countersign; an exam can be fixed until it is countersigned.
 */

const create = jest.fn();
const update = jest.fn();
const list = jest.fn();
const examParts = jest.fn();

jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  physicalExams: {
    list: () => list(),
    create: (id: string, body: unknown) => create(id, body),
    update: (id: string, examId: string, body: unknown) => update(id, examId, body),
    remove: jest.fn(),
  },
  reviewPhysicalExam: jest.fn(),
  getExamParts: () => examParts(),
}));
jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: async () => [
    { id: "u1", email: "me@lab.test", full_name: "Me", active: true },
    { id: "vet", email: "vet@lab.test", full_name: "Dr Vet", active: true },
  ],
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({ useAuth: () => mockUseAuth() }));
const withPermissions = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions }] },
    accessToken: "t",
  },
});

const EXAM: PhysicalExam = {
  id: "e1",
  test_system_id: "a1",
  examined_on: "2026-05-04",
  examiner: { id: "u1", name: "Me" },
  assisted_by: { id: "vet", name: "Dr Vet" },
  reviewed_by: null,
  reviewed_on: null,
  comment: "Routine",
  is_reviewed: false,
  findings: [],
  body_condition: "3",
  mucous_membrane: "pink",
  hydration: "normal",
  heart_rate: "110.00",
  respiratory_rate: "28.00",
  integumentary: "normal",
  face: "normal",
  ears: "normal",
  eyes: "abnormal",
  respiratory_system: "normal",
  cardiovascular_system: "normal",
  lymph_nodes: "normal",
  abdominal_palpation: "normal",
  musculoskeletal: "normal",
  reproductive_system: "normal",
};

beforeEach(() => {
  jest.clearAllMocks();
  list.mockResolvedValue([]);
  // A colony with no exam parts falls back to the newer form's fields.
  examParts.mockResolvedValue([]);
  create.mockResolvedValue(EXAM);
  update.mockResolvedValue(EXAM);
  mockUseAuth.mockReturnValue(withPermissions(["read", "create", "update"]));
});

it("asks for the newer form's fields, in its order, where no exam parts are set up", async () => {
  render(<PhysicalExamsTab testSystemId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("Create Physical Exam")).toBeVisible();

  const labels = Array.from(dialog.querySelectorAll("label > span:first-child")).map(
    (el) => el.textContent,
  );
  expect(labels).toEqual([
    "Date *",
    "Examined and Recorded By",
    "Assisted By",
    "Reviewed By",
    "Reviewed Date",
    "Comment Section",
    "Body Condition",
    "Mucous Membrane",
    "Hydration",
    "Heart Rate",
    "Respiratory Rate",
    "Integumentary",
    "Face",
    "Ears",
    "Eyes",
    "Respiratory System",
    "Cardiovascular System",
    "Lymph Nodes",
    "Abdominal Palpation",
    "Musculoskeletal",
    "Reproductive System",
  ]);
  // Filled by Countersign, never typed.
  expect(within(dialog).getByLabelText("Reviewed By")).toHaveAttribute("readonly");
  expect(within(dialog).getByLabelText("Reviewed Date")).toHaveAttribute("readonly");
});

it("defaults the examiner to me and sends what was picked", async () => {
  render(<PhysicalExamsTab testSystemId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));

  const examiner = (await screen.findByLabelText("Examined and Recorded By")) as HTMLSelectElement;
  await waitFor(() => expect(examiner.options.length).toBe(3));
  expect(examiner).toHaveValue("u1");

  fireEvent.change(examiner, { target: { value: "vet" } });
  fireEvent.change(screen.getByLabelText("Body Condition"), { target: { value: "3.5" } });
  fireEvent.change(screen.getByLabelText("Mucous Membrane"), { target: { value: "pale" } });
  fireEvent.change(screen.getByLabelText("Heart Rate"), { target: { value: "112" } });
  fireEvent.change(screen.getByLabelText("Eyes"), { target: { value: "abnormal" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() => expect(create).toHaveBeenCalled());
  const body = create.mock.calls[0][1] as Record<string, unknown>;
  expect(body.examiner_id).toBe("vet");
  expect(body.body_condition).toBe("3.5");
  expect(body.mucous_membrane).toBe("pale");
  expect(body.heart_rate).toBe(112);
  expect(body.eyes).toBe("abnormal");
  // Not examined is sent as nothing, not as normal.
  expect(body.face).toBeNull();
  expect(body.respiratory_rate).toBeNull();
});

it("lists exams as Date, Examined and Recorded By, Assisted By, Findings", async () => {
  list.mockResolvedValue([EXAM]);
  render(<PhysicalExamsTab testSystemId="a1" />);
  const table = await screen.findByRole("table");
  const headers = within(table)
    .getAllByRole("columnheader")
    .map((h) => h.textContent)
    .filter(Boolean);
  expect(headers).toEqual(["Date", "Examined and Recorded By", "Assisted By", "Findings"]);
  expect(within(table).getByText("Abnormal: Eyes")).toBeVisible();
  expect(within(table).getByText("Dr Vet")).toBeVisible();
});

it("edits an exam that has not been countersigned, starting from its values", async () => {
  list.mockResolvedValue([EXAM]);
  render(<PhysicalExamsTab testSystemId="a1" />);
  fireEvent.click(await screen.findByRole("button", { name: "Edit physical exam" }));

  expect(await screen.findByLabelText("Date *")).toHaveValue("2026-05-04");
  expect(screen.getByLabelText("Comment Section")).toHaveValue("Routine");
  expect(screen.getByLabelText("Eyes")).toHaveValue("abnormal");
  expect(screen.getByLabelText("Heart Rate")).toHaveValue(110);

  fireEvent.change(screen.getByLabelText("Comment Section"), {
    target: { value: "Routine, re-checked" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(update).toHaveBeenCalled());
  const [, examId, body] = update.mock.calls[0];
  expect(examId).toBe("e1");
  expect((body as Record<string, unknown>).comment).toBe("Routine, re-checked");
});

it("offers no edit or delete once an exam is countersigned", async () => {
  list.mockResolvedValue([
    { ...EXAM, reviewed_by: { id: "vet", name: "Dr Vet" }, reviewed_on: "2026-05-05", is_reviewed: true },
  ]);
  mockUseAuth.mockReturnValue(withPermissions(["read", "create", "update", "delete"]));
  render(<PhysicalExamsTab testSystemId="a1" />);
  // Who countersigned and when, on the row: the exam can no longer be
  // opened, so the row is the only place to read them.
  expect(await screen.findByText(/Reviewed by Dr Vet on/)).toBeVisible();
  expect(screen.getByText(/Reviewed by Dr Vet on/)).toHaveTextContent("Reviewed by Dr Vet on 05/05/2026");
  expect(screen.queryByRole("button", { name: "Edit physical exam" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete physical exam" })).not.toBeInTheDocument();
});

it("hides delete from somebody without the delete right", async () => {
  list.mockResolvedValue([EXAM]);
  render(<PhysicalExamsTab testSystemId="a1" />);
  expect(await screen.findByRole("button", { name: "Edit physical exam" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Delete physical exam" })).not.toBeInTheDocument();
});

/* User feedback, 2026-11-19: every imported exam read "select", because its
   answers were recorded against legacy Odoo's body parts and the form showed
   only the newer form's selects. */
describe("with the colony's exam parts", () => {
  const PARTS = [
    { id: "p-ears", name: "Ears", sequence: 30, is_active: true },
    { id: "p-oral", name: "Oral Cavity", sequence: 40, is_active: true },
  ];
  const OLD_EXAM: PhysicalExam = {
    ...EXAM,
    ...Object.fromEntries(
      ["body_condition", "mucous_membrane", "hydration", "heart_rate", "respiratory_rate",
        "integumentary", "face", "ears", "eyes", "respiratory_system", "cardiovascular_system",
        "lymph_nodes", "abdominal_palpation", "musculoskeletal", "reproductive_system",
      ].map((name) => [name, null]),
    ),
    findings: [
      { id: "f1", part_id: "p-ears", part: { id: "p-ears", name: "Ears" }, appearance: "normal", description: null },
      { id: "f2", part_id: "p-oral", part: { id: "p-oral", name: "Oral Cavity" }, appearance: "abnormal", description: "Tartar" },
    ],
  };

  beforeEach(() => examParts.mockResolvedValue(PARTS));

  it("asks a new exam for those parts, and for nothing the colony never recorded", async () => {
    render(<PhysicalExamsTab testSystemId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    fireEvent.change(await screen.findByLabelText("Oral Cavity"), { target: { value: "abnormal" } });
    fireEvent.change(screen.getByLabelText("Oral Cavity note"), { target: { value: " Gingivitis " } });
    expect(screen.queryByLabelText("Body Condition")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Lymph Nodes")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(create).toHaveBeenCalled());
    const body = create.mock.calls[0][1] as Record<string, unknown>;
    // Ears was not examined: nothing is sent for it.
    expect(body.findings).toEqual([
      { part_id: "p-oral", appearance: "abnormal", description: "Gingivitis" },
    ]);
    expect(body).not.toHaveProperty("body_condition");
  });

  it("shows what an imported exam recorded, on the row and when opened", async () => {
    list.mockResolvedValue([OLD_EXAM]);
    render(<PhysicalExamsTab testSystemId="a1" />);
    expect(await screen.findByText("Abnormal: Oral Cavity")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Edit physical exam" }));
    expect(await screen.findByLabelText("Ears")).toHaveValue("normal");
    expect(screen.getByLabelText("Oral Cavity")).toHaveValue("abnormal");
    expect(screen.getByLabelText("Oral Cavity note")).toHaveValue("Tartar");
  });

  it("opens a countersigned exam to be read, not changed", async () => {
    list.mockResolvedValue([
      { ...OLD_EXAM, reviewed_by: { id: "vet", name: "Dr Vet" }, reviewed_on: "2026-05-05", is_reviewed: true },
    ]);
    render(<PhysicalExamsTab testSystemId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "View physical exam" }));
    expect(await screen.findByLabelText("Oral Cavity")).toHaveValue("abnormal");
    expect(screen.getByLabelText("Oral Cavity")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("keeps the newer form's answers on an exam that has them", async () => {
    list.mockResolvedValue([EXAM]);
    render(<PhysicalExamsTab testSystemId="a1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit physical exam" }));
    expect(await screen.findByLabelText("Body Condition")).toHaveValue("3");
  });
});
