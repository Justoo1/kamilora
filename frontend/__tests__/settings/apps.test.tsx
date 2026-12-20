import { render, screen, fireEvent, waitFor } from "@/test-utils";
import AppsSettingsPage from "@/app/(dashboard)/settings/apps/page";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/apps"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
}));

const mockGet = jest.fn();
const mockUpdate = jest.fn();
jest.mock("@/lib/company", () => ({
  getCompanyApps: () => mockGet(),
  updateCompanyApps: (ids: unknown) => mockUpdate(ids),
}));

const mockToast = jest.fn();
jest.mock("@/lib/toast", () => ({ toast: (...a: unknown[]) => mockToast(...a) }));

const mockRefreshUser = jest.fn();
let mockIsAdmin = true;
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", email: "admin@test.com", is_admin: mockIsAdmin, groups: [] },
      accessToken: "t",
    },
    refreshUser: mockRefreshUser,
  }),
}));

const CORE = ["dashboard", "settings"];

beforeEach(() => {
  mockIsAdmin = true;
  mockGet.mockResolvedValue({ installed_apps: null, offered_apps: null, core_apps: CORE });
  mockUpdate.mockImplementation(async (ids: string[]) => ({
    installed_apps: [...new Set([...ids, ...CORE])].sort(),
    offered_apps: null,
    core_apps: CORE,
  }));
});
afterEach(() => jest.clearAllMocks());

const switchFor = (name: string) => screen.getByRole("switch", { name: `${name} installed` });

describe("Settings → Apps", () => {
  it("starts with every offered app installed and core apps locked on", async () => {
    render(<AppsSettingsPage />);
    expect(await screen.findByRole("switch", { name: "Accounting installed" })).toHaveAttribute("aria-checked", "true");
    expect(switchFor("Settings")).toBeDisabled();
    expect(switchFor("Dashboard")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();
  });

  it("shows apps the server does not offer as unavailable", async () => {
    mockGet.mockResolvedValue({ installed_apps: null, offered_apps: ["dashboard", "settings", "hr"], core_apps: CORE });
    render(<AppsSettingsPage />);
    const accounting = await screen.findByRole("switch", { name: "Accounting installed" });
    expect(accounting).toBeDisabled();
    expect(accounting).toHaveAttribute("aria-checked", "false");
    expect(screen.getAllByText("Not offered on this server").length).toBeGreaterThan(0);
  });

  it("names the plan when it is what leaves an app out", async () => {
    mockGet.mockResolvedValue({
      installed_apps: null,
      offered_apps: ["dashboard", "settings", "hr"],
      core_apps: CORE,
      plan_limits_apps: true,
    });
    render(<AppsSettingsPage />);
    expect(await screen.findByRole("switch", { name: "Accounting installed" })).toBeDisabled();
    expect(screen.getAllByText("Not in your plan").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "Settings → Subscription" })).toHaveAttribute(
      "href",
      "/settings/subscription",
    );
  });

  it("saves the chosen apps, says Saved and refreshes the launcher", async () => {
    render(<AppsSettingsPage />);
    fireEvent.click(await screen.findByRole("switch", { name: "Accounting installed" }));
    const save = screen.getByRole("button", { name: /save changes/i });
    expect(save).toBeEnabled();
    fireEvent.click(save);
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledTimes(1));
    const sent = mockUpdate.mock.calls[0][0] as string[];
    expect(sent).not.toContain("accounting");
    expect(sent).toEqual(expect.arrayContaining(["hr", ...CORE]));
    await waitFor(() => expect(mockToast).toHaveBeenCalledWith("Saved"));
    expect(mockRefreshUser).toHaveBeenCalled();
  });

  it("filters the list by search", async () => {
    render(<AppsSettingsPage />);
    await screen.findByRole("switch", { name: "Accounting installed" });
    fireEvent.change(screen.getByRole("searchbox", { name: "Search apps" }), { target: { value: "procedures" } });
    expect(switchFor("Procedures")).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Accounting installed" })).not.toBeInTheDocument();
  });

  it("sends a non-admin back to the launcher", async () => {
    mockIsAdmin = false;
    render(<AppsSettingsPage />);
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/apps"));
    expect(mockGet).not.toHaveBeenCalled();
  });
});
