import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import UsersPage from "@/app/(dashboard)/settings/users/page";

// A non-admin holding settings/reset_passwords + resend_invitations — the
// delegated "User Support" group. The page must open for them but offer only
// "Reset Password" and (for an unanswered invitation) "Resend Invitation".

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
  groups: [{ app_name: "settings", permissions: ["read", "reset_passwords", "resend_invitations"] }],
};

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "me", email: "support@test.com", full_name: "Help Desk", is_admin: false, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: mockAuth.groups },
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
    { id: "me",      email: "support@test.com", active: true,  email_verified: true,  is_admin: false, is_locked: false, profile: { full_name: "Help Desk" },    groups: [{ id: "g-sup", name: "User Support", app_name: "settings" }] },
    { id: "other",   email: "other@test.com",   active: true,  email_verified: true,  is_admin: false, is_locked: true,  profile: { full_name: "Other Person" }, groups: [] },
    { id: "pending", email: "new@test.com",     active: false, email_verified: false, is_admin: false, is_locked: false, profile: { full_name: "New Starter" },  groups: [] },
  ],
};

beforeEach(() => {
  mockAuth.groups = [{ app_name: "settings", permissions: ["read", "reset_passwords", "resend_invitations"] }];
  mockSearchParams.set("status", "all");
  (apiClient.get as jest.Mock).mockImplementation((url: string) => {
    if (url.startsWith("/users/all")) return Promise.resolve(mockApiUsers);
    if (url.startsWith("/security_groups/groups")) return Promise.resolve({ items: [] });
    return Promise.resolve({});
  });
});

afterEach(() => {
  mockSearchParams.delete("status");
  jest.clearAllMocks();
});

function rowFor(name: string): HTMLElement {
  return screen.getByText(name).closest("tr") as HTMLElement;
}

async function openMenuFor(name: string) {
  await waitFor(() => expect(screen.getByText(name)).toBeInTheDocument());
  fireEvent.click(within(rowFor(name)).getByTitle("More actions"));
}

const ADMIN_ONLY = ["Edit User", "Assign Groups", "Unlock Account", "Delete User", "Forget Trusted Browsers"];

describe("UsersPage — User Support", () => {
  it("renders without redirecting", async () => {
    render(<UsersPage />);
    await waitFor(() => expect(screen.getByText("Other Person")).toBeInTheDocument());
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("hides the Create User button", async () => {
    render(<UsersPage />);
    await waitFor(() => expect(screen.getByText("Other Person")).toBeInTheDocument());
    expect(screen.queryByText("Create User")).not.toBeInTheDocument();
  });

  it("offers only Reset Password on an active user's row", async () => {
    render(<UsersPage />);
    await openMenuFor("Other Person");
    expect(screen.getByText("Reset Password")).toBeInTheDocument();
    for (const label of [...ADMIN_ONLY, "Resend Invitation"]) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
  });

  it("offers Resend Invitation on an invited user who never activated", async () => {
    render(<UsersPage />);
    await openMenuFor("New Starter");
    expect(screen.getByText("Resend Invitation")).toBeInTheDocument();
    for (const label of ADMIN_ONLY) {
      expect(screen.queryByText(label)).not.toBeInTheDocument();
    }
  });

  it("resends the invitation through the API", async () => {
    (apiClient.post as jest.Mock).mockResolvedValue({});
    render(<UsersPage />);
    await openMenuFor("New Starter");
    fireEvent.click(screen.getByText("Resend Invitation"));
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/users/resend-activation/pending", {}),
    );
  });
});
