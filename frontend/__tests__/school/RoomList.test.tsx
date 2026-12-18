/**
 * The room register, against a mocked data layer: active rooms by default,
 * seats refused (never rounded) unless blank or a whole number in range, a
 * save says "Saved", a room an exam sitting uses can't be deleted, a bulk
 * delete lists the rooms it kept, "Add rooms in use" says what it added, and
 * a reader sees no edit controls.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { RoomList, seatsProblem } from "@/components/school/RoomList";
import * as api from "@/lib/school";
import type { Room } from "@/lib/school";
import { toast } from "@/lib/toast";

const PERMS = new Set<string>(["read", "configure"]);

jest.mock("@/lib/school", () => ({
  ...jest.requireActual("@/lib/school"),
  fetchRooms: jest.fn(),
  createRoom: jest.fn(),
  updateRoom: jest.fn(),
  deleteRoom: jest.fn(),
  bulkDeleteRooms: jest.fn(),
  addRoomsInUse: jest.fn(),
}));
jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  usePathname: () => "/school/config/rooms",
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

const fetchRooms = api.fetchRooms as jest.Mock;
const createRoom = api.createRoom as jest.Mock;
const updateRoom = api.updateRoom as jest.Mock;
const bulkDeleteRooms = api.bulkDeleteRooms as jest.Mock;
const addRoomsInUse = api.addRoomsInUse as jest.Mock;

function room(overrides: Partial<Room>): Room {
  return {
    id: "r1",
    name: "Assembly Hall",
    seats: 120,
    is_active: true,
    notes: null,
    used_by: 0,
    created_at: "2026-12-01T10:00:00Z",
    updated_at: null,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  PERMS.clear();
  PERMS.add("read");
  PERMS.add("configure");
  fetchRooms.mockResolvedValue({
    items: [room({}), room({ id: "r2", name: "Room 6", seats: null, used_by: 3 })],
    total: 2,
    page: 1,
    size: 50,
    pages: 1,
  });
});

it("words the seats as typed, never rounding them", () => {
  expect(seatsProblem("")).toBeNull();
  expect(seatsProblem(" 40 ")).toBeNull();
  expect(seatsProblem("4.5")).toBe("Seats must be a whole number.");
  expect(seatsProblem("abc")).toBe("Seats must be a whole number.");
  expect(seatsProblem("-3")).toBe("Seats must be a whole number.");
  expect(seatsProblem("0")).toBe("Seats must be at least 1.");
  expect(seatsProblem("10001")).toMatch(/^Seats must be 10.000 or fewer\.$/);
});

it("lists active rooms by default, with what the sittings use", async () => {
  render(<RoomList />);
  await screen.findByText("Room 6");
  expect(fetchRooms).toHaveBeenCalledWith(expect.objectContaining({ active: true, page: 1, sort: undefined }));
  expect(screen.getByLabelText("Which rooms")).toHaveValue("active");
  expect(screen.getByText("Not counted")).toBeInTheDocument();
  // A room in use can't be deleted.
  expect(screen.getByRole("button", { name: "Delete Room 6" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Delete Assembly Hall" })).toBeEnabled();
});

it("checks a new room before sending it", async () => {
  createRoom.mockResolvedValue(room({ id: "r3", name: "Science lab", seats: 40 }));
  render(<RoomList />);
  await screen.findByText("Room 6");
  fireEvent.click(screen.getByRole("button", { name: "New Room" }));
  const name = screen.getByLabelText("Room name");
  expect(name).toHaveAttribute("maxLength", "64");

  fireEvent.change(screen.getByLabelText("Seats"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Name is required.")).toBeInTheDocument();
  expect(screen.getByText("Seats must be at least 1.")).toBeInTheDocument();
  expect(createRoom).not.toHaveBeenCalled();

  fireEvent.change(name, { target: { value: "  Science lab " } });
  expect(screen.queryByText("Name is required.")).toBeNull();
  fireEvent.change(screen.getByLabelText("Seats"), { target: { value: "40" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(createRoom).toHaveBeenCalledWith({ name: "Science lab", seats: 40, is_active: true, notes: null }),
  );
  expect(toast).toHaveBeenCalledWith("Saved");
});

it("makes a room inactive and blanks its seats", async () => {
  updateRoom.mockResolvedValue(room({ is_active: false, seats: null }));
  render(<RoomList />);
  await screen.findByText("Room 6");
  fireEvent.click(screen.getByRole("button", { name: "Edit Assembly Hall" }));
  expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Seats"), { target: { value: "" } });
  fireEvent.click(screen.getByLabelText("Active"));
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(updateRoom).toHaveBeenCalledWith("r1", { name: "Assembly Hall", seats: null, is_active: false, notes: null }),
  );
});

it("lists the rooms a bulk delete kept", async () => {
  bulkDeleteRooms.mockResolvedValue({
    deleted: 1,
    failed: [{ id: "r2", reason: "Room 6 is used by 3 exam sittings and can't be deleted. Make it inactive instead." }],
  });
  render(<RoomList />);
  await screen.findByText("Room 6");
  fireEvent.click(screen.getByLabelText("Select every room on this page"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(bulkDeleteRooms).toHaveBeenCalledWith(["r1", "r2"]));
  expect(await screen.findByRole("alert")).toHaveTextContent("Room 6 is used by 3 exam sittings");
  expect(toast).toHaveBeenCalledWith("Deleted 1 room");
});

it("adds the rooms in use and says how many", async () => {
  addRoomsInUse.mockResolvedValue({ added: 2, names: ["Lab", "Room 7"] });
  render(<RoomList />);
  await screen.findByText("Room 6");
  fireEvent.click(screen.getByRole("button", { name: "Add rooms in use" }));
  await waitFor(() => expect(toast).toHaveBeenCalledWith("Added 2 rooms"));
});

it("shows a reader no edit controls", async () => {
  PERMS.delete("configure");
  render(<RoomList />);
  await screen.findByText("Room 6");
  expect(screen.queryByRole("button", { name: "New Room" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Edit Room 6" })).toBeNull();
  expect(screen.queryByLabelText("Select Room 6")).toBeNull();
});
