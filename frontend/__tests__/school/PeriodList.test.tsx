/**
 * Periods config list, against a mocked data layer: the server's overlap
 * message lands under Start time (the field it names), a used period can't
 * be deleted and says why, and a reader sees no edit controls.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { PeriodList } from "@/components/school/PeriodList";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/school";
import type { Period } from "@/lib/school";

const PERMS = new Set<string>(["read", "configure"]);

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchPeriods: jest.fn(),
  createPeriod: jest.fn(),
  updatePeriod: jest.fn(),
  deletePeriod: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/config/periods",
  useSearchParams: () => new URLSearchParams(),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: true,
    canCreate: false,
    canUpdate: false,
    canDelete: false,
    canSeePersonalData: false,
    has: (action: string) => PERMS.has(action),
  }),
}));

const fetchPeriods = api.fetchPeriods as jest.Mock;
const createPeriod = api.createPeriod as jest.Mock;

function period(overrides: Partial<Period>): Period {
  return {
    id: "p1",
    name: "Period 1",
    sequence: 1,
    start_time: "08:00:00",
    end_time: "08:40:00",
    is_break: false,
    is_active: true,
    lesson_count: 0,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  PERMS.clear();
  PERMS.add("read");
  PERMS.add("configure");
  fetchPeriods.mockResolvedValue([
    period({}),
    period({ id: "p2", name: "Period 2", sequence: 2, start_time: "08:40:00", end_time: "09:20:00", lesson_count: 3 }),
  ]);
});

it("shows the overlap the server reports under Start time", async () => {
  createPeriod.mockRejectedValue(
    new ApiError("These times overlap Period 2 (08:40–09:20).", 409, "conflict", {
      fields: { start_time: "These times overlap Period 2 (08:40–09:20)." },
    }),
  );
  render(<PeriodList />);
  await screen.findByText("Period 2");

  fireEvent.click(screen.getByRole("button", { name: "New Period" }));
  // A new period follows the last: number 3, starting when Period 2 ends.
  expect(screen.getByLabelText("Number")).toHaveValue(3);
  expect(screen.getByLabelText("Start time")).toHaveValue("09:20");

  fireEvent.change(screen.getByLabelText("Period name"), { target: { value: "Period 3" } });
  fireEvent.change(screen.getByLabelText("Start time"), { target: { value: "09:00" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() =>
    expect(createPeriod).toHaveBeenCalledWith({
      name: "Period 3",
      sequence: 3,
      start_time: "09:00",
      end_time: "10:00",
      is_break: false,
      is_active: true,
    }),
  );
  const message = await screen.findByText("These times overlap Period 2 (08:40–09:20).");
  // In the Start time cell, the one whose input holds the start time.
  expect(screen.getByLabelText("Start time").closest("td")).toContainElement(message);
  expect(screen.getByLabelText("End time").closest("td")).not.toContainElement(message);

  // Editing the start time clears it.
  fireEvent.change(screen.getByLabelText("Start time"), { target: { value: "09:20" } });
  expect(screen.queryByText("These times overlap Period 2 (08:40–09:20).")).toBeNull();
});

it("checks the times before sending", async () => {
  render(<PeriodList />);
  await screen.findByText("Period 2");
  fireEvent.click(screen.getByRole("button", { name: "New Period" }));
  fireEvent.change(screen.getByLabelText("Period name"), { target: { value: "Period 3" } });
  fireEvent.change(screen.getByLabelText("End time"), { target: { value: "09:00" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("End time must be after Start time.")).toBeInTheDocument();
  expect(createPeriod).not.toHaveBeenCalled();
});

it("won't delete a period with lessons, and says why", async () => {
  render(<PeriodList />);
  const del = await screen.findByRole("button", { name: "Delete Period 2" });
  expect(del).toBeDisabled();
  expect(del).toHaveAttribute("title", expect.stringContaining("Used by 3 lessons"));
  expect(screen.getByRole("button", { name: "Delete Period 1" })).toBeEnabled();
});

it("is read-only without configure", async () => {
  PERMS.delete("configure");
  render(<PeriodList />);
  await screen.findByText("Period 2");
  expect(screen.queryByRole("button", { name: "New Period" })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Edit / })).toBeNull();
});
