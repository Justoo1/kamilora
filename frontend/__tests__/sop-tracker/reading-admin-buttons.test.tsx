/**
 * The SOP admin screens must gate their buttons on the verb the BACKEND checks.
 *
 * The bug: every one of these screens read `canCreate` / `canUpdate` /
 * `canDelete`, which map to the document CRUD verbs. But the backend gates
 * reading-group writes on `manage_readings` and configuration writes on
 * `configure`. So a Reading Admin — holding `read` + `manage_readings` and no
 * `create` — passed the page guard, saw the screen, and had no New Group
 * button. The API would have accepted the call; the UI never offered it.
 *
 * It went unnoticed because a Document Admin holds the CRUD verbs AND both duty
 * verbs, so testing as an admin can never surface this class of mismatch. These
 * tests deliberately use the standalone add-on roles.
 */

import { render, screen } from "@/test-utils";

import ReadingGroupsPage from "@/app/(dashboard)/sop-tracker/reading-groups/page";
import DocumentTypesPage from "@/app/(dashboard)/sop-tracker/config/document-types/page";
import WordExceptionsPage from "@/app/(dashboard)/sop-tracker/config/word-exceptions/page";

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => "/sop-tracker/reading-groups",
  useSearchParams: () => new URLSearchParams(),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

// The screens fetch on mount; nothing here is asserting on data, only on which
// affordances the permission set produces.
jest.mock("@/lib/sop-tracker", () => ({
  getReadingGroups: jest.fn().mockResolvedValue({ items: [], total: 0 }),
  createReadingGroup: jest.fn(),
  updateReadingGroup: jest.fn(),
  deleteReadingGroup: jest.fn(),
  getDocumentTypes: jest.fn().mockResolvedValue({ items: [], total: 0 }),
  createDocumentType: jest.fn(),
  updateDocumentType: jest.fn(),
  deleteDocumentType: jest.fn(),
  getWordExceptions: jest.fn().mockResolvedValue([]),
  createWordException: jest.fn(),
  deleteWordException: jest.fn(),
  recomputeCodes: jest.fn(),
}));

/** The seven SOP groups, verbs copied from backend permissions.py. */
const GROUPS = {
  READING_ADMIN: ["read", "manage_readings"],
  CONFIG_ADMIN: ["configure"],
  DOCUMENT_USER: ["read", "create", "update", "submit"],
  DOCUMENT_ADMIN: [
    "read", "create", "update", "delete", "archive", "submit",
    "configure", "manage_readings", "manage_index_snapshots",
  ],
};

function asRole(permissions: string[]) {
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "sop_tracker", permissions }],
      },
      accessToken: "t",
    },
    login: jest.fn(),
    logout: jest.fn(),
  });
}

beforeEach(() => {
  mockUseAuth.mockReset();
});

describe("Reading Groups screen", () => {
  it("offers New Group to a standalone Reading Admin", async () => {
    // The reported failure, verbatim: assign Reading Admin, open the screen,
    // no button.
    asRole(GROUPS.READING_ADMIN);
    render(<ReadingGroupsPage />);
    expect(await screen.findByRole("button", { name: /new group/i })).toBeInTheDocument();
  });

  it("offers New Group to a Document Admin", async () => {
    asRole(GROUPS.DOCUMENT_ADMIN);
    render(<ReadingGroupsPage />);
    expect(await screen.findByRole("button", { name: /new group/i })).toBeInTheDocument();
  });

  it("refuses the screen to a plain Document User", () => {
    // Holds create/update/delete but not manage_readings — the mirror of the
    // bug. CRUD verbs must not buy their way into an administration screen.
    asRole(GROUPS.DOCUMENT_USER);
    render(<ReadingGroupsPage />);
    expect(screen.queryByRole("button", { name: /new group/i })).not.toBeInTheDocument();
  });
});

describe("Configuration screens", () => {
  it("offer their create button to a standalone SOP Configuration Admin", async () => {
    asRole(GROUPS.CONFIG_ADMIN);
    const types = render(<DocumentTypesPage />);
    expect(await screen.findByRole("button", { name: /new type/i })).toBeInTheDocument();
    types.unmount();

    asRole(GROUPS.CONFIG_ADMIN);
    render(<WordExceptionsPage />);
    expect(await screen.findByRole("button", { name: /^add$/i })).toBeInTheDocument();
  });

  it("refuse document types to a plain Document User", () => {
    asRole(GROUPS.DOCUMENT_USER);
    render(<DocumentTypesPage />);
    expect(screen.queryByRole("button", { name: /new type/i })).not.toBeInTheDocument();
  });
});
