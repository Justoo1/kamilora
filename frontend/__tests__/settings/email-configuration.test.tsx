/** Settings → Technical → Email Configuration: every notification email kind
 *  grouped by app with its switch, saved only when a switch moved (and only
 *  the ones that moved), "Turn all off" in one click, and sign-in emails shown
 *  as always sent with no switch. */

import { render, screen, fireEvent, waitFor } from "@/test-utils";
import EmailConfigurationPage from "@/app/(dashboard)/settings/technical/email/page";
import type { EmailSettings } from "@/lib/email-settings";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/technical/email"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

const mockGet = jest.fn();
const mockUpdate = jest.fn();
jest.mock("@/lib/email-settings", () => ({
  getEmailSettings: () => mockGet(),
  updateEmailSettings: (p: unknown) => mockUpdate(p),
}));

const mockToast = jest.fn();
jest.mock("@/lib/toast", () => ({ toast: (...a: unknown[]) => mockToast(...a) }));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", email: "admin@test.com", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDateTime: (iso: string) => `at ${iso}` }),
}));

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

function settings(enabled: Record<string, boolean>): EmailSettings {
  const kind = (key: string, area: string, label: string) => ({
    key,
    area,
    label,
    description: `${label} description`,
    enabled: enabled[key],
    customized: false,
  });
  return {
    default_enabled: true,
    kinds: [
      kind("synapse_reminders", "Synapse", "Unread message reminders"),
      kind("calendar_invitations", "Calendar", "Invitations and cancellations"),
      kind("calendar_reminders", "Calendar", "Event reminders"),
    ],
    updated_by_name: null,
    updated_at: null,
  };
}

const ALL_ON = { synapse_reminders: true, calendar_invitations: true, calendar_reminders: true };

beforeEach(() => {
  jest.clearAllMocks();
  mockGet.mockResolvedValue(settings(ALL_ON));
});

it("groups the kinds by app, shows sign-in emails as always sent, and saves nothing untouched", async () => {
  render(<EmailConfigurationPage />);
  expect(await screen.findByRole("region", { name: "Synapse" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Calendar" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Always sent" })).toHaveTextContent(
    /password reset/i,
  );
  expect(screen.getByRole("button", { name: /save changes/i })).toBeDisabled();
});

it("sends only the switch that moved and says Saved", async () => {
  mockUpdate.mockResolvedValue(settings({ ...ALL_ON, synapse_reminders: false }));
  render(<EmailConfigurationPage />);
  fireEvent.click(await screen.findByRole("switch", { name: "Synapse: Unread message reminders" }));
  fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
  await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith({ synapse_reminders: false }));
  expect(mockToast).toHaveBeenCalledWith("Saved");
});

it("turns every kind off in one click", async () => {
  mockUpdate.mockResolvedValue(
    settings({ synapse_reminders: false, calendar_invitations: false, calendar_reminders: false }),
  );
  render(<EmailConfigurationPage />);
  fireEvent.click(await screen.findByRole("button", { name: /turn all off/i }));
  for (const sw of screen.getAllByRole("switch")) expect(sw).toHaveAttribute("aria-checked", "false");
  fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
  await waitFor(() =>
    expect(mockUpdate).toHaveBeenCalledWith({
      synapse_reminders: false,
      calendar_invitations: false,
      calendar_reminders: false,
    }),
  );
});
