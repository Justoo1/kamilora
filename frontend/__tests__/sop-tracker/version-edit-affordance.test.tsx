/**
 * "Make changes" must be offered on the rule the BACKEND enforces for writing
 * to a revision, not on a CRUD verb.
 *
 * The bug: the versions table offered the edit page when
 * `v.owner_id === me || doc.owner_id === me || perms.has("update")`. Every
 * Document User holds `update`, so the button appeared on every unfinished
 * revision in the tenant. The edit form then rendered fully editable — its
 * `isEditable` keyed off `version.can_edit`, a column on the row that says the
 * revision is unfrozen, not that this caller may write to it — so the author
 * typed out a whole revision and was refused at Save with "Only the version
 * owner or an admin may edit it".
 *
 * The real rule (services/versions.py `_is_admin_in_sop_tracker` ->
 * rights.is_sop_administrator): the version's own owner, or a SOP administrator
 * — the `delete` verb, which only the admin tier holds. Testing as an admin
 * hides this entirely, so these cases use a plain Document User.
 */

import { render, screen, waitFor } from "@/test-utils";

import { TooltipProvider } from "@/components/ui/tooltip";
import SopDocumentDetailPage from "@/app/(dashboard)/sop-tracker/documents/[id]/page";

const ME = "user-me";
const SOMEONE_ELSE = "user-other";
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

// Heavy children the affordance does not depend on.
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
  owner_id: SOMEONE_ELSE,
  active: true,
  can_modify: false,
  pending_unarchive: false,
  external_users: [],
  type: { id: "t1", name: "SOP", code_prefix: "SOP", is_internal: false },
  sequence: 0,
};

function version(overrides: Record<string, unknown> = {}) {
  return {
    id: "v-draft",
    document_id: DOC_ID,
    state: "draft",
    owner_id: SOMEONE_ELSE,
    approver_id: null,
    revision_count: 1,
    rev_number: 1,
    datetime_approved: null,
    date_effective: null,
    is_effective: false,
    duration: "new",
    created_at: "2026-01-02T00:00:00Z",
    updated_at: "2026-01-02T00:00:00Z",
    reason_for_change: "Biennial review",
    reason_for_reject: null,
    is_rejected: false,
    is_master_reject: false,
    can_edit: true,
    locked: false,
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
  };
});

import {
  getDocument,
  getDocumentVersions,
  getVersion,
} from "@/lib/sop-tracker";

function asRole(permissions: string[], isAdmin = false) {
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: {
        id: ME,
        is_admin: isAdmin,
        groups: [{ app_name: "sop_tracker", permissions }],
      },
      accessToken: "t",
    },
    login: jest.fn(),
    logout: jest.fn(),
  });
}

/** Verbs copied from backend permissions.py. */
const DOCUMENT_USER = ["read", "create", "update", "submit"];
const DOCUMENT_ADMIN = [
  "read", "create", "update", "delete", "archive", "submit",
  "configure", "manage_readings", "manage_index_snapshots",
];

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
  (getDocument as jest.Mock).mockResolvedValue(DOC);
  (getDocumentVersions as jest.Mock).mockImplementation(async () => ({
    items: versions,
    total: versions.length,
  }));
  (getVersion as jest.Mock).mockImplementation(async (id: string) =>
    versions.find((v) => v.id === id),
  );
});

describe('"Make changes" on the versions table', () => {
  it("is not offered to a Document User for a draft they do not own", async () => {
    // The reported bug, verbatim: the button appeared, the form let them fill
    // the whole revision in, and Save 403'd.
    versions = [version({ owner_id: SOMEONE_ELSE })];
    asRole(DOCUMENT_USER);
    await openHistoryTab();

    await screen.findByRole("button", { name: /view full details/i });
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: /make changes/i }),
      ).not.toBeInTheDocument(),
    );
  });

  it("is not offered to the DOCUMENT owner for someone else's draft", async () => {
    // Owning the document governs approval, not authorship. The backend refuses
    // this too; handing the work over is what "Update Owner" is for.
    versions = [version({ owner_id: SOMEONE_ELSE })];
    (getDocument as jest.Mock).mockResolvedValue({ ...DOC, owner_id: ME });
    asRole(DOCUMENT_USER);
    await openHistoryTab();

    await screen.findByRole("button", { name: /view full details/i });
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: /make changes/i }),
      ).not.toBeInTheDocument(),
    );
  });

  it("is offered to the author of the draft", async () => {
    versions = [version({ owner_id: ME })];
    asRole(DOCUMENT_USER);
    await openHistoryTab();

    expect(
      await screen.findByRole("button", { name: /make changes/i }),
    ).toBeInTheDocument();
  });

  it("is offered to a SOP administrator for a draft they do not own", async () => {
    // `delete` is the admin-tier verb the backend reads as is_sop_administrator.
    versions = [version({ owner_id: SOMEONE_ELSE })];
    asRole(DOCUMENT_ADMIN);
    await openHistoryTab();

    expect(
      await screen.findByRole("button", { name: /make changes/i }),
    ).toBeInTheDocument();
  });

  it("is not offered on an approved revision, whoever asks", async () => {
    versions = [version({ owner_id: ME, state: "approved", can_edit: false })];
    asRole(DOCUMENT_ADMIN);
    await openHistoryTab();

    await screen.findByRole("button", { name: /view full details/i });
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: /make changes/i }),
      ).not.toBeInTheDocument(),
    );
  });
});

describe("Audit Trail on the Details tab", () => {
  it("has no Attachments panel under it: a revision's files are in the form", async () => {
    // The record-level panel sat under the Audit Trail beside the form's own
    // Attached Files, and staff could not tell which to use (Nii, 2026-11-19).
    versions = [version({ owner_id: ME })];
    asRole(DOCUMENT_USER);
    render(
      <TooltipProvider>
        <SopDocumentDetailPage />
      </TooltipProvider>,
    );

    await screen.findByRole("button", { name: /^History/ });
    expect(screen.queryByRole("button", { name: /^Attachments/ })).not.toBeInTheDocument();
  });
});
