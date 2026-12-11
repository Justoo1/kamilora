/** Settings → Technical → Session Management: the three session limits, each
 *  following the environment until changed, saved only when something
 *  changed, checked before sending, and confirmed with a count when the save
 *  would end signed-in sessions. */

import { render, screen, fireEvent, waitFor, act } from "@/test-utils";
import SessionManagementPage from "@/app/(dashboard)/settings/technical/session-management/page";
import type { SessionSettings } from "@/lib/session-settings";
import { ApiError } from "@/lib/api-client";
import { PRODUCT_NAME } from "@/lib/product";

const mockReplace = jest.fn();
jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/technical/session-management"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: mockReplace })),
}));

const mockGet = jest.fn();
const mockUpdate = jest.fn();
const mockPreview = jest.fn();
jest.mock("@/lib/session-settings", () => ({
  getSessionSettings: () => mockGet(),
  updateSessionSettings: (p: unknown) => mockUpdate(p),
  previewSessionSettings: (p: unknown) => mockPreview(p),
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

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDateTime: (iso: string) => `at ${iso}` }),
}));

// The tooltip measures its trigger; jsdom has no ResizeObserver.
beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const DEFAULTS = { idle_timeout_minutes: 30, idle_warning_seconds: 60, max_session_hours: 24 };

function settings(over: Partial<SessionSettings> = {}): SessionSettings {
  return {
    ...DEFAULTS,
    defaults: DEFAULTS,
    customized: [],
    updated_by_name: null,
    updated_at: null,
    ...over,
  };
}

async function renderPage(data: SessionSettings = settings()) {
  mockGet.mockResolvedValue(data);
  await act(async () => {
    render(<SessionManagementPage />);
  });
  await screen.findByRole("region", { name: "Session limits" });
}

const box = (name: RegExp) => screen.getByRole("spinbutton", { name });
const save = () => screen.getByRole("button", { name: /save changes/i });

beforeEach(() => {
  jest.clearAllMocks();
  mockIsAdmin = true;
  mockPreview.mockResolvedValue({ sessions_ending: 0, includes_you: false, ends_within_minutes: 15 });
  mockUpdate.mockImplementation(async (p) => settings({ ...p, customized: Object.keys(p) as never }));
});

describe("SessionManagementPage", () => {
  it("shows the limits in force, with Save disabled until something changes", async () => {
    await renderPage();
    expect(box(/idle timeout/i)).toHaveValue(30);
    expect(box(/idle warning/i)).toHaveValue(60);
    expect(box(/maximum session/i)).toHaveValue(24);
    expect(save()).toBeDisabled();
  });

  it("puts what each setting does behind an info button named for it", async () => {
    await renderPage(settings({ defaults: { ...DEFAULTS, idle_timeout_minutes: 45 } }));
    const about = screen.getByRole("button", { name: "About Idle timeout" });
    await act(async () => {
      about.focus();
    });
    const tips = await screen.findAllByText(
      new RegExp(`no keyboard, mouse or touch in any ${PRODUCT_NAME} tab\\. Default: 45 minutes\\.`),
    );
    expect(tips.length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "About Idle warning" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "About Maximum session" })).toBeInTheDocument();
  });

  it("hides the idle warning while the idle timeout is off", async () => {
    await renderPage();
    fireEvent.click(screen.getByRole("switch", { name: "Idle timeout on" }));
    expect(screen.queryByRole("spinbutton", { name: /idle warning/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("spinbutton", { name: /idle timeout/i })).not.toBeInTheDocument();
    expect(save()).toBeEnabled();
  });

  it("sends only the changed field, and a value back at the default as null", async () => {
    await renderPage(settings({ idle_timeout_minutes: 20, customized: ["idle_timeout_minutes"] }));
    fireEvent.change(box(/maximum session/i), { target: { value: "8" } });
    fireEvent.change(box(/idle timeout/i), { target: { value: "30" } });
    await act(async () => {
      fireEvent.click(save());
    });
    await waitFor(() => expect(mockUpdate).toHaveBeenCalled());
    expect(mockUpdate).toHaveBeenCalledWith({ idle_timeout_minutes: null, max_session_hours: 8 });
    expect(mockToast).toHaveBeenCalledWith("Saved");
    expect(mockRefreshUser).toHaveBeenCalled();
  });

  it("lists every out-of-range field at once and sends nothing", async () => {
    await renderPage();
    fireEvent.change(box(/idle timeout/i), { target: { value: "4" } });
    fireEvent.change(box(/maximum session/i), { target: { value: "721" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(screen.getByText("Idle timeout must be between 5 and 1,440 minutes.")).toBeVisible();
    expect(screen.getByText("Maximum session must be between 1 and 720 hours.")).toBeVisible();
    expect(mockPreview).not.toHaveBeenCalled();
    expect(mockUpdate).not.toHaveBeenCalled();
  });

  it("refuses a warning as long as the timeout", async () => {
    await renderPage();
    fireEvent.change(box(/idle timeout/i), { target: { value: "5" } });
    fireEvent.change(box(/idle warning/i), { target: { value: "300" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(screen.getByText("Idle warning must be shorter than the idle timeout.")).toBeVisible();
    expect(mockUpdate).not.toHaveBeenCalled();
  });

  it("asks first, with the count, when the save would end sessions", async () => {
    mockPreview.mockResolvedValue({ sessions_ending: 12, includes_you: true, ends_within_minutes: 15 });
    await renderPage();
    fireEvent.change(box(/maximum session/i), { target: { value: "2" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(await screen.findByText("End 12 sessions?")).toBeVisible();
    expect(
      screen.getByText("12 signed-in sessions are past the new limits, including yours. They end within 15 minutes."),
    ).toBeVisible();
    expect(mockUpdate).not.toHaveBeenCalled();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save and end 12 sessions" }));
    });
    expect(mockUpdate).toHaveBeenCalledWith({ max_session_hours: 2 });
  });

  it("puts a changed field back to the default with its reset button", async () => {
    await renderPage();
    expect(screen.queryByRole("button", { name: /reset idle timeout/i })).not.toBeInTheDocument();
    fireEvent.change(box(/idle timeout/i), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "Reset Idle timeout to the default (30 minutes)" }));
    expect(box(/idle timeout/i)).toHaveValue(30);
    expect(save()).toBeDisabled();
  });

  it("shows a server's field message under its field", async () => {
    const msg = "Idle warning must be shorter than the idle timeout.";
    const err = new ApiError(msg, 422, null, { fields: { idle_warning_seconds: msg } });
    mockPreview.mockRejectedValue(err);
    await renderPage();
    fireEvent.change(box(/idle warning/i), { target: { value: "90" } });
    await act(async () => {
      fireEvent.click(save());
    });
    expect(await screen.findByText("Idle warning must be shorter than the idle timeout.")).toBeVisible();
  });

  it("says who changed it last", async () => {
    await renderPage(settings({ updated_by_name: "Nii Nartey", updated_at: "2026-11-04T14:02:00Z" }));
    expect(screen.getByText("Last changed by Nii Nartey, at 2026-11-04T14:02:00Z")).toBeInTheDocument();
  });

  it("sends a non-administrator away", async () => {
    mockIsAdmin = false;
    mockGet.mockResolvedValue(settings());
    await act(async () => {
      render(<SessionManagementPage />);
    });
    expect(mockReplace).toHaveBeenCalledWith("/apps");
    expect(mockGet).not.toHaveBeenCalled();
  });
});
