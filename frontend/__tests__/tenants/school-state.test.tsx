import { render, screen } from "@/test-utils";
import { SchoolStateChip } from "@/components/tenants/SchoolStateChip";
import { SchoolSwitchedOff } from "@/components/tenants/SchoolSwitchedOff";

let mockUser: Record<string, unknown> = {};
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: mockUser, accessToken: "t" } }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDateTime: (iso: string) => iso, formatDate: (iso: string) => iso }),
}));

const school = (over: Record<string, unknown>) => ({
  state: "active",
  state_label: "Active",
  trial_days_left: null,
  covered_until: null,
  support_session: false,
  support_until: null,
  ...over,
});

describe("SchoolStateChip", () => {
  it("shows nothing while the school simply works", () => {
    mockUser = { is_admin: true, school: school({}) };
    const { container } = render(<SchoolStateChip />);
    expect(container).toBeEmptyDOMElement();
  });

  it("counts a trial's days and takes administrators to Subscription", () => {
    mockUser = { is_admin: true, school: school({ state: "trial", trial_days_left: 5 }) };
    render(<SchoolStateChip />);
    const link = screen.getByRole("link", { name: /Trial · 5 days left/ });
    expect(link).toHaveAttribute("href", "/settings/subscription");
  });

  it("says read-only, without a link for staff", () => {
    mockUser = { is_admin: false, school: school({ state: "read_only" }) };
    render(<SchoolStateChip />);
    expect(screen.getByRole("status", { name: /Read-only/ })).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("marks a support session", () => {
    mockUser = { is_admin: true, school: school({ support_session: true }) };
    render(<SchoolStateChip />);
    expect(screen.getByRole("status", { name: /Support session/ })).toBeInTheDocument();
  });
});

describe("SchoolSwitchedOff", () => {
  it("sends administrators to Subscription", () => {
    render(<SchoolSwitchedOff isAdmin closed={false} />);
    expect(screen.getByText("This school's account is switched off.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Subscription" })).toHaveAttribute("href", "/settings/subscription");
  });

  it("tells staff to ask an administrator", () => {
    render(<SchoolSwitchedOff isAdmin={false} closed />);
    expect(screen.getByText("This school's account is closed.")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
