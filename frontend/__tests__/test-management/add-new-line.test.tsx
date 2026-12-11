import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";

/**
 * Add New Line → modal → save → row.
 *
 * The spec asks for this workflow on every tab, and the earlier build used an
 * inline form that pushed the table down the page. What matters is the shape:
 * the fields are not on screen until the button is pressed, saving closes the
 * modal, and the saved record appears as a row while the existing rows stay
 * where they were.
 */

const createWorming = jest.fn();
const listWormings = jest.fn();

jest.mock("@/lib/test-management", () => {
  const actual = jest.requireActual("@/lib/test-management");
  return {
    ...actual,
    wormings: {
      list: () => listWormings(),
      create: (id: string, body: unknown) => createWorming(id, body),
      update: jest.fn(),
      remove: jest.fn(),
    },
    getLocations: async () => [],
    getSpeciesPolicies: async () => [],
  };
});

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({ useAuth: () => mockUseAuth() }));

const withPermissions = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "test_management", permissions }],
    },
    accessToken: "t",
  },
});

const EXISTING = {
  id: "w1",
  test_system_id: "a1",
  wormed_on: "2026-01-10",
  duration_count: 3,
  duration_unit: "months",
  medication: "Panacur",
  comment: null,
  performed_by: null,
  next_due_on: "2026-04-10",
};

beforeEach(() => {
  jest.clearAllMocks();
  listWormings.mockResolvedValue([EXISTING]);
  createWorming.mockResolvedValue({ ...EXISTING, id: "w2" });
  mockUseAuth.mockReturnValue(withPermissions(["read", "create", "update"]));
});

const renderTab = () =>
  render(<RecordsTab testSystemId="a1" kind="wormings" />);

it("shows existing rows without opening anything", async () => {
  renderTab();
  expect(await screen.findByText("Panacur")).toBeVisible();
  // The modal's fields are not on the page yet.
  expect(screen.queryByLabelText(/Medication/)).not.toBeInTheDocument();
});

it("opens a modal with the tab's own fields", async () => {
  renderTab();
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));

  const dialog = await screen.findByRole("dialog");
  // The fields of THIS tab, not a generic date-and-comment pair.
  expect(screen.getByLabelText(/Medication/)).toBeVisible();
  expect(screen.getByLabelText(/Duration/)).toBeVisible();
  expect(dialog).toBeVisible();
});

it("keeps the existing rows visible behind the modal", async () => {
  renderTab();
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  expect(screen.getByText("Panacur")).toBeVisible();
});

it("saves what was typed and closes", async () => {
  renderTab();
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));

  fireEvent.change(screen.getByLabelText(/Medication/), {
    target: { value: "Ivermectin" },
  });
  fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));

  await waitFor(() => expect(createWorming).toHaveBeenCalled());
  const [animalId, body] = createWorming.mock.calls[0];
  expect(animalId).toBe("a1");
  expect((body as Record<string, unknown>).medication).toBe("Ivermectin");

  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
});

it("does not send the fields nobody filled in", async () => {
  // An untouched optional field left as "" would write an empty string where
  // the record means "not recorded".
  renderTab();
  fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
  fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));

  await waitFor(() => expect(createWorming).toHaveBeenCalled());
  const body = createWorming.mock.calls[0][1] as Record<string, unknown>;
  expect(body).not.toHaveProperty("medication");
  expect(body).not.toHaveProperty("comment");
  // The date defaults to today and IS sent.
  expect(body).toHaveProperty("wormed_on");
});

it("hides Add New Line from a viewer", async () => {
  // The row that must be ABSENT. A viewer still reads the tab; a button that
  // only 403s on press is worse than no button.
  mockUseAuth.mockReturnValue(withPermissions(["read"]));
  renderTab();

  expect(await screen.findByText("Panacur")).toBeVisible();
  expect(
    screen.queryByRole("button", { name: /Add New Line/ }),
  ).not.toBeInTheDocument();
});
