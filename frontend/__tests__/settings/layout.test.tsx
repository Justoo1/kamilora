import { render, screen } from "@/test-utils";
import SettingsLayout from "@/app/(dashboard)/settings/layout";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/general"),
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

jest.mock("next/link", () => {
  const MockLink = ({
    children,
    href,
  }: {
    children: React.ReactNode;
    href: string;
  }) => <a href={href}>{children}</a>;
  MockLink.displayName = "MockLink";
  return MockLink;
});

describe("SettingsLayout", () => {
  it("renders children", () => {
    render(
      <SettingsLayout>
        <div data-testid="child-content">hello</div>
      </SettingsLayout>
    );
    expect(screen.getByTestId("child-content")).toBeInTheDocument();
  });

  it("renders the sidebar with the Settings app name", () => {
    render(
      <SettingsLayout>
        <span />
      </SettingsLayout>
    );
    // "Settings" appears in both the sidebar header and the mobile nav bar —
    // both are correct, so we assert at least one is present.
    const matches = screen.getAllByText("Settings");
    expect(matches.length).toBeGreaterThanOrEqual(1);
  });

  it("renders the 'My Apps' back link", () => {
    render(
      <SettingsLayout>
        <span />
      </SettingsLayout>
    );
    const link = screen.getByRole("link", { name: /my apps/i });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute("href", "/apps");
  });

  it("renders sidebar navigation entries", () => {
    render(
      <SettingsLayout>
        <span />
      </SettingsLayout>
    );
    expect(screen.getByRole("link", { name: /general/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /company/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /groups/i })).toBeInTheDocument();
  });
});
