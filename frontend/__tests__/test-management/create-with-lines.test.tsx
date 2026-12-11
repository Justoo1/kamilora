import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TestSystemFormContent } from "@/app/(dashboard)/tests/components/TestSystemFormContent";

/**
 * Everything on the create page is saved together, as Odoo's form did it.
 *
 * A weighing added on the Weight tab before Create is pressed is held on the
 * page and written the moment the animal exists. Nothing is written before
 * then — Odoo creating the animal first is how its intake left blank ID
 * numbers behind.
 */

const push = jest.fn();
jest.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  );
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

const createTestSystem = jest.fn();
const createWeight = jest.fn();
const listWeights = jest.fn();
const postMessage = jest.fn();

jest.mock("@/lib/chatter", () => ({
  postMessage: (...args: unknown[]) => postMessage(...args),
}));
const uploadAttachment = jest.fn();
jest.mock("@/lib/attachments", () => ({
  ...jest.requireActual("@/lib/attachments"),
  uploadAttachment: (...args: unknown[]) => uploadAttachment(...args),
}));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  createTestSystem: (body: unknown) => createTestSystem(body),
  getColonyStatuses: jest.fn(async () => []),
  getLocations: jest.fn(async () => []),
  getSpeciesPolicies: jest.fn(async () => [
    { id: "p1", species_id: "s1", species: { id: "s1", name: "Marmoset" }, display_name: "Marmoset", weight_unit: "grams", rest_days: null, routine_check_rest_days: null, applicable_vaccines: null },
  ]),
  weights: {
    list: () => listWeights(),
    create: (id: string, body: unknown) => createWeight(id, body),
  },
}));

const ANIMAL = { id: "a9", name: "TS00099" };

beforeEach(() => {
  jest.clearAllMocks();
  createTestSystem.mockResolvedValue(ANIMAL);
  createWeight.mockResolvedValue({ id: "w1" });
  postMessage.mockResolvedValue({ id: "m1" });
  uploadAttachment.mockResolvedValue({ id: "f1" });
});

async function addWeight(value: string) {
  fireEvent.click(screen.getByRole("tab", { name: "Weight" }));
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText(/^Weight/), { target: { value } });
  fireEvent.click(within(dialog).getByRole("button", { name: /^Save$/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
}

it("weighs a new marmoset in grams once the species is picked", async () => {
  // "420" typed for a marmoset before this was saved as 420 kilograms: the
  // unit defaulted to kg because the tabs did not yet know the species.
  render(<TestSystemFormContent />);
  await screen.findByRole("option", { name: "Marmoset" });
  fireEvent.change(screen.getByLabelText(/Species/), { target: { value: "s1" } });
  fireEvent.click(screen.getByRole("tab", { name: "Weight" }));
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByLabelText("In grams")).toBeChecked());
  expect(within(dialog).getByLabelText("Weight (grams) *")).toBeVisible();
});

it("holds a weighing on the page without writing anything", async () => {
  render(<TestSystemFormContent />);
  await screen.findByLabelText(/Species/);
  await addWeight("0.47");

  // Listed as a row, like a saved one would be, in grams: 0.47 kg is 470.0 g.
  const table = within(screen.getByRole("table"));
  expect(table.getByText("470.0")).toBeVisible();
  expect(screen.getByText(/1 line below will be saved with the animal/)).toBeVisible();
  // …but nothing has reached the server: no animal, no weight, no list fetch.
  expect(createTestSystem).not.toHaveBeenCalled();
  expect(createWeight).not.toHaveBeenCalled();
  expect(listWeights).not.toHaveBeenCalled();
});

it("writes the animal, then its lines, then opens it", async () => {
  render(<TestSystemFormContent />);
  await screen.findByLabelText(/Species/);
  await addWeight("0.47");

  fireEvent.click(screen.getByRole("tab", { name: "Comments" }));
  fireEvent.change(screen.getByLabelText("Note"), { target: { value: "Twin - Eyes Open" } });
  fireEvent.click(screen.getByRole("button", { name: /Add New Line/ }));
  expect(screen.getByText("Twin - Eyes Open")).toBeVisible();

  fireEvent.change(screen.getByLabelText(/Species/), { target: { value: "s1" } });
  // The button sits in the page header, above both sections and ahead of
  // the tabs: header fields and tab lines are created as one record, and a
  // button between them read as if the tabs were separate.
  const create = screen.getByRole("button", { name: "Create test system" });
  const tabs = screen.getByRole("tablist", { name: "Record tabs" });
  expect(create.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("heading", { name: "New Test System" }).parentElement?.parentElement).toContainElement(create);
  fireEvent.click(create);

  await waitFor(() => expect(createTestSystem).toHaveBeenCalled());
  await waitFor(() => expect(createWeight).toHaveBeenCalledTimes(1));
  // The line goes to the animal that was just created, with what was typed.
  expect(createWeight.mock.calls[0][0]).toBe("a9");
  // Number fields are sent as numbers, as the saved-animal form sends them.
  expect((createWeight.mock.calls[0][1] as Record<string, unknown>).value).toBe(0.47);
  expect(postMessage).toHaveBeenCalledWith("tms.test_system", "a9", { body: "Twin - Eyes Open" });
  await waitFor(() => expect(push).toHaveBeenCalledWith("/tests/test-systems/a9"));
});

it("holds a picked file and uploads it once the animal exists", async () => {
  render(<TestSystemFormContent />);
  await screen.findByRole("option", { name: "Marmoset" });
  fireEvent.click(screen.getByRole("tab", { name: "Attachments" }));
  const file = new File(["pdf"], "Health cert.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("Files to attach"), { target: { files: [file] } });
  expect(screen.getByText("Health cert.pdf")).toBeVisible();
  expect(uploadAttachment).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText(/Species/), { target: { value: "s1" } });
  fireEvent.click(screen.getByRole("button", { name: "Create test system" }));

  await waitFor(() =>
    expect(uploadAttachment).toHaveBeenCalledWith("tms.test_system", "a9", file),
  );
  await waitFor(() => expect(push).toHaveBeenCalledWith("/tests/test-systems/a9"));
});

it("keeps the animal and says which lines failed", async () => {
  // The animal is real once created; a failed line must not be lost quietly
  // or make the page pretend the animal does not exist.
  createWeight.mockRejectedValue(new Error("Weight must be above zero"));
  render(<TestSystemFormContent />);
  await screen.findByLabelText(/Species/);
  // A weight the form accepts; the server refuses it in this test.
  await addWeight("0.5");
  fireEvent.change(screen.getByLabelText(/Species/), { target: { value: "s1" } });
  fireEvent.click(screen.getByRole("button", { name: "Create test system" }));

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(/TS00099 was created, but 1 line was not saved/);
  expect(alert).toHaveTextContent(/Weight: Weight must be above zero/);
  expect(screen.getByRole("link", { name: /Open TS00099/ })).toHaveAttribute(
    "href",
    "/tests/test-systems/a9",
  );
  expect(push).not.toHaveBeenCalled();
  // The held row is still on the tab, so it can be retyped on the animal.
  expect(within(screen.getByRole("table")).getByText("500.0")).toBeVisible();
});

it("lets a held line be corrected or dropped before the animal is created", async () => {
  // QA, 2026-10-12: a line added before Create had no Edit or Delete.
  render(<TestSystemFormContent />);
  await screen.findByLabelText(/Species/);
  await addWeight("0.47");
  fireEvent.click(within(screen.getByRole("table")).getByRole("button", { name: "Edit weight" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByLabelText(/^Weight/)).toHaveValue(0.47);
  fireEvent.change(dialog.getByLabelText(/^Weight/), { target: { value: "0.52" } });
  fireEvent.click(dialog.getByRole("button", { name: /^Save$/ }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(within(screen.getByRole("table")).getByText("520.0")).toBeVisible();

  fireEvent.click(within(screen.getByRole("table")).getByRole("button", { name: "Delete weight" }));
  const confirm = within(await screen.findByRole("dialog"));
  expect(confirm.getByText("It is taken off the lines waiting to be saved with the animal.")).toBeVisible();
  fireEvent.click(confirm.getByRole("button", { name: "Delete" }));
  expect(await screen.findByText("No weighings")).toBeVisible();
});
