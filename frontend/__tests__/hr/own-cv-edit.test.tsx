import { render, screen } from "@/test-utils";
import { CvTab } from "@/components/hr/CvTab";

/**
 * Everyone keeps their own CV up to date, with no training group; a
 * colleague's CV still needs the hr_training update right (the API's
 * require_own_employee_or_training_update, hr/dependencies.py).
 */

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/components/hr/document-signoff", () => ({
  SignOffPanel: () => null,
}));

jest.mock("@/lib/hr", () => ({
  ...jest.requireActual("@/lib/hr"),
  getEmployeeCv: jest.fn(async () => ({
    experience: [],
    education: [],
    professional_orgs: [],
    publications: [],
    courses: [],
  })),
  saveEmployeeCv: jest.fn(),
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

describe("CV tab edit controls", () => {
  beforeEach(() => {
    mockUseAuth.mockReturnValue(
      withGroups([{ app_name: "hr_employees", permissions: ["read"] }]),
    );
  });

  it("shows Save CV on your own record with no training group", async () => {
    render(<CvTab employeeId="e1" isOwnRecord />);
    expect(await screen.findByRole("button", { name: /Save CV/ })).toBeVisible();
  });

  it("stays read-only on a colleague's record", async () => {
    render(<CvTab employeeId="e2" />);
    expect(await screen.findByText("Curriculum Vitae")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Save CV/ })).not.toBeInTheDocument();
  });

  it("stays read-only on your own record once archived", async () => {
    render(<CvTab employeeId="e1" isOwnRecord archived />);
    expect(await screen.findByText("Curriculum Vitae")).toBeVisible();
    expect(screen.queryByRole("button", { name: /Save CV/ })).not.toBeInTheDocument();
  });
});
