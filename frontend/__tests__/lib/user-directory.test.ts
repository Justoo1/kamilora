/**
 * The shared user directory, and the two pickers migrated onto it (NAP-202).
 *
 * `/users/all` is gated on read on the `users` app, which is its own RBAC app —
 * no module role grants it. So every picker built on that endpoint came back
 * empty for the roles that actually need it: a Contact Admin linking a user, an
 * SOP owner-setter, a calendar organiser picking attendees.
 *
 * Two properties are worth pinning here. First, that each picker asks for the
 * filter its own job needs — accountability pickers must not offer accounts that
 * cannot act. Second, that the two no longer collide in the query cache: both
 * keyed on `users.all()` while requesting different filters, so whichever
 * mounted first decided what the other one saw.
 */

jest.mock("@/lib/api-client", () => ({
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
  },
}));

import { apiClient } from "@/lib/api-client";
import { listUserDirectory } from "@/lib/user-directory";
import { listCompanyUsers } from "@/lib/calendar";
import { listAllUsers, userListErrorMessage } from "@/lib/sop-tracker";
import { queryKeys } from "@/lib/query-keys";

const mockApi = apiClient as jest.Mocked<typeof apiClient>;

const DIRECTORY = [
  { id: "u1", email: "live@example.com", full_name: "Live One", active: true },
  { id: "u2", email: "gone@example.com", full_name: null, active: false },
];

beforeEach(() => {
  jest.clearAllMocks();
  mockApi.get.mockResolvedValue(DIRECTORY);
});

describe("listUserDirectory", () => {
  it("reads /users/directory with no filter by default", async () => {
    await listUserDirectory();
    expect(mockApi.get).toHaveBeenCalledWith("/users/directory");
  });

  it("asks for active accounts only when told to", async () => {
    await listUserDirectory({ activeOnly: true });
    expect(mockApi.get).toHaveBeenCalledWith("/users/directory?active_only=true");
  });

  it("returns a plain array, not a page", async () => {
    // The shape change that every call site had to follow: /users/all was
    // paginated, so callers unwrapped `.items`.
    const result = await listUserDirectory();
    expect(Array.isArray(result)).toBe(true);
    expect(result).toHaveLength(2);
  });
});

describe("migrated pickers", () => {
  it("the calendar attendee picker reads the directory unfiltered", async () => {
    // Unfiltered on purpose — a deactivated colleague already on an event has to
    // keep resolving to a name.
    const users = await listCompanyUsers();
    expect(mockApi.get).toHaveBeenCalledWith("/users/directory");
    expect(users.map((u) => u.id)).toEqual(["u1", "u2"]);
  });

  it("the SOP owner picker asks for active accounts only", async () => {
    // An owner is accountable and appears in reports; an account that cannot log
    // in must not be selectable.
    await listAllUsers();
    expect(mockApi.get).toHaveBeenCalledWith("/users/directory?active_only=true");
  });

  it("neither picker touches /users/all any more", async () => {
    await listCompanyUsers();
    await listAllUsers();
    const paths = mockApi.get.mock.calls.map((c) => c[0] as string);
    expect(paths.every((p) => p.startsWith("/users/directory"))).toBe(true);
  });
});

describe("query keys", () => {
  it("separates the filtered and unfiltered directory", () => {
    // The collision: calendar wanted everyone, SOP wanted active only, and both
    // wrote to ["users","all"].
    expect(queryKeys.users.directory(true)).not.toEqual(
      queryKeys.users.directory(false),
    );
  });

  it("keeps the directory clear of the administrative user list", () => {
    expect(queryKeys.users.directory()).not.toEqual(queryKeys.users.all());
  });

  it("defaults to the unfiltered key", () => {
    expect(queryKeys.users.directory()).toEqual(queryKeys.users.directory(false));
  });
});

describe("userListErrorMessage", () => {
  it("no longer blames the Users app permission on a 403", async () => {
    // The directory does not ask for one, so naming it sent people to an admin
    // to be granted something that would not have helped.
    const { ApiError } = jest.requireMock("@/lib/api-client");
    const message = userListErrorMessage(new ApiError(403, "Forbidden"));
    expect(message).not.toMatch(/Users app/i);
    expect(message).toMatch(/company/i);
  });

  it("passes other failures through", () => {
    expect(userListErrorMessage(new Error("network down"))).toBe("network down");
  });

  it("returns null when nothing failed", () => {
    expect(userListErrorMessage(null)).toBeNull();
  });
});
