import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";

/**
 * Fixing a row that was typed wrong, which the users asked for (the users' update list,
 * 2026-09-14): edit on every tab for anyone with `update`, delete for Admin,
 * and Save & New so a rack of weighings is one popup, not twelve.
 */

const list = jest.fn();
const create = jest.fn();
const update = jest.fn();
const remove = jest.fn();

jest.mock("@/lib/test-management", () => {
  const actual = jest.requireActual("@/lib/test-management");
  return {
    ...actual,
    weights: {
      list: () => list(),
      create: (id: string, body: unknown) => create(id, body),
      update: (id: string, rowId: string, body: unknown) => update(id, rowId, body),
      remove: (id: string, rowId: string) => remove(id, rowId),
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
    user: { id: "u1", is_admin: false, groups: [{ app_name: "test_management", permissions }] },
    accessToken: "t",
  },
});

const ROW = {
  id: "w1",
  test_system_id: "a1",
  grams: "469.3",
  value_entered: "469.3",
  unit_entered: "grams",
  weighed_on: "2026-08-20",
  recorded_by: { id: "u1", name: "Tabitha" },
  scale_reference: "SC-014",
  comment: "BCS3.5",
};

beforeEach(() => {
  jest.clearAllMocks();
  list.mockResolvedValue([ROW]);
  create.mockResolvedValue({ ...ROW, id: "w2" });
  update.mockResolvedValue({ ...ROW, value_entered: "458.3" });
  remove.mockResolvedValue(undefined);
  mockUseAuth.mockReturnValue(withPermissions(["read", "create", "update"]));
});

const renderTab = () => render(<RecordsTab testSystemId="a1" kind="weights" />);

describe("editing a row", () => {
  it("opens the popup with the row's own values, not the defaults", async () => {
    renderTab();
    fireEvent.click(await screen.findByRole("button", { name: "Edit weight" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Edit Weight" })).toBeVisible();
    // The weight as it was typed, in the unit it was typed in — the response
    // stores grams and names these differently from the form.
    expect(within(dialog).getByLabelText(/^Weight/)).toHaveValue(469.3);
    expect(within(dialog).getByLabelText("In grams")).toBeChecked();
    expect(within(dialog).getByLabelText(/^Date/)).toHaveValue("2026-08-20");
    expect(within(dialog).getByLabelText(/Comment/)).toHaveValue("BCS3.5");
  });

  it("saves through update, against that row", async () => {
    renderTab();
    fireEvent.click(await screen.findByRole("button", { name: "Edit weight" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^Weight/), { target: { value: "458.3" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(update).toHaveBeenCalled());
    const [animalId, rowId, body] = update.mock.calls[0];
    expect(animalId).toBe("a1");
    expect(rowId).toBe("w1");
    expect((body as Record<string, unknown>).value).toBe(458.3);
    expect(create).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("offers no Save & New while editing: an edit is one row", async () => {
    renderTab();
    fireEvent.click(await screen.findByRole("button", { name: "Edit weight" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByRole("button", { name: /Save & New/ })).not.toBeInTheDocument();
  });
});

describe("deleting a row", () => {
  it("is hidden from somebody without delete", async () => {
    renderTab();
    await screen.findByRole("button", { name: "Edit weight" });
    expect(screen.queryByRole("button", { name: "Delete weight" })).not.toBeInTheDocument();
  });

  it("asks first, then removes that row", async () => {
    mockUseAuth.mockReturnValue(withPermissions(["read", "create", "update", "delete"]));
    renderTab();
    fireEvent.click(await screen.findByRole("button", { name: "Delete weight" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(/Delete this weight\?/);
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: /^Delete$/ }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith("a1", "w1"));
  });
});

describe("Save & New", () => {
  it("saves and keeps the popup open with a fresh form", async () => {
    renderTab();
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^Weight/), { target: { value: "0.47" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /Save & New/ }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    // Still open, and the weight cleared for the next animal.
    expect(screen.getByRole("dialog")).toBeVisible();
    await waitFor(() => expect(within(dialog).getByLabelText(/^Weight/)).toHaveValue(null));
  });

  it("plain Save still closes", async () => {
    renderTab();
    fireEvent.click(await screen.findByRole("button", { name: /Add New Line/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/^Weight/), { target: { value: "0.47" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});
