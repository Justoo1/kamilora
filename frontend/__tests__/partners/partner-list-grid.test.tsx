import { render, screen } from "@/test-utils";
import { PartnerListContent } from "@/app/(dashboard)/partners/components/PartnerListContent";

/**
 * Equal-height cards in the partner grid (NAP-200).
 *
 * The defect only appeared with "Show inactive" on: the Inactive pill shares a
 * flex-wrap row with the type badge, so at the grid's narrow column widths it
 * wraps and makes that card taller. CSS grid sizes each row on its own content,
 * so only rows holding an inactive partner grew.
 *
 * jsdom computes no layout, so heights cannot be measured here. What can be
 * pinned is the mechanism: the grid levels its rows (`auto-rows-fr`) and the
 * card fills the track it is given (`h-full`). Either one alone leaves the bug
 * in place — a levelled row with a content-height card just adds whitespace
 * below it — so both are asserted, on the real rendered nodes rather than on
 * the source.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/partners"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/partners", () => {
  const actual = jest.requireActual("@/lib/partners");
  return { ...actual, getPartners: jest.fn() };
});

import { getPartners } from "@/lib/partners";

const partner = (over: Record<string, unknown>) => ({
  id: "p1",
  partner_type: "company",
  name: "Acme",
  ref: null,
  is_customer: true,
  is_vendor: false,
  email: "hi@acme.test",
  phone: null,
  country: null,
  is_active: true,
  parent: null,
  tags: [],
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
    login: jest.fn(),
    logout: jest.fn(),
  });
  (getPartners as jest.Mock).mockResolvedValue({
    items: [
      partner({ id: "p1", name: "Active Co" }),
      // The card that used to wrap and stretch its row.
      partner({ id: "p2", name: "Dormant Co", is_active: false }),
      partner({ id: "p3", name: "Another Co" }),
    ],
    total: 3,
    pages: 1,
    page: 1,
    size: 24,
  });
});

describe("Partner grid card heights", () => {
  it("levels every row and lets each card fill its track", async () => {
    render(<PartnerListContent />);

    const inactiveCard = (await screen.findByText("Dormant Co")).closest("button")!;
    const activeCard = screen.getByText("Active Co").closest("button")!;

    expect(inactiveCard).toHaveClass("h-full");
    expect(activeCard).toHaveClass("h-full");

    const grid = inactiveCard.parentElement!;
    expect(grid).toHaveClass("auto-rows-fr");
    // Same grid for both, or levelling one says nothing about the other.
    expect(activeCard.parentElement).toBe(grid);
  });

  it("renders the inactive card in the same grid, not a separate section", async () => {
    // A "fix" that split inactive partners into their own block would also make
    // the heights look even, and would be the wrong answer.
    render(<PartnerListContent />);

    const cards = [
      (await screen.findByText("Active Co")).closest("button")!,
      screen.getByText("Dormant Co").closest("button")!,
      screen.getByText("Another Co").closest("button")!,
    ];
    const parents = new Set(cards.map((c) => c.parentElement));
    expect(parents.size).toBe(1);
  });
});
