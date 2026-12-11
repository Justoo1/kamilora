import { render, screen } from "@/test-utils";
import { AppSidebar } from "@/components/shared/AppSidebar";

/**
 * Who sees what in the Test System Management sidebar.
 *
 * One backend app (`test_management`), but four verbs past CRUD, and two of
 * them gate their own nav entries: `configure` hides the Configuration group,
 * `import_weights` hides the bulk import. The negative cases are what matter —
 * a heading whose only screen 403s is worse than no heading.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/tests"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

const withPermissions = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "test_management", permissions }],
    },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

const VIEWER = ["read"];
const TECHNICIAN = ["read", "create", "update", "import_weights"];
const MANAGER = [
  "read",
  "create",
  "update",
  "configure",
  "review_exam",
  "intake",
  "import_weights",
];

describe("Test System Management sidebar", () => {
  it("shows the colony to a viewer", () => {
    mockUseAuth.mockReturnValue(withPermissions(VIEWER));
    render(<AppSidebar appId="test-management" />);
    // The module's name on screen (Nii, 2026-11-10); its key stays
    // test_management, so nothing stored or linked changed with it.
    expect(screen.getByText("Test System Management")).toBeVisible();
    expect(screen.getByText("Test Systems")).toBeVisible();
    // Due dates are a section of the Overview, not a menu entry.
    expect(screen.queryByText("Due Dates")).not.toBeInTheDocument();
  });

  it("hides Configuration from a viewer", () => {
    mockUseAuth.mockReturnValue(withPermissions(VIEWER));
    render(<AppSidebar appId="test-management" />);
    // `queryByText`, not `getByText` — the assertion is that the heading is
    // absent, and a group whose children all resolve hidden is dropped whole.
    expect(screen.queryByText("Configuration")).not.toBeInTheDocument();
  });

  it("hides Import Weights from a viewer", () => {
    mockUseAuth.mockReturnValue(withPermissions(VIEWER));
    render(<AppSidebar appId="test-management" />);
    expect(screen.queryByText("Import Weights")).not.toBeInTheDocument();
  });

  it("offers Import Weights to a technician but not Configuration", () => {
    mockUseAuth.mockReturnValue(withPermissions(TECHNICIAN));
    render(<AppSidebar appId="test-management" />);
    expect(screen.getByText("Import Weights")).toBeVisible();
    expect(screen.queryByText("Configuration")).not.toBeInTheDocument();
  });

  it("offers everything to a manager", () => {
    mockUseAuth.mockReturnValue(withPermissions(MANAGER));
    render(<AppSidebar appId="test-management" />);
    expect(screen.getByText("Configuration")).toBeVisible();
    expect(screen.getByText("Import Weights")).toBeVisible();
    expect(screen.getByText("Reports")).toBeVisible();
  });

  it("shows nothing at all to somebody with no test management role", () => {
    mockUseAuth.mockReturnValue({
      state: {
        status: "authenticated",
        user: { id: "u1", is_admin: false, groups: [] },
        accessToken: "t",
      },
      login: jest.fn(),
      logout: jest.fn(),
    });
    render(<AppSidebar appId="test-management" />);
    expect(screen.queryByText("Test Systems")).not.toBeInTheDocument();
  });
});
