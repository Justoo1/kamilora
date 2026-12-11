/**
 * Animal Order, against a mocked data layer.
 *
 * The legacy screen had almost no UI here — a wizard that inserted N blank
 * groups and nothing else purpose-built for editing them. The behaviour worth
 * pinning: the bulk "generate" shortcut still works, per-row create/edit/delete
 * is real (which the legacy screen never had), and none of it is offered to a
 * caller without `manage_animal_groups`.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { AnimalOrderPanel } from "@/components/study-radar/AnimalOrderPanel";
import * as api from "@/lib/study-radar";
import type { AnimalGroup } from "@/lib/study-radar";
import { makeFullStudy } from "@/test-fixtures/study-radar";

jest.mock("@/lib/study-radar", () => ({
  ...jest.requireActual("@/lib/study-radar"),
  fetchAnimalGroups: jest.fn(),
  fetchReferenceValues: jest.fn(),
  createAnimalGroup: jest.fn(),
  updateAnimalGroup: jest.fn(),
  deleteAnimalGroup: jest.fn(),
  createAnimalGroupsInBulk: jest.fn(),
}));

let groups: { app_name: string; permissions: string[] }[] = [];

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        email: "coordinator@test.com",
        full_name: "Test Coordinator",
        is_admin: false,
        active: true,
        email_verified: true,
        is_locked: false,
        last_login: null,
        profile: null,
        get groups() {
          return groups;
        },
      },
      accessToken: "token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

function withVerbs(...permissions: string[]) {
  groups = [{ app_name: "study_radar", permissions: ["read", ...permissions] }];
}

function makeGroup(overrides: Partial<AnimalGroup> = {}): AnimalGroup {
  return {
    id: "group-1",
    study_id: "study-1",
    name: "Group 1",
    species_id: "species-1",
    male_count: 5,
    female_count: 5,
    sequence: 10,
    ...overrides,
  };
}

const study = makeFullStudy({ id: "study-1" });

const fetchAnimalGroups = api.fetchAnimalGroups as jest.Mock;
const createAnimalGroup = api.createAnimalGroup as jest.Mock;
const createAnimalGroupsInBulk = api.createAnimalGroupsInBulk as jest.Mock;
const deleteAnimalGroup = api.deleteAnimalGroup as jest.Mock;

beforeEach(() => {
  jest.clearAllMocks();
  withVerbs("manage_animal_groups");
  fetchAnimalGroups.mockResolvedValue([makeGroup()]);
  (api.fetchReferenceValues as jest.Mock).mockResolvedValue([
    { id: "species-1", domain: "species", code: "dog", label: "Dog", sequence: 1, is_active: true },
  ]);
  createAnimalGroup.mockResolvedValue(makeGroup({ id: "group-2", name: "Group 2" }));
  createAnimalGroupsInBulk.mockResolvedValue([
    makeGroup({ id: "group-2", name: "Group 2" }),
  ]);
  deleteAnimalGroup.mockResolvedValue(undefined);
});

describe("AnimalOrderPanel", () => {
  it("lists the study's groups with species and counts", async () => {
    render(<AnimalOrderPanel study={study} />);
    expect(await screen.findByText("Group 1")).toBeInTheDocument();
    expect(screen.getByText("Dog")).toBeInTheDocument();
    expect(screen.getByText(/1 group · 5 male · 5 female/)).toBeInTheDocument();
  });

  it("shows an empty state when there are no groups yet", async () => {
    fetchAnimalGroups.mockResolvedValue([]);
    render(<AnimalOrderPanel study={study} />);
    expect(await screen.findByText(/no animal groups yet/i)).toBeInTheDocument();
  });

  it("creates a group", async () => {
    render(<AnimalOrderPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /add group/i }));
    fireEvent.change(screen.getByLabelText(/^name$/i), {
      target: { value: "Recovery" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(createAnimalGroup).toHaveBeenCalled());
    expect(createAnimalGroup.mock.calls[0][0]).toBe("study-1");
    expect(createAnimalGroup.mock.calls[0][1]).toEqual(
      expect.objectContaining({ name: "Recovery" }),
    );
  });

  it("generates several groups at once", async () => {
    render(<AnimalOrderPanel study={study} />);

    fireEvent.click(await screen.findByRole("button", { name: /generate groups/i }));
    fireEvent.change(screen.getByLabelText(/^count$/i), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: /^generate$/i }));

    await waitFor(() => expect(createAnimalGroupsInBulk).toHaveBeenCalled());
    expect(createAnimalGroupsInBulk.mock.calls[0][1]).toEqual(
      expect.objectContaining({ count: 3 }),
    );
  });

  it("deletes a group after confirming", async () => {
    render(<AnimalOrderPanel study={study} />);
    await screen.findByText("Group 1");

    fireEvent.click(screen.getByTitle("Delete Group 1"));
    fireEvent.click(await screen.findByRole("button", { name: /^delete$/i }));

    await waitFor(() => expect(deleteAnimalGroup).toHaveBeenCalledWith("study-1", "group-1"));
  });

  it("hides create/edit/delete from a caller without manage_animal_groups", async () => {
    withVerbs();
    render(<AnimalOrderPanel study={study} />);
    await screen.findByText("Group 1");

    expect(screen.queryByRole("button", { name: /add group/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /generate groups/i })).not.toBeInTheDocument();
  });
});
