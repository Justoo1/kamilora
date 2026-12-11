import { render, screen, waitFor } from "@/test-utils";
import PartnerTagsPage from "@/app/(dashboard)/partners/config/tags/page";

/**
 * Row actions on Configuration ▸ Tags, per tier (NAP-195, NAP-196).
 *
 * The tags page had a gate on New Tag only, so Edit and Delete rendered for
 * everyone who could read the list and then 403'd on submit. The tier that
 * matters most here is Manager — create/read/update with no delete. A single
 * combined "can write" gate would pass the read-only case and still hand a
 * Manager a Delete button they cannot use, which is why each action is asserted
 * independently rather than as one group.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/partners/config/tags"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/partners", () => {
  const actual = jest.requireActual("@/lib/partners");
  return {
    ...actual,
    getTags: jest.fn(),
    createTag: jest.fn(),
    updateTag: jest.fn(),
    deleteTag: jest.fn(),
  };
});

import { getTags } from "@/lib/partners";

const TAGS = [
  { id: "t1", name: "Key Account", color: "#22c55e", partner_count: 2 },
  { id: "t2", name: "Prospect", color: null, partner_count: 0 },
];

const withTagPermissions = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "partner_tags", permissions }],
    },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

const TAG_USER = ["read"];
const TAG_MANAGER = ["read", "create", "update"];
const TAG_ADMIN = ["read", "create", "update", "delete"];

beforeEach(() => {
  jest.clearAllMocks();
  (getTags as jest.Mock).mockResolvedValue(TAGS);
});

/** The list has loaded — asserting an absence before this point would pass
 *  against the skeleton rows and prove nothing. */
async function waitForRows() {
  expect(await screen.findByText("Key Account")).toBeInTheDocument();
}

describe("Tags row actions", () => {
  it("gives a read-only Partner Tag User no row actions at all", async () => {
    mockUseAuth.mockReturnValue(withTagPermissions(TAG_USER));
    render(<PartnerTagsPage />);
    await waitForRows();

    expect(screen.queryByTitle("Edit")).not.toBeInTheDocument();
    expect(screen.queryByTitle("Delete")).not.toBeInTheDocument();
    // ...and no New Tag either, which was already gated.
    expect(screen.queryByRole("button", { name: /New Tag/i })).not.toBeInTheDocument();
  });

  it("gives a Partner Tag Manager Edit but not Delete", async () => {
    mockUseAuth.mockReturnValue(withTagPermissions(TAG_MANAGER));
    render(<PartnerTagsPage />);
    await waitForRows();

    expect(screen.getAllByTitle("Edit")).toHaveLength(TAGS.length);
    expect(screen.queryByTitle("Delete")).not.toBeInTheDocument();
  });

  it("gives a Partner Tag Admin both", async () => {
    mockUseAuth.mockReturnValue(withTagPermissions(TAG_ADMIN));
    render(<PartnerTagsPage />);
    await waitForRows();

    expect(screen.getAllByTitle("Edit")).toHaveLength(TAGS.length);
    expect(screen.getAllByTitle("Delete")).toHaveLength(TAGS.length);
  });

  it("gives a tenant admin both", async () => {
    mockUseAuth.mockReturnValue({
      state: {
        status: "authenticated",
        user: { id: "u1", is_admin: true, groups: [] },
        accessToken: "t",
      },
      login: jest.fn(),
      logout: jest.fn(),
    });
    render(<PartnerTagsPage />);
    await waitForRows();

    expect(screen.getAllByTitle("Edit")).toHaveLength(TAGS.length);
    expect(screen.getAllByTitle("Delete")).toHaveLength(TAGS.length);
  });

  it("keeps the header and body column counts in step for a read-only role", async () => {
    // The actions column is dropped rather than left empty, so the header must
    // lose its cell too or every row is one <td> wider than its <th>s.
    mockUseAuth.mockReturnValue(withTagPermissions(TAG_USER));
    render(<PartnerTagsPage />);
    await waitForRows();

    await waitFor(() => {
      const headerCells = document.querySelectorAll("thead th");
      const firstRowCells = document.querySelectorAll("tbody tr:first-child td");
      expect(firstRowCells).toHaveLength(headerCells.length);
    });
  });
});
