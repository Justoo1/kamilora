import { render, screen, fireEvent, waitFor, act } from "@/test-utils";
import GeneralSettingsPage from "@/app/(dashboard)/settings/general/page";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/general"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn().mockResolvedValue({ company_name: "Acme Labs", email: "support@example.org" }),
    patch: jest.fn().mockResolvedValue({}),
    patchForm: jest.fn().mockResolvedValue({}),
  },
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "mock-user-id", email: "admin@test.com", full_name: "Test Admin", is_admin: true, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: [] },
      accessToken: "mock-token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: {
      timezone: "UTC",
      language: "en",
      dateFormat: "MM/DD/YYYY",
      numberFormat: "comma-dot",
    },
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
    formatTime: (d: Date) => d.toTimeString(),
    formatShortDate: (d: Date) => d.toDateString(),
    formatNumber: (n: number) => String(n),
    reloadSettings: jest.fn(),
  }),
}));

afterEach(() => jest.clearAllMocks());

describe("GeneralSettingsPage", () => {
  describe("header", () => {
    it("renders the breadcrumb", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      expect(screen.getByText("Settings")).toBeInTheDocument();
      expect(screen.getByText("General")).toBeInTheDocument();
    });

    it("renders the Save Changes button", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      expect(
        screen.getByRole("button", { name: /save changes/i })
      ).toBeInTheDocument();
    });
  });

  describe("sections", () => {
    it("renders the Platform section", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      expect(screen.getByText("Platform")).toBeInTheDocument();
      expect(
        screen.getByText(/basic platform identity/i)
      ).toBeInTheDocument();
    });

    it("renders the Security section", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      expect(screen.getByText("Security")).toBeInTheDocument();
      expect(
        screen.getByText(/authentication and access control/i)
      ).toBeInTheDocument();
    });

    it("renders the Notifications section", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      expect(screen.getByText("Notifications")).toBeInTheDocument();
    });

    it("renders the Localization section", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      expect(screen.getByText("Localization")).toBeInTheDocument();
    });
  });

  describe("Platform form fields", () => {
    it("pre-populates Platform Name from API response", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      await waitFor(() =>
        expect(screen.getByDisplayValue("Acme Labs")).toBeInTheDocument()
      );
    });

    it("pre-populates Support Email from API response", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      await waitFor(() =>
        expect(screen.getByDisplayValue("support@example.org")).toBeInTheDocument()
      );
    });

    it("allows editing Platform Name", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      const input = await waitFor(() => screen.getByDisplayValue("Acme Labs"));
      fireEvent.change(input, { target: { value: "My Platform" } });
      expect(screen.getByDisplayValue("My Platform")).toBeInTheDocument();
    });
  });

  describe("toggle switches", () => {
    it("has no Session Timeout switch: the real limits are on Technical → Session Management", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      expect(screen.getByRole("switch", { name: /two-factor authentication/i })).toBeInTheDocument();
      expect(screen.queryByRole("switch", { name: /session timeout/i })).not.toBeInTheDocument();
    });

    it("Two-Factor Authentication is off by default", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      const toggle = screen.getByRole("switch", {
        name: /two-factor authentication/i,
      });
      expect(toggle).toHaveAttribute("aria-checked", "false");
    });

    it("clicking Two-Factor Authentication enables it", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      const toggle = screen.getByRole("switch", {
        name: /two-factor authentication/i,
      });
      fireEvent.click(toggle);
      expect(toggle).toHaveAttribute("aria-checked", "true");
    });

    it("clicking a toggle twice returns it to original state", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      const toggle = screen.getByRole("switch", {
        name: /two-factor authentication/i,
      });
      fireEvent.click(toggle);
      fireEvent.click(toggle);
      expect(toggle).toHaveAttribute("aria-checked", "false");
    });

    it("Audit Log toggle is on by default", async () => {
      await act(async () => { render(<GeneralSettingsPage />); });
      const toggle = screen.getByRole("switch", { name: /audit log/i });
      expect(toggle).toHaveAttribute("aria-checked", "true");
    });

  });
});
