// settings/page.tsx renders the CompanyPage inline for admins, and sends a
// non-admin (a User Access Manager — the only non-admin who reaches Settings)
// to the user list instead.

const mockReplace = jest.fn();

jest.mock("next/navigation", () => ({
  redirect: jest.fn(),
  usePathname: jest.fn(() => "/settings/company"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
}));

jest.mock("@/context/brand-context", () => ({
  useBrand: jest.fn(() => ({
    colors: null,
    logoUrl: null,
    companyName: "Test Company",
    reload: jest.fn(),
  })),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: jest.fn(() => ({
    state: {
      status: "authenticated",
      user: { id: "mock-user-id", email: "admin@example.org", full_name: "Administrator", is_admin: true, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: [] },
      accessToken: "test-token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  })),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn().mockResolvedValue({ name: "Test Company" }),
    patch: jest.fn().mockResolvedValue({}),
    patchForm: jest.fn().mockResolvedValue({}),
  },
}));

import { render, screen, waitFor } from "@/test-utils";
import { useAuth } from "@/context/auth-context";
import SettingsPage from "@/app/(dashboard)/settings/page";

describe("SettingsPage (root)", () => {
  it("renders company settings content without crashing", async () => {
    render(<SettingsPage />);
    // CompanyPage renders a breadcrumb with "Settings" once data loads
    await waitFor(() =>
      expect(screen.getByText("Settings")).toBeInTheDocument()
    );
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("sends a non-admin to the user list", async () => {
    (useAuth as jest.Mock).mockReturnValueOnce({
      state: {
        status: "authenticated",
        user: { id: "uam", email: "uam@test.com", full_name: "Access Manager", is_admin: false, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: [{ app_name: "settings", permissions: ["read", "assign_groups"] }] },
        accessToken: "test-token",
      },
    });
    render(<SettingsPage />);
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/settings/users"));
  });
});
