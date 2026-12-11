import { render, screen } from "@/test-utils";
import { AppSidebar } from "@/components/shared/AppSidebar";

/**
 * Who sees Competency Search in the Employees sidebar.
 *
 * The API (`COMPETENCY_SEARCH_GRANTS`, hr/dependencies.py) lets in `read` on
 * either hr_employees (every Employee User) or hr_training, so the link has to
 * show for both — and stay hidden from a Trainee, whose hr_training group
 * holds no `read` and whose page would only say Access Denied.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/hr/employees"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

const withGroups = (groups: { app_name: string; permissions: string[] }[]) => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: false, groups },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

describe("Competency Search nav link", () => {
  it("shows to an Employee User", () => {
    mockUseAuth.mockReturnValue(
      withGroups([{ app_name: "hr_employees", permissions: ["read"] }]),
    );
    render(<AppSidebar appId="hr" />);
    expect(screen.getByText("Competency Search")).toBeVisible();
  });

  it("shows to a training-record reader with no hr_employees role", () => {
    mockUseAuth.mockReturnValue(
      withGroups([
        { app_name: "hr_training", permissions: ["read", "create", "update"] },
      ]),
    );
    render(<AppSidebar appId="hr" />);
    expect(screen.getByText("Competency Search")).toBeVisible();
  });

  it("hides from a Trainee-only user", () => {
    mockUseAuth.mockReturnValue(
      withGroups([{ app_name: "hr_training", permissions: ["sign_employee"] }]),
    );
    render(<AppSidebar appId="hr" />);
    expect(screen.queryByText("Competency Search")).not.toBeInTheDocument();
  });

  it("hides from someone whose only HR role is another HR app", () => {
    mockUseAuth.mockReturnValue(
      withGroups([{ app_name: "hr_payroll", permissions: ["read"] }]),
    );
    render(<AppSidebar appId="hr" />);
    expect(screen.queryByText("Competency Search")).not.toBeInTheDocument();
  });
});
