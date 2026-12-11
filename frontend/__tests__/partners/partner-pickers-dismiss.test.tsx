import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { PartnerFormContent } from "@/app/(dashboard)/partners/components/PartnerFormContent";

/**
 * The partner form's Parent Company and Linked User pickers close when the
 * person moves on — a press outside, Escape, or tabbing away — instead of
 * staying open over the fields and filters below (Nii, 2026-10-21). Leaving
 * without picking puts back what was picked, so the box never shows a name
 * that is not the one saved.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/partners/new"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() })),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        is_admin: false,
        groups: [{ app_name: "partners", permissions: ["read", "create", "update"] }],
      },
      accessToken: "t",
    },
    login: jest.fn(),
    logout: jest.fn(),
  }),
}));

jest.mock("@/lib/user-directory", () => ({
  listUserDirectory: jest.fn(async () => [
    { id: "u7", email: "dana@lab.example", full_name: "Dana Requester", active: true },
  ]),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: { get: jest.fn(async () => []), post: jest.fn(), put: jest.fn(), delete: jest.fn() },
}));

jest.mock("@/lib/products", () => ({
  fetchPricelists: jest.fn(async () => ({ items: [] })),
  pricelistDisplayName: (p: { name: string }) => p.name,
}));

const ACME = {
  id: "acme",
  partner_type: "company",
  name: "Acme Labs",
  address_line1: "1 Science Park",
  address_line2: null,
  city: "Boston",
  state: "MA",
  postal_code: "02110",
  country: "US",
  phone: "+1 617 555 0100",
  website: "https://acme.example.com",
  tax_id: "12-3456789",
  currency: "EUR",
  payment_terms: 45,
  email: "hello@acme.example.com",
};
const INITECH = {
  id: "initech",
  partner_type: "company",
  name: "Initech",
  address_line1: null,
  address_line2: null,
  city: "Austin",
  state: "TX",
  postal_code: null,
  country: "US",
  phone: null,
  website: null,
  tax_id: null,
  currency: "USD",
  payment_terms: null,
  email: null,
};

jest.mock("@/lib/partners", () => {
  const actual = jest.requireActual("@/lib/partners");
  return {
    ...actual,
    getTags: jest.fn(async () => []),
    createTag: jest.fn(),
    getPartners: jest.fn(async () => ({ items: [ACME, INITECH] })),
    getPartner: jest.fn(async (id: string) => (id === "acme" ? ACME : INITECH)),
    createPartner: jest.fn(async (body: object) => ({ id: "new", ...body })),
    updatePartner: jest.fn(),
    setPartnerTags: jest.fn(async (id: string) => ({ id })),
  };
});

const box = (placeholder: string) => screen.getByPlaceholderText(placeholder) as HTMLInputElement;

beforeEach(() => jest.clearAllMocks());

describe("Parent Company", () => {
  it("closes on a press outside, and keeps no stray text", async () => {
    render(<PartnerFormContent mode="create" initialType="individual" />);
    fireEvent.change(box("Search company…"), { target: { value: "Acm" } });
    expect(await screen.findByRole("button", { name: "Acme Labs" })).toBeInTheDocument();

    fireEvent.mouseDown(document.body);

    expect(screen.queryByRole("button", { name: "Acme Labs" })).not.toBeInTheDocument();
    expect(box("Search company…").value).toBe("");
  });

  it("closes on Escape, back to the company picked", async () => {
    render(<PartnerFormContent mode="create" initialType="individual" />);
    fireEvent.change(box("Search company…"), { target: { value: "Acm" } });
    fireEvent.click(await screen.findByRole("button", { name: "Acme Labs" }));
    await waitFor(() => expect(box("Search company…").value).toBe("Acme Labs"));

    fireEvent.change(box("Search company…"), { target: { value: "Ini" } });
    expect(await screen.findByRole("button", { name: "Initech" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });

    expect(screen.queryByRole("button", { name: "Initech" })).not.toBeInTheDocument();
    expect(box("Search company…").value).toBe("Acme Labs");
  });

  it("closes when focus moves to another field", async () => {
    render(<PartnerFormContent mode="create" initialType="individual" />);
    fireEvent.change(box("Search company…"), { target: { value: "Acm" } });
    expect(await screen.findByRole("button", { name: "Acme Labs" })).toBeInTheDocument();

    fireEvent.focusIn(box("City"));

    expect(screen.queryByRole("button", { name: "Acme Labs" })).not.toBeInTheDocument();
  });

  it("still picks on a press inside it", async () => {
    render(<PartnerFormContent mode="create" initialType="individual" />);
    fireEvent.change(box("Search company…"), { target: { value: "Acm" } });
    const option = await screen.findByRole("button", { name: "Acme Labs" });
    fireEvent.mouseDown(option);
    fireEvent.click(option);
    await waitFor(() => expect(box("Search company…").value).toBe("Acme Labs"));
  });
});

describe("Linked User", () => {
  it("closes on a press outside, back to the user picked", async () => {
    render(<PartnerFormContent mode="create" initialType="individual" />);
    fireEvent.change(box("Search by email or name…"), { target: { value: "dan" } });
    fireEvent.click(await screen.findByRole("button", { name: /dana@lab.example/ }));
    expect(box("Search by email or name…").value).toBe("dana@lab.example");

    fireEvent.change(box("Search by email or name…"), { target: { value: "da" } });
    expect(await screen.findByRole("button", { name: /dana@lab.example/ })).toBeInTheDocument();
    fireEvent.mouseDown(document.body);

    expect(screen.queryByRole("button", { name: /dana@lab.example/ })).not.toBeInTheDocument();
    expect(box("Search by email or name…").value).toBe("dana@lab.example");
  });
});
