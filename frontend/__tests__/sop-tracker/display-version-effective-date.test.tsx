/**
 * `pickDisplayVersion` picks what a reader sees — the on-screen content and
 * the "View Document" PDF button both key off it. Approving a revision sets
 * `date_effective` 14 days out (services/versions.py `approve_version`), so
 * the newest approved revision is not necessarily the one that should be
 * shown yet.
 *
 * The bug: the picker chose the highest-`rev_number` version with
 * `state === "approved"`, full stop — ignoring `date_effective` — so the
 * instant a revision was approved, readers immediately saw its content even
 * though it wasn't supposed to go live for two more weeks.
 *
 * The fix: prefer the highest-rev approved version whose `date_effective`
 * has already passed; fall back to the highest-rev approved version only
 * when none has taken effect yet (a brand-new document's first approval —
 * there's nothing earlier to show instead).
 */

import { render, screen, fireEvent, waitFor } from "@/test-utils";

import { TooltipProvider } from "@/components/ui/tooltip";
import SopDocumentDetailPage from "@/app/(dashboard)/sop-tracker/documents/[id]/page";

const ME = "user-me";
const DOC_ID = "doc-1";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  useParams: () => ({ id: "doc-1" }),
  usePathname: () => "/sop-tracker/documents/doc-1",
  useSearchParams: () => new URLSearchParams(),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/context/settings-context", () => {
  const fmt = jest.requireActual("@/lib/format");
  const s = fmt.DEFAULT_SETTINGS;
  return {
    useSettings: () => ({
      settings: s,
      formatDate: (iso: string) => fmt.formatDate(iso, s),
      formatDateTime: (iso: string) => fmt.formatDateTime(iso, s),
    }),
    // Components that fall back to the default settings outside a provider.
    useOptionalSettings: () => null,
  };
});
jest.mock("@/components/shared/Chatter/Chatter", () => ({ Chatter: () => null }));
jest.mock("@/components/sop-tracker/ProcedureManager", () => ({
  ProcedureManager: () => null,
}));
jest.mock("@/components/sop-tracker/SopPrintView", () => ({ SopPrintView: () => null }));

const DOC = {
  id: DOC_ID,
  name: "Vermin Control",
  code: "SOP-001",
  owner_id: ME,
  active: true,
  can_modify: false,
  pending_unarchive: false,
  external_users: [],
  type: { id: "t1", name: "SOP", code_prefix: "SOP", is_internal: false },
  sequence: 0,
};

function version(overrides: Record<string, unknown> = {}) {
  return {
    id: "v-1",
    document_id: DOC_ID,
    state: "approved",
    owner_id: ME,
    approver_id: ME,
    revision_count: 1,
    rev_number: 1,
    datetime_approved: "2026-01-01T00:00:00Z",
    date_effective: "2026-01-01T00:00:00Z",
    is_effective: true,
    duration: "old",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    reason_for_change: "Biennial review",
    reason_for_reject: null,
    is_rejected: false,
    is_master_reject: false,
    can_edit: false,
    locked: true,
    content: "<p>Purpose</p>",
    definitions: null,
    safety: null,
    equipment_and_materials: null,
    references: null,
    attachments_appendices: null,
    code: "SOP-001:001:01",
    ...overrides,
  };
}

let versions: ReturnType<typeof version>[] = [];

jest.mock("@/lib/sop-tracker", () => {
  const actual = jest.requireActual("@/lib/sop-tracker");
  return {
    ...actual,
    getDocument: jest.fn(),
    getDocumentVersions: jest.fn(),
    getVersion: jest.fn(),
    getVersionProcedures: jest.fn().mockResolvedValue([]),
    getDocumentReadStatus: jest.fn().mockResolvedValue({ items: [], total: 0 }),
    getUser: jest.fn().mockResolvedValue({ id: "u", email: "u@test.com", full_name: "U" }),
    listAllUsers: jest.fn().mockResolvedValue({ items: [], total: 0 }),
    markReadingViewed: jest.fn().mockResolvedValue(undefined),
    updateVersionEffectiveDate: jest.fn(),
  };
});

import {
  getDocument,
  getDocumentVersions,
  getVersion,
  updateVersionEffectiveDate,
} from "@/lib/sop-tracker";

function asDocumentUser() {
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: {
        id: ME,
        is_admin: false,
        groups: [{ app_name: "sop_tracker", permissions: ["read", "create", "update", "submit"] }],
      },
      accessToken: "t",
    },
    login: jest.fn(),
    logout: jest.fn(),
  });
}

function asSopAdmin() {
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: {
        id: ME,
        is_admin: false,
        groups: [
          {
            app_name: "sop_tracker",
            permissions: ["read", "create", "update", "delete", "archive", "submit"],
          },
        ],
      },
      accessToken: "t",
    },
    login: jest.fn(),
    logout: jest.fn(),
  });
}

async function openHistoryTab() {
  render(
    <TooltipProvider>
      <SopDocumentDetailPage />
    </TooltipProvider>,
  );
  const tab = await screen.findByRole("button", { name: /^History/ });
  tab.click();
}

beforeEach(() => {
  mockUseAuth.mockReset();
  asDocumentUser();
  (getDocument as jest.Mock).mockResolvedValue(DOC);
  (getDocumentVersions as jest.Mock).mockImplementation(async () => ({
    items: versions,
    total: versions.length,
  }));
  (getVersion as jest.Mock).mockImplementation(async (id: string) =>
    versions.find((v) => v.id === id),
  );
});

describe("pickDisplayVersion effective-date grace period", () => {
  it("shows the previously-effective revision while a newer approval is still pending", async () => {
    const effective = version({ id: "v-1", rev_number: 1, date_effective: "2026-01-01T00:00:00Z", duration: "old" });
    const pending = version({
      id: "v-2",
      rev_number: 2,
      date_effective: "2099-01-01T00:00:00Z", // 14-day grace period, far future
      duration: "new",
      created_at: "2026-08-01T00:00:00Z",
    });
    versions = [effective, pending];
    await openHistoryTab();

    // The effective (older) revision is what's actually displayed/printed.
    expect(await screen.findByText("Current Version")).toBeInTheDocument();
    // The newer, not-yet-effective approval is labeled distinctly, not as
    // "Previous Version" (which would wrongly imply it's superseded).
    expect(await screen.findByText("Pending Effective Date")).toBeInTheDocument();
    expect(screen.queryByText("Previous Version")).not.toBeInTheDocument();

    expect(getVersion).toHaveBeenCalledWith("v-1");
  });

  it("falls back to the only approved version when none has taken effect yet", async () => {
    const onlyPending = version({
      id: "v-1",
      rev_number: 1,
      date_effective: "2099-01-01T00:00:00Z",
      duration: "new",
    });
    versions = [onlyPending];
    await openHistoryTab();

    // Nothing earlier exists to fall back to, so the pending version is
    // surfaced as current.
    expect(await screen.findByText("Current Version")).toBeInTheDocument();
    expect(screen.queryByText("Pending Effective Date")).not.toBeInTheDocument();
    expect(getVersion).toHaveBeenCalledWith("v-1");
  });

  it("switches over once the newer revision's effective date has passed", async () => {
    const superseded = version({ id: "v-1", rev_number: 1, date_effective: "2026-01-01T00:00:00Z", duration: "old" });
    const nowEffective = version({
      id: "v-2",
      rev_number: 2,
      date_effective: "2026-01-15T00:00:00Z", // in the past relative to test run
      duration: "new",
      created_at: "2026-01-15T00:00:00Z",
    });
    versions = [superseded, nowEffective];
    await openHistoryTab();

    expect(await screen.findByText("Current Version")).toBeInTheDocument();
    expect(await screen.findByText("Previous Version")).toBeInTheDocument();
    expect(getVersion).toHaveBeenCalledWith("v-2");
  });
});

describe("Effective Date admin override", () => {
  beforeEach(() => {
    (updateVersionEffectiveDate as jest.Mock).mockReset();
    (updateVersionEffectiveDate as jest.Mock).mockResolvedValue(
      version({ date_effective: "2026-10-01T00:00:00.000Z" }),
    );
  });

  it("is shown, with an override control, to a SOP administrator", async () => {
    asSopAdmin();
    // Midnight on 1 Sep in Chicago (the company zone): the picker shows the
    // company's day, not the UTC one (validation TS3-15).
    versions = [version({ id: "v-1", date_effective: "2026-09-01T05:00:00Z" })];
    await openHistoryTab();

    const openDetails = await screen.findByRole("button", { name: /view full details/i });
    openDetails.click();

    expect(await screen.findByText("Effective Date")).toBeInTheDocument();
    const changeButton = await screen.findByRole("button", { name: /change effective date/i });
    changeButton.click();

    const dateInput = await screen.findByDisplayValue("2026-09-01");
    fireEvent.change(dateInput, { target: { value: "2026-10-01" } });

    const saveButton = await screen.findByRole("button", { name: /^save$/i });
    saveButton.click();

    await waitFor(() =>
      // The plain day; the server makes it midnight in the company's zone.
      expect(updateVersionEffectiveDate).toHaveBeenCalledWith("v-1", "2026-10-01"),
    );
  });

  it("is hidden from a Document User", async () => {
    asDocumentUser();
    versions = [version({ id: "v-1", date_effective: "2026-09-01T00:00:00Z" })];
    await openHistoryTab();

    const openDetails = await screen.findByRole("button", { name: /view full details/i });
    openDetails.click();

    await screen.findByText("History Title");
    expect(screen.queryByText("Effective Date")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /change effective date/i }),
    ).not.toBeInTheDocument();
  });
});
