/**
 * The signing order (2026-11-11): the submitter submits, the document's
 * owner signs as author, an approver approves.
 *  - A version waiting for its owner ("awaiting_owner") offers "Sign as
 *    document owner" to the document's owner and to nobody else.
 *  - Approve and Reject need the approve right: owning the document is not
 *    enough.
 *  - A submitter who does not own the document confirms with the PIN alone;
 *    the owner submitting their own version signs.
 */

import { render, screen, fireEvent, within } from "@/test-utils";

import { TooltipProvider } from "@/components/ui/tooltip";
import SopDocumentDetailPage from "@/app/(dashboard)/sop-tracker/documents/[id]/page";

const ME = "user-me";
const SOMEONE = "user-else";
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
jest.mock("@/components/hr/SignaturePad", () => ({
  SignaturePad: () => <div data-testid="signature-pad" />,
}));

function doc(ownerId: string) {
  return {
    id: DOC_ID,
    name: "Vermin Control",
    code: "SOP-001",
    owner_id: ownerId,
    active: true,
    can_modify: false,
    pending_unarchive: false,
    external_users: [],
    type: { id: "t1", name: "SOP", code_prefix: "SOP", is_internal: false },
    sequence: 0,
  };
}

function version(overrides: Record<string, unknown> = {}) {
  return {
    id: "v-1",
    document_id: DOC_ID,
    state: "draft",
    owner_id: ME,
    document_owner_id: ME,
    approver_id: null,
    revision_count: 0,
    rev_number: 0,
    datetime_approved: null,
    date_effective: null,
    is_effective: false,
    duration: "new",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    reason_for_change: "First issue",
    reason_for_reject: null,
    is_rejected: false,
    is_master_reject: false,
    can_edit: false,
    locked: false,
    content: "<p>Purpose</p>",
    definitions: null,
    safety: null,
    equipment_and_materials: null,
    references: null,
    attachments_appendices: null,
    code: "SOP-001:001:00",
    ...overrides,
  };
}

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
    updateVersionOwner: jest.fn(),
  };
});

import {
  getDocument,
  getDocumentVersions,
  getUser,
  getVersion,
  updateVersionOwner,
} from "@/lib/sop-tracker";

function signedInWith(permissions: string[]) {
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: {
        id: ME,
        is_admin: false,
        groups: [{ app_name: "sop_tracker", permissions }],
      },
      accessToken: "t",
    },
    login: jest.fn(),
    logout: jest.fn(),
  });
}

const USER = ["read", "create", "update", "submit"];

async function open(docOwner: string, v: ReturnType<typeof version>) {
  (getDocument as jest.Mock).mockResolvedValue(doc(docOwner));
  (getDocumentVersions as jest.Mock).mockResolvedValue({ items: [v], total: 1 });
  (getVersion as jest.Mock).mockResolvedValue(v);
  render(
    <TooltipProvider>
      <SopDocumentDetailPage />
    </TooltipProvider>,
  );
  await screen.findAllByText("Vermin Control");
}

beforeEach(() => {
  mockUseAuth.mockReset();
  signedInWith(USER);
});

describe("SOP document owner signature step", () => {
  it("offers the document owner the signature on a version awaiting it", async () => {
    await open(ME, version({ state: "awaiting_owner", owner_id: SOMEONE }));
    expect(
      await screen.findByRole("button", { name: "Sign as document owner" }),
    ).toBeVisible();
    // The owner may send it back instead.
    expect(screen.getByRole("button", { name: "Reject" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("follows the version's document owner, not the document's", async () => {
    // Update Document Owner named me for this version; the document itself
    // belongs to someone else.
    await open(SOMEONE, version({ state: "awaiting_owner", owner_id: SOMEONE, document_owner_id: ME }));
    expect(
      await screen.findByRole("button", { name: "Sign as document owner" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: "Reject" })).toBeVisible();
  });

  it("does not offer it to the submitter", async () => {
    await open(SOMEONE, version({ state: "awaiting_owner", owner_id: ME, document_owner_id: SOMEONE }));
    await screen.findAllByText("Awaiting Owner Signature");
    expect(
      screen.queryByRole("button", { name: "Sign as document owner" }),
    ).not.toBeInTheDocument();
  });

  it("keeps Approve and Reject for the approve right, even from the document's owner", async () => {
    // Validation TS2-5: the author who owns the document saw Reject on their
    // own submission. Deciding a version, either way, is the approver's.
    await open(ME, version({ state: "inqueue" }));
    await screen.findAllByText("In Queue");
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
  });

  it("lets a document owner who holds the approve right approve or reject", async () => {
    signedInWith([...USER, "approve"]);
    await open(ME, version({ state: "inqueue" }));
    expect(await screen.findByRole("button", { name: "Approve" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Reject" })).toBeVisible();
  });

  it("asks a submitter who does not own the document for the PIN only", async () => {
    await open(SOMEONE, version({ document_owner_id: SOMEONE }));
    fireEvent.click(await screen.findByRole("button", { name: "Submit for approval" }));
    expect(await screen.findByRole("button", { name: "Submit" })).toBeVisible();
    expect(screen.queryByTestId("signature-pad")).not.toBeInTheDocument();
  });

  it("asks the document owner to sign when they submit their own version", async () => {
    await open(ME, version());
    fireEvent.click(await screen.findByRole("button", { name: "Submit for approval" }));
    expect(await screen.findByRole("button", { name: "Sign & submit" })).toBeVisible();
    expect(screen.getByTestId("signature-pad")).toBeInTheDocument();
  });

  it("offers both hand-over buttons on the version details, each changing its own person", async () => {
    (updateVersionOwner as jest.Mock).mockResolvedValue(version({ owner_id: SOMEONE }));
    await open(ME, version());
    fireEvent.click(await screen.findByRole("button", { name: /^History/ }));
    fireEvent.click(await screen.findByText("Rev"));
    const row = (await screen.findAllByText("Draft"))[0];
    fireEvent.click(row);
    fireEvent.click(await screen.findByRole("button", { name: /full details/i }));

    expect(await screen.findByRole("button", { name: "Update Document Owner" })).toBeEnabled();
    const submitterButton = screen.getByRole("button", { name: "Update Submitter" });
    expect(submitterButton).toBeEnabled();
    fireEvent.click(submitterButton);
    expect(await screen.findByText("New submitter")).toBeVisible();
  });

  it("names the document owner of each revision in the History table, not its submitter", async () => {
    (getUser as jest.Mock).mockImplementation(async (id: string) => ({
      id,
      email: `${id}@test.com`,
      full_name: id === ME ? "Mia Submitter" : "Dora Owner",
    }));
    await open(SOMEONE, version({ owner_id: ME, document_owner_id: SOMEONE }));
    fireEvent.click(await screen.findByRole("button", { name: /^History/ }));

    expect(await screen.findByRole("columnheader", { name: "Document Owner" })).toBeVisible();
    expect(screen.queryByRole("columnheader", { name: "Submitter" })).not.toBeInTheDocument();
    const row = (await screen.findByRole("columnheader", { name: "Document Owner" }))
      .closest("table")!
      .querySelector("tbody tr") as HTMLElement;
    expect(await within(row).findByText("Dora Owner")).toBeVisible();
    expect(within(row).queryByText("Mia Submitter")).not.toBeInTheDocument();
  });
});
