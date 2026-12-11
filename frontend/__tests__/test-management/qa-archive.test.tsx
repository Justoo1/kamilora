import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { TestSystemDetailContent } from "@/app/(dashboard)/tests/components/TestSystemDetailContent";

/**
 * Archive is a button beside Edit at the top of the animal's page, not a field
 * in the Edit form, where it was hard to find (Nii, 2026-10-12).
 * - it shows only for somebody holding archive (and update, as it saves
 *   through the same PATCH);
 * - archiving asks first, then sends is_active false;
 * - an archived animal shows Unarchive, which brings it back in one press.
 */

const getTestSystem = jest.fn();
const updateTestSystem = jest.fn();
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getTestSystem: (id: string) => getTestSystem(id),
  updateTestSystem: (id: string, body: unknown) => updateTestSystem(id, body),
  studyAssignments: { list: async () => [], create: jest.fn(), update: jest.fn(), remove: jest.fn() },
  getStudyOptions: async () => [],
  getClientOptions: async () => [],
}));
jest.mock("@/lib/user-directory", () => ({ listUserDirectory: async () => [] }));
jest.mock("next/navigation", () => ({ useRouter: () => ({ push: jest.fn() }) }));
jest.mock("next/link", () => {
  const Link = ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>;
  Link.displayName = "Link";
  return Link;
});

let mockPermissions: string[] = [];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "test_management", permissions: mockPermissions }],
      },
      accessToken: "t",
    },
  }),
}));

const USER = ["read", "create", "update", "import_weights"];
const ARCHIVIST = [...USER, "archive"];

const animal = (isActive: boolean) => ({
  id: "a1",
  name: "F2393",
  is_active: isActive,
  is_available: isActive,
  unavailable_reason: isActive ? null : "Archived",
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

beforeEach(() => {
  jest.clearAllMocks();
  mockPermissions = ARCHIVIST;
  getTestSystem.mockResolvedValue(animal(true));
  updateTestSystem.mockResolvedValue(animal(false));
});

async function openPage() {
  render(<TestSystemDetailContent id="a1" />);
  await screen.findByRole("heading", { name: "F2393" });
}

it("puts Archive beside Edit for an Archivist", async () => {
  await openPage();
  const edit = screen.getByRole("button", { name: "Edit" });
  const archive = screen.getByRole("button", { name: "Archive" });
  expect(edit.parentElement).toBe(archive.parentElement);
});

it("shows no Archive to a User without archive", async () => {
  mockPermissions = USER;
  await openPage();
  expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
});

it("asks before archiving, then archives", async () => {
  await openPage();
  fireEvent.click(screen.getByRole("button", { name: "Archive" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByText("Archive F2393?")).toBeInTheDocument();
  expect(updateTestSystem).not.toHaveBeenCalled();

  fireEvent.click(dialog.getByRole("button", { name: "Archive" }));
  await waitFor(() => expect(updateTestSystem).toHaveBeenCalledWith("a1", { is_active: false }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("leaves the animal alone when the archive is cancelled", async () => {
  await openPage();
  fireEvent.click(screen.getByRole("button", { name: "Archive" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(updateTestSystem).not.toHaveBeenCalled();
});

it("shows a refusal in the dialog", async () => {
  updateTestSystem.mockRejectedValue(new Error("Archiving or restoring a test system needs the 'archive' right."));
  await openPage();
  fireEvent.click(screen.getByRole("button", { name: "Archive" }));
  const dialog = within(await screen.findByRole("dialog"));
  fireEvent.click(dialog.getByRole("button", { name: "Archive" }));
  expect(await dialog.findByText(/needs the 'archive' right/)).toBeInTheDocument();
});

it("unarchives an archived animal in one press", async () => {
  getTestSystem.mockResolvedValue(animal(false));
  updateTestSystem.mockResolvedValue(animal(true));
  await openPage();
  expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Unarchive" }));
  await waitFor(() => expect(updateTestSystem).toHaveBeenCalledWith("a1", { is_active: true }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("hides Archive while editing: Save changes and Cancel stand there", async () => {
  await openPage();
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  expect(await screen.findByRole("button", { name: "Save changes" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
});
