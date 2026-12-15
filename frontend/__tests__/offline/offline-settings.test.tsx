/** Settings → Technical → Offline use: the switch and the day limit, saved
 *  only when changed, checked before sending with the backend's own words,
 *  confirmed before turning off, and for administrators only. */

import { act, fireEvent, render, screen, waitFor, within } from "@/test-utils";
import OfflineSettingsPage from "@/app/(dashboard)/settings/technical/offline/page";
import { ApiError } from "@/lib/api-client";
import { SETTINGS_NAV } from "@/lib/nav-configs";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/technical/offline"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
}));

const mockGet = jest.fn();
const mockSet = jest.fn();
jest.mock("@/lib/offline/sync", () => ({
  getOfflineSettings: () => mockGet(),
  setOfflineSettings: (body: unknown) => mockSet(body),
}));

const mockToast = jest.fn();
jest.mock("@/lib/toast", () => ({ toast: (...a: unknown[]) => mockToast(...a) }));

let mockIsAdmin = true;
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", email: "admin@test.com", is_admin: mockIsAdmin, groups: [] },
      accessToken: "t",
    },
  }),
}));

// The tooltip measures its trigger; jsdom has no ResizeObserver.
beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

async function renderPage(data = { offline_allowed: true, offline_max_days: 14 }) {
  mockGet.mockResolvedValue(data);
  await act(async () => {
    render(<OfflineSettingsPage />);
  });
  await screen.findByRole("region", { name: "Offline use" });
}

const days = () => screen.getByRole("spinbutton", { name: /days a device may go without syncing/i });
const toggle = () => screen.getByRole("switch", { name: "Allow working offline" });
const save = () => screen.getByRole("button", { name: /save changes/i });

beforeEach(() => {
  jest.clearAllMocks();
  mockIsAdmin = true;
  mockSet.mockImplementation(async (body) => body);
});

describe("Offline use settings", () => {
  it("is listed under Settings → Technical", () => {
    const technical = SETTINGS_NAV.nav.find((e) => e.label === "Technical");
    const hrefs = technical && "children" in technical ? technical.children.map((c) => ("href" in c ? c.href : "")) : [];
    expect(hrefs).toContain("/settings/technical/offline");
  });

  it("shows what is stored, with Save disabled until something changes", async () => {
    await renderPage();
    expect(toggle()).toHaveAttribute("aria-checked", "true");
    expect(days()).toHaveValue(14);
    expect(days()).toHaveAttribute("min", "1");
    expect(days()).toHaveAttribute("max", "90");
    expect(days()).toHaveAttribute("maxLength", "2");
    expect(save()).toBeDisabled();
    expect(screen.getByText(/deletes the downloaded data on each device the next time it connects/)).toBeInTheDocument();
    expect(screen.getByText(/Changes already waiting on a device are still sent/)).toBeInTheDocument();
  });

  it("saves a changed day limit and says Saved", async () => {
    await renderPage();
    fireEvent.change(days(), { target: { value: "30" } });
    expect(save()).toBeEnabled();
    await act(async () => {
      fireEvent.click(save());
    });
    expect(mockSet).toHaveBeenCalledWith({ offline_allowed: true, offline_max_days: 30 });
    expect(mockToast).toHaveBeenCalledWith("Saved");
    await waitFor(() => expect(save()).toBeDisabled());
  });

  it("refuses an out-of-range or empty day limit with the backend's words, and sends nothing", async () => {
    await renderPage();
    fireEvent.change(days(), { target: { value: "91" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(screen.getByText("Days a device may go without syncing must be 90 or less.")).toBeInTheDocument();

    fireEvent.change(days(), { target: { value: "0" } });
    expect(screen.queryByText("Days a device may go without syncing must be 90 or less.")).not.toBeInTheDocument();
    await act(async () => {
      fireEvent.click(save());
    });
    expect(screen.getByText("Days a device may go without syncing must be 1 or more.")).toBeInTheDocument();

    fireEvent.change(days(), { target: { value: "2.5" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(screen.getByText("Days a device may go without syncing must be a whole number.")).toBeInTheDocument();

    fireEvent.change(days(), { target: { value: "" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(screen.getByText("Days a device may go without syncing is required.")).toBeInTheDocument();
    expect(mockSet).not.toHaveBeenCalled();
  });

  it("shows the server's field message under the field", async () => {
    const msg = "Days a device may go without syncing must be 90 or less.";
    mockSet.mockRejectedValue(new ApiError(msg, 422, null, { fields: { offline_max_days: msg } }));
    await renderPage();
    fireEvent.change(days(), { target: { value: "20" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(await screen.findByText(msg)).toBeInTheDocument();
    expect(mockToast).not.toHaveBeenCalled();
  });

  it("shows an error no field owns in the header", async () => {
    mockSet.mockRejectedValue(new ApiError("Only an administrator can change this.", 403));
    await renderPage();
    fireEvent.change(days(), { target: { value: "20" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(await screen.findByText("Only an administrator can change this.")).toBeInTheDocument();
  });

  it("asks before turning working offline off", async () => {
    await renderPage();
    fireEvent.click(toggle());
    expect(toggle()).toHaveAttribute("aria-checked", "false");
    await act(async () => {
      fireEvent.click(save());
    });
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/deletes what it downloaded the next time it connects/)).toBeInTheDocument();
    expect(mockSet).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Turn off" }));
    });
    expect(mockSet).toHaveBeenCalledWith({ offline_allowed: false, offline_max_days: 14 });
    expect(mockToast).toHaveBeenCalledWith("Saved");
  });

  it("turns it back on without asking", async () => {
    await renderPage({ offline_allowed: false, offline_max_days: 7 });
    fireEvent.click(toggle());
    await act(async () => {
      fireEvent.click(save());
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(mockSet).toHaveBeenCalledWith({ offline_allowed: true, offline_max_days: 7 });
  });

  it("sends a non-administrator away without loading anything", async () => {
    mockIsAdmin = false;
    mockGet.mockResolvedValue({ offline_allowed: true, offline_max_days: 14 });
    await act(async () => {
      render(<OfflineSettingsPage />);
    });
    expect(mockReplace).toHaveBeenCalledWith("/apps");
    expect(mockGet).not.toHaveBeenCalled();
    expect(screen.queryByRole("region", { name: "Offline use" })).not.toBeInTheDocument();
  });
});
