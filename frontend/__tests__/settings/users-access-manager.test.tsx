import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import UsersPage from "@/app/(dashboard)/settings/users/page";

// A non-admin holding settings/assign_groups — the delegated "User Access
// Manager". The page must open for them but offer only "Assign Groups", never on
// their own row, and must lock the groups only an admin may change.

const mockReplace = jest.fn();

const mockSearchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/users"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
  useSearchParams: jest.fn(() => mockSearchParams),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    patch: jest.fn(),
    delete: jest.fn(),
  },
}));

const mockAuth = {
  groups: [{ app_name: "settings", permissions: ["read", "assign_groups"] }],
};

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "me", email: "uam@test.com", full_name: "Access Manager", is_admin: false, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: mockAuth.groups },
      accessToken: "mock-token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

jest.mock("@/context/settings-context", () => {
  const formatDate = jest.fn().mockImplementation((iso: string) => iso);
  const settings = { timezone: "UTC", language: "en", dateFormat: "MM/DD/YYYY", numberFormat: "comma-dot" };
  return { useSettings: () => ({ settings, formatDate }) };
});

import { apiClient } from "@/lib/api-client";

const mockApiUsers = {
  items: [
    { id: "me",    email: "uam@test.com",   active: true, is_admin: false, is_locked: true, profile: { full_name: "Access Manager" }, groups: [{ id: "g-uam", name: "User Access Manager", app_name: "settings" }] },
    { id: "other", email: "other@test.com", active: true, is_admin: false, is_locked: true, profile: { full_name: "Other Person" },   groups: [{ id: "g-lab", name: "Lab Technician", app_name: "inventory" }] },
  ],
};

const mockGroups = {
  items: [
    { id: "g-admin", name: "Administrator",       app_name: "users",     permissions: [] },
    { id: "g-uam",   name: "User Access Manager", app_name: "settings",  permissions: [] },
    { id: "g-lab",   name: "Lab Technician",      app_name: "inventory", permissions: [] },
  ],
};

beforeEach(() => {
  mockAuth.groups = [{ app_name: "settings", permissions: ["read", "assign_groups"] }];
  (apiClient.get as jest.Mock).mockImplementation((url: string) => {
    if (url.startsWith("/users/all")) return Promise.resolve(mockApiUsers);
    if (url.startsWith("/security_groups/groups")) return Promise.resolve(mockGroups);
    return Promise.resolve({});
  });
});

afterEach(() => {
  jest.clearAllMocks();
});

function rowFor(name: string): HTMLElement {
  return screen.getByText(name).closest("tr") as HTMLElement;
}

async function openMenuFor(name: string) {
  await waitFor(() => expect(screen.getByText(name)).toBeInTheDocument());
  fireEvent.click(within(rowFor(name)).getByTitle("More actions"));
}

describe("UsersPage — User Access Manager", () => {
  it("renders for the access manager without redirecting", async () => {
    render(<UsersPage />);
    await waitFor(() => expect(screen.getByText("Other Person")).toBeInTheDocument());
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("redirects a non-admin without assign_groups", async () => {
    mockAuth.groups = [];
    render(<UsersPage />);
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/apps"));
  });

  it("hides the Create User button", async () => {
    render(<UsersPage />);
    await waitFor(() => expect(screen.getByText("Other Person")).toBeInTheDocument());
    expect(screen.queryByText("Create User")).not.toBeInTheDocument();
  });

  it("offers only Assign Groups on another user's row", async () => {
    render(<UsersPage />);
    await openMenuFor("Other Person");
    expect(screen.getByText("Assign Groups")).toBeInTheDocument();
    for (const label of ["Edit User", "Reset Password", "Unlock Account", "Delete User", "Forget Trusted Browsers"]) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
  });

  it("does not offer Assign Groups on their own row", async () => {
    render(<UsersPage />);
    await openMenuFor("Access Manager");
    expect(screen.queryByText("Assign Groups")).not.toBeInTheDocument();
  });

  it("locks Administrator and User Access Manager in the assign dialog", async () => {
    render(<UsersPage />);
    await openMenuFor("Other Person");
    fireEvent.click(screen.getByText("Assign Groups"));

    const dialogButton = (name: string) =>
      screen.getAllByText(name).map((el) => el.closest("button")).find(Boolean) as HTMLButtonElement;

    await waitFor(() => expect(dialogButton("Administrator")).toBeInTheDocument());
    expect(dialogButton("Administrator")).toBeDisabled();
    expect(dialogButton("User Access Manager")).toBeDisabled();
    expect(dialogButton("Lab Technician")).not.toBeDisabled();
  });
});
