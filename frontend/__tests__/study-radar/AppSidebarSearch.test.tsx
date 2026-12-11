import { render, screen, fireEvent } from "@/test-utils";
import { AppSidebar } from "@/components/shared/AppSidebar";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/study-radar/studies"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "mock-user-id", email: "admin@test.com", full_name: "Test Admin", is_admin: true, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: [] },
      accessToken: "mock-token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  }),
}));

describe("AppSidebar search (Projects)", () => {
  it("renders the search input", () => {
    render(<AppSidebar appId="study-radar" />);
    expect(screen.getByPlaceholderText(/search menu/i)).toBeInTheDocument();
  });

  it("shows all nav items when search is empty", () => {
    render(<AppSidebar appId="study-radar" />);
    expect(screen.getByText("Studies")).toBeInTheDocument();
    expect(screen.getByText("Reporting")).toBeInTheDocument();
    expect(screen.getByText("Configuration")).toBeInTheDocument();
  });

  it("filters to matching top-level link items", () => {
    render(<AppSidebar appId="study-radar" />);
    const input = screen.getByPlaceholderText(/search menu/i);
    fireEvent.change(input, { target: { value: "gantt" } });
    expect(screen.getByText("Study Gantt")).toBeInTheDocument();
    expect(screen.queryByText("Archived Studies")).not.toBeInTheDocument();
  });

  it("shows group and matching children when child matches", () => {
    render(<AppSidebar appId="study-radar" />);
    const input = screen.getByPlaceholderText(/search menu/i);
    fireEvent.change(input, { target: { value: "milestones" } });
    // The group header should appear
    expect(screen.getByText("Reporting")).toBeInTheDocument();
    // The matching child should appear
    expect(screen.getByText("Milestones")).toBeInTheDocument();
    // A non-matching child should be hidden
    expect(screen.queryByText("Dates")).not.toBeInTheDocument();
  });

  it("shows group with all children when group label matches", () => {
    render(<AppSidebar appId="study-radar" />);
    const input = screen.getByPlaceholderText(/search menu/i);
    fireEvent.change(input, { target: { value: "reporting" } });
    expect(screen.getByText("Reporting")).toBeInTheDocument();
  });

  it("shows no results message when nothing matches", () => {
    render(<AppSidebar appId="study-radar" />);
    const input = screen.getByPlaceholderText(/search menu/i);
    fireEvent.change(input, { target: { value: "xyzzznotfound" } });
    expect(screen.getByText(/no results/i)).toBeInTheDocument();
  });

  it("clears search when × button is clicked", () => {
    render(<AppSidebar appId="study-radar" />);
    const input = screen.getByPlaceholderText(/search menu/i);
    fireEvent.change(input, { target: { value: "gantt" } });
    // × button appears
    const clearBtn = screen.getByRole("button", { name: "" }); // icon-only button
    fireEvent.click(clearBtn);
    expect((input as HTMLInputElement).value).toBe("");
    // All items visible again
    expect(screen.getByText("Archived Studies")).toBeInTheDocument();
  });

  it("is case-insensitive", () => {
    render(<AppSidebar appId="study-radar" />);
    const input = screen.getByPlaceholderText(/search menu/i);
    fireEvent.change(input, { target: { value: "ARCHIVED" } });
    expect(screen.getByText("Archived Studies")).toBeInTheDocument();
  });
});
