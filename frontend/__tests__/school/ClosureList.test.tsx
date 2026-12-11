/**
 * School closures list, against a mocked data layer: the default view asks
 * for upcoming closures, the form checks dates before sending and caps the
 * end date at the start, the server's overlap message lands under Start date
 * and clears on change, a save says "Saved", bulk delete confirms first, and
 * a reader sees no edit controls.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { ClosureList } from "@/components/school/ClosureList";
import { ApiError } from "@/lib/api-client";
import * as api from "@/lib/school";
import type { Closure } from "@/lib/school";
import { toast } from "@/lib/toast";

const PERMS = new Set<string>(["read", "configure"]);

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchClosures: jest.fn(),
  createClosure: jest.fn(),
  updateClosure: jest.fn(),
  deleteClosure: jest.fn(),
  bulkDeleteClosures: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/config/closures",
  useSearchParams: () => new URLSearchParams(),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
  };
});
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

const fetchClosures = api.fetchClosures as jest.Mock;
const createClosure = api.createClosure as jest.Mock;
const updateClosure = api.updateClosure as jest.Mock;
const bulkDeleteClosures = api.bulkDeleteClosures as jest.Mock;

function closure(overrides: Partial<Closure>): Closure {
  return {
    id: "c1",
    name: "Easter break",
    start_date: "2027-04-03",
    end_date: "2027-04-10",
    note: null,
    days: 8,
    state: "upcoming",
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  PERMS.clear();
  PERMS.add("read");
  PERMS.add("configure");
  fetchClosures.mockResolvedValue({
    items: [
      closure({}),
      closure({ id: "c2", name: "Mid-term", start_date: "2027-02-15", end_date: "2027-02-15", days: 1 }),
    ],
    total: 2,
    page: 1,
    size: 50,
    pages: 1,
  });
});

it("lists upcoming closures first, by default", async () => {
  render(<ClosureList />);
  await screen.findByText("Mid-term");
  expect(fetchClosures).toHaveBeenCalledWith(
    expect.objectContaining({ when: "upcoming", page: 1, sort: undefined }),
  );
  expect(screen.getByLabelText("Which closures")).toHaveValue("upcoming");
  expect(screen.getAllByText("Upcoming")).toHaveLength(2);
});

it("checks the form before sending and caps the end date at the start", async () => {
  render(<ClosureList />);
  await screen.findByText("Mid-term");
  fireEvent.click(screen.getByRole("button", { name: "New Closure" }));
  const name = screen.getByLabelText("Closure name");
  expect(name).toHaveAttribute("maxLength", "120");
  expect(screen.getByLabelText("Note")).toHaveAttribute("maxLength", "255");

  fireEvent.change(name, { target: { value: "   " } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  // Every missing field at once.
  expect(await screen.findByText("Name is required.")).toBeInTheDocument();
  expect(screen.getByText("Start date is required.")).toBeInTheDocument();
  expect(screen.getByText("End date is required.")).toBeInTheDocument();

  fireEvent.change(name, { target: { value: "Strike" } });
  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-03-10" } });
  expect(screen.getByLabelText("End date")).toHaveAttribute("min", "2027-03-10");
  fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2027-03-09" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("End date must be on or after Start date.")).toBeInTheDocument();
  expect(screen.queryByText("Name is required.")).toBeNull();
  expect(createClosure).not.toHaveBeenCalled();
});

it("shows the overlap the server reports under Start date, and clears it on change", async () => {
  const message = "These dates overlap Easter break (3 Apr 2027 – 10 Apr 2027).";
  createClosure.mockRejectedValueOnce(
    new ApiError(message, 409, "conflict", { fields: { start_date: message } }),
  );
  render(<ClosureList />);
  await screen.findByText("Mid-term");
  fireEvent.click(screen.getByRole("button", { name: "New Closure" }));
  fireEvent.change(screen.getByLabelText("Closure name"), { target: { value: "  Sports day " } });
  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-04-05" } });
  fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2027-04-05" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() =>
    expect(createClosure).toHaveBeenCalledWith({
      name: "Sports day",
      start_date: "2027-04-05",
      end_date: "2027-04-05",
      note: null,
    }),
  );
  const shown = await screen.findByText(message);
  expect(screen.getByLabelText("Start date").closest("td")).toContainElement(shown);
  expect(screen.getByLabelText("End date").closest("td")).not.toContainElement(shown);

  fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2027-04-12" } });
  expect(screen.queryByText(message)).toBeNull();
});

it("saves an edit with a toast; Save waits for a change", async () => {
  updateClosure.mockResolvedValue(closure({ name: "Easter" }));
  render(<ClosureList />);
  fireEvent.click(await screen.findByRole("button", { name: "Edit Easter break" }));
  const save = screen.getByRole("button", { name: "Save" });
  expect(save).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Closure name"), { target: { value: "Easter" } });
  expect(save).toBeEnabled();
  fireEvent.click(save);
  await waitFor(() =>
    expect(updateClosure).toHaveBeenCalledWith("c1", {
      name: "Easter",
      start_date: "2027-04-03",
      end_date: "2027-04-10",
      note: null,
    }),
  );
  await waitFor(() => expect(toast).toHaveBeenCalledWith("Saved"));
});

it("bulk deletes the checked closures after a confirmation", async () => {
  bulkDeleteClosures.mockResolvedValue({ deleted: 2, failed: [] });
  render(<ClosureList />);
  await screen.findByText("Mid-term");
  fireEvent.click(screen.getByLabelText("Select every closure on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("Delete 2 closures?")).toBeInTheDocument();
  expect(bulkDeleteClosures).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(bulkDeleteClosures).toHaveBeenCalledWith(["c1", "c2"]));
  await waitFor(() => expect(toast).toHaveBeenCalledWith("Deleted 2 closures"));
});

it("is read-only without configure", async () => {
  PERMS.delete("configure");
  render(<ClosureList />);
  await screen.findByText("Mid-term");
  expect(screen.queryByRole("button", { name: "New Closure" })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Edit / })).toBeNull();
  expect(screen.queryByLabelText("Select every closure on this page")).toBeNull();
});
