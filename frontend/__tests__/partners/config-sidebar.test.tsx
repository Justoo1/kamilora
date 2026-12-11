import { render, screen, waitFor, fireEvent } from "@/test-utils";
import { AppSidebar } from "@/components/shared/AppSidebar";

/**
 * Who sees what in the Partners sidebar (NAP-194).
 *
 * Partners is two backend apps, not one: `partners` governs the contact records,
 * `partner_tags` governs the tag catalogue behind Configuration. The sidebar
 * used to declare only the outer `partners` appId, so both halves resolved
 * against it — a Contact Admin with no tag role was offered a Configuration menu
 * whose only screen 403s, and (the mirror case) a tags-only role would have been
 * offered partner lists it cannot read.
 *
 * So the thing under test is not "a permission hides an entry" but that the two
 * apps stay independent in both directions: holding one must never grant or
 * withhold the other's screens.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/partners"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

const CONTACT_ADMIN = {
  app_name: "partners",
  permissions: ["read", "create", "update", "delete"],
};
const TAG_USER = { app_name: "partner_tags", permissions: ["read"] };

const withGroups = (groups: { app_name: string; permissions: string[] }[]) => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: false, groups },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

/** Groups render collapsed (the pathname matches no group), so a leaf is not in
 *  the DOM until its group is expanded. Groups are <button>, leaves are <a>. */
async function openGroup(label: string) {
  const group = await screen.findByRole("button", { name: new RegExp(label, "i") });
  fireEvent.click(group);
}

describe("Partners sidebar — partner_tags gating", () => {
  it("hides Configuration from a Contact Admin with no tag role", async () => {
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN]));
    render(<AppSidebar appId="partners" />);

    // The partner screens they DO hold are present, so this is a targeted
    // absence rather than an empty sidebar.
    expect(await screen.findByRole("link", { name: /All Partners/i })).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.queryByRole("button", { name: /Configuration/i }),
      ).not.toBeInTheDocument();
    });
  });

  it("shows Configuration ▸ Tags to a tag role", async () => {
    mockUseAuth.mockReturnValue(withGroups([CONTACT_ADMIN, TAG_USER]));
    render(<AppSidebar appId="partners" />);

    await openGroup("Configuration");
    expect(await screen.findByRole("link", { name: /Tags/i })).toBeInTheDocument();
  });

  it("gives a tags-only role Configuration but not the partner lists", async () => {
    mockUseAuth.mockReturnValue(withGroups([TAG_USER]));
    render(<AppSidebar appId="partners" />);

    await openGroup("Configuration");
    expect(await screen.findByRole("link", { name: /Tags/i })).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /All Partners/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Customers/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Vendors/i })).not.toBeInTheDocument();
  });

  it("leaves a tenant admin with the whole sidebar", async () => {
    mockUseAuth.mockReturnValue(asAdmin());
    render(<AppSidebar appId="partners" />);

    expect(await screen.findByRole("link", { name: /All Partners/i })).toBeInTheDocument();
    await openGroup("Configuration");
    expect(await screen.findByRole("link", { name: /Tags/i })).toBeInTheDocument();
  });
});
