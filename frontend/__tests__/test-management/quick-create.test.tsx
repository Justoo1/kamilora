import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { AnimalHeaderForm } from "@/app/(dashboard)/tests/components/AnimalHeaderForm";

/**
 * Creating a species, status or location from the animal form.
 *
 * Odoo's `can_create` on those pickers: a technician housing a new animal in
 * a new cage adds the cage right there. Without it they went to Configuration
 * → Locations, added it, came back and started the form again.
 *
 * Each button is gated by the right that creating one needs, so it is shown
 * only to somebody who can press it — a button that 403s is worse than none.
 */

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({ useAuth: () => mockUseAuth() }));

const createLocation = jest.fn();
const createSpecies = jest.fn();
const getLocations = jest.fn();

jest.mock("@/lib/hr", () => ({
  getSpeciesList: jest.fn(async () => [{ id: "s1", name: "Marmoset" }]),
  createSpecies: (body: { name: string }) => createSpecies(body),
}));
jest.mock("@/lib/test-management", () => ({
  ...jest.requireActual("@/lib/test-management"),
  getColonyStatuses: jest.fn(async () => []),
  getLocations: () => getLocations(),
  createLocation: (body: { name: string }) => createLocation(body),
  createColonyStatus: jest.fn(),
  createTestSystem: jest.fn(),
}));

const withGroups = (groups: { app_name: string; permissions: string[] }[]) => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: false, groups },
    accessToken: "t",
  },
});

const TECHNICIAN = [{ app_name: "test_management", permissions: ["read", "create", "update"] }];

beforeEach(() => {
  jest.clearAllMocks();
  getLocations.mockResolvedValue([{ id: "l1", name: "143-1", room_id: null, notes: null, is_active: true }]);
  mockUseAuth.mockReturnValue(withGroups(TECHNICIAN));
});

const renderForm = () =>
  render(<AnimalHeaderForm onSaved={jest.fn()} onCancel={jest.fn()} />);

describe("creating a location from the animal form", () => {
  it("adds it and selects it", async () => {
    createLocation.mockResolvedValue({ id: "l2", name: "144-4", room_id: null, notes: null, is_active: true });
    renderForm();
    await screen.findByLabelText(/^Location/);

    fireEvent.click(screen.getByRole("button", { name: "New location" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "144-4" } });
    // After the save the list is refetched with the new cage in it.
    getLocations.mockResolvedValue([
      { id: "l1", name: "143-1", room_id: null, notes: null, is_active: true },
      { id: "l2", name: "144-4", room_id: null, notes: null, is_active: true },
    ]);
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(createLocation).toHaveBeenCalledWith({ name: "144-4" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // Selected, not merely listed: the point is to not have to find it again.
    await waitFor(() => expect(screen.getByLabelText(/^Location/)).toHaveValue("l2"));
  });

  it("does not save a blank name", async () => {
    renderForm();
    await screen.findByLabelText(/^Location/);
    fireEvent.click(screen.getByRole("button", { name: "New location" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("does not submit the animal form when Enter saves the location", async () => {
    // The + button sits inside the animal's form, and React bubbles a
    // portalled form's submit up the component tree. A submit that reached
    // the animal's form would try to create the animal mid-way through.
    const { createTestSystem } = jest.requireMock("@/lib/test-management");
    createLocation.mockResolvedValue({ id: "l2", name: "144-4", room_id: null, notes: null, is_active: true });
    renderForm();
    await screen.findByLabelText(/^Location/);
    fireEvent.click(screen.getByRole("button", { name: "New location" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "144-4" } });
    fireEvent.submit(within(dialog).getByLabelText("Name").closest("form")!);
    await waitFor(() => expect(createLocation).toHaveBeenCalled());
    expect(createTestSystem).not.toHaveBeenCalled();
  });

  it("renders its popup outside the animal form", async () => {
    // A <form> inside a <form> is not HTML: React logs an error for it and it
    // breaks hydration, so the popup is portalled to the body.
    renderForm();
    await screen.findByLabelText(/^Location/);
    fireEvent.click(screen.getByRole("button", { name: "New location" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog.parentElement?.closest("form")).toBeNull();
    expect(within(dialog).getByLabelText("Name").closest("form")).not.toBeNull();
  });
});

describe("who sees which + button", () => {
  it("shows New location to a technician and hides New status and New species", async () => {
    renderForm();
    await screen.findByLabelText(/^Location/);
    expect(screen.getByRole("button", { name: "New location" })).toBeVisible();
    // Statuses are configuration (Manager and up); species are HR's.
    expect(screen.queryByRole("button", { name: "New status" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New species" })).not.toBeInTheDocument();
  });

  it("shows New species to somebody holding HR's training-config create right", async () => {
    mockUseAuth.mockReturnValue(
      withGroups([
        ...TECHNICIAN,
        { app_name: "hr_training_config", permissions: ["read", "create"] },
      ]),
    );
    createSpecies.mockResolvedValue({ id: "s2", name: "Beagle Dog" });
    renderForm();
    await screen.findByLabelText(/^Location/);
    fireEvent.click(screen.getByRole("button", { name: "New species" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Beagle Dog" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(createSpecies).toHaveBeenCalledWith({ name: "Beagle Dog" }));
  });

  it("shows New status to a manager", async () => {
    mockUseAuth.mockReturnValue(
      withGroups([{ app_name: "test_management", permissions: ["read", "create", "update", "configure"] }]),
    );
    renderForm();
    await screen.findByLabelText(/^Location/);
    expect(screen.getByRole("button", { name: "New status" })).toBeVisible();
  });
});
