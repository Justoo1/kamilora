import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { PartnerDetailContent } from "@/app/(dashboard)/partners/components/PartnerDetailContent";

/**
 * Reactivating a deactivated partner (NAP-199).
 *
 * Deactivation used to be a one-way door — the detail header rendered Deactivate
 * behind `partner.is_active &&` with no else branch, and there was no endpoint
 * to call anyway. So the assertions that matter are the pairing (exactly one of
 * the two actions is offered, never both, never neither) and that Activate
 * carries the same `partners: delete` gate as Deactivate: whoever may archive a
 * record is who may bring it back.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/partners/p1"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

const mockUseAuth = jest.fn();
// The contact page now carries the Chatter thread and its activities; neither is
// what this test is about.
const mockChatterProps = jest.fn();
jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: (props: { title?: string }) => {
    mockChatterProps(props);
    return null;
  },
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/partners", () => {
  const actual = jest.requireActual("@/lib/partners");
  return {
    ...actual,
    getPartner: jest.fn(),
    activatePartner: jest.fn(),
    deactivatePartner: jest.fn(),
  };
});

import { getPartner, activatePartner } from "@/lib/partners";

const PARTNER = {
  id: "p1",
  partner_type: "company",
  name: "Archived Corp",
  ref: null,
  is_customer: false,
  is_vendor: false,
  is_active: false,
  parent: null,
  parent_id: null,
  children: [],
  children_count: 0,
  tags: [],
  user: null,
  user_id: null,
  email: null,
  phone: null,
  mobile: null,
  website: null,
  address_line1: null,
  address_line2: null,
  city: null,
  state: null,
  postal_code: null,
  country: null,
  currency: "USD",
  tax_id: null,
  payment_terms: null,
  notes: null,
  job_position: null,
  pricelist_id: null,
  resolved_pricelist_id: null,
  resolved_pricelist_name: null,
  created_at: "2026-08-01T00:00:00Z",
  updated_at: "2026-08-01T00:00:00Z",
};

const withPartnerPermissions = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "partners", permissions }],
    },
    accessToken: "t",
  },
  login: jest.fn(),
  logout: jest.fn(),
});

const CONTACT_ADMIN = ["read", "create", "update", "delete"];
const CONTACT_MANAGER = ["read", "create", "update"];

beforeEach(() => {
  jest.clearAllMocks();
});

describe("Activate on a deactivated partner", () => {
  it("heads the contact's thread with the Chatter's own title, Audit Trail, not History", async () => {
    (getPartner as jest.Mock).mockResolvedValue(PARTNER);
    mockUseAuth.mockReturnValue(withPartnerPermissions(CONTACT_ADMIN));
    render(<PartnerDetailContent partnerId="p1" />);
    await waitFor(() => expect(mockChatterProps).toHaveBeenCalled());
    expect(mockChatterProps.mock.lastCall?.[0].title).toBeUndefined();
  });

  it("offers Activate, and not Deactivate, to a Contact Admin", async () => {
    (getPartner as jest.Mock).mockResolvedValue(PARTNER);
    mockUseAuth.mockReturnValue(withPartnerPermissions(CONTACT_ADMIN));
    render(<PartnerDetailContent partnerId="p1" />);

    expect(
      await screen.findByRole("button", { name: /^Activate$/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Deactivate$/ }),
    ).not.toBeInTheDocument();
  });

  it("offers Deactivate, and not Activate, on an active partner", async () => {
    (getPartner as jest.Mock).mockResolvedValue({ ...PARTNER, is_active: true });
    mockUseAuth.mockReturnValue(withPartnerPermissions(CONTACT_ADMIN));
    render(<PartnerDetailContent partnerId="p1" />);

    expect(
      await screen.findByRole("button", { name: /^Deactivate$/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Activate$/ }),
    ).not.toBeInTheDocument();
  });

  it("hides Activate from a Contact Manager, who cannot deactivate either", async () => {
    (getPartner as jest.Mock).mockResolvedValue(PARTNER);
    mockUseAuth.mockReturnValue(withPartnerPermissions(CONTACT_MANAGER));
    render(<PartnerDetailContent partnerId="p1" />);

    // Edit proves the page rendered for this role — the absence below is about
    // the action, not about a failed render.
    expect(await screen.findByRole("button", { name: /^Edit$/ })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Activate$/ }),
    ).not.toBeInTheDocument();
  });

  it("confirms before activating, and does nothing on cancel", async () => {
    (getPartner as jest.Mock).mockResolvedValue(PARTNER);
    mockUseAuth.mockReturnValue(withPartnerPermissions(CONTACT_ADMIN));
    render(<PartnerDetailContent partnerId="p1" />);

    fireEvent.click(await screen.findByRole("button", { name: /^Activate$/ }));
    expect(await screen.findByText(/Activate Partner/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Cancel$/ }));
    await waitFor(() => {
      expect(activatePartner).not.toHaveBeenCalled();
    });
  });

  it("calls the endpoint and drops the Inactive pill on confirm", async () => {
    // The detail query has staleTime 0 and the success handler invalidates the
    // partners key, so a refetch follows the mutation. The mock has to move with
    // it the way the server does — a fixed mockResolvedValue would hand back the
    // deactivated record and look like the fix had not worked.
    let current = { ...PARTNER };
    (getPartner as jest.Mock).mockImplementation(async () => current);
    (activatePartner as jest.Mock).mockImplementation(async () => {
      current = { ...current, is_active: true };
      return current;
    });
    mockUseAuth.mockReturnValue(withPartnerPermissions(CONTACT_ADMIN));
    render(<PartnerDetailContent partnerId="p1" />);

    expect(await screen.findByText("Inactive")).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: /^Activate$/ }));
    // Two buttons now read "Activate": the header trigger and the dialog's
    // confirm. The dialog mounts last, so it is the one at the end.
    const buttons = await screen.findAllByRole("button", { name: /^Activate$/ });
    fireEvent.click(buttons[buttons.length - 1]);

    await waitFor(() => expect(activatePartner).toHaveBeenCalledWith("p1"));
    await waitFor(() => {
      expect(screen.queryByText("Inactive")).not.toBeInTheDocument();
    });
    expect(
      await screen.findByRole("button", { name: /^Deactivate$/ }),
    ).toBeInTheDocument();
  });

  it("surfaces a failure instead of closing the dialog", async () => {
    (getPartner as jest.Mock).mockResolvedValue(PARTNER);
    (activatePartner as jest.Mock).mockRejectedValue(
      new Error("This partner is already active"),
    );
    mockUseAuth.mockReturnValue(withPartnerPermissions(CONTACT_ADMIN));
    render(<PartnerDetailContent partnerId="p1" />);

    fireEvent.click(await screen.findByRole("button", { name: /^Activate$/ }));
    const buttons = await screen.findAllByRole("button", { name: /^Activate$/ });
    fireEvent.click(buttons[buttons.length - 1]);

    expect(
      await screen.findByText(/This partner is already active/i),
    ).toBeInTheDocument();
  });
});
