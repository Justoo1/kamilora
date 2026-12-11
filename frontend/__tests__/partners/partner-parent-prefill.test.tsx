import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { PartnerFormContent } from "@/app/(dashboard)/partners/components/PartnerFormContent";

/**
 * An individual put under a company starts with the company's address, phone,
 * website and financial details, and every one stays editable. A field the
 * user typed is never overwritten; picking another company replaces only what
 * the previous one filled in.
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

import { createPartner } from "@/lib/partners";

const box = (placeholder: string) => screen.getByPlaceholderText(placeholder) as HTMLInputElement;
const phone = () => screen.getAllByPlaceholderText("+1 (555) 000-0000")[0] as HTMLInputElement;

async function pickCompany(name: string) {
  const search = box("Search company…");
  fireEvent.change(search, { target: { value: name.slice(0, 3) } });
  fireEvent.click(await screen.findByRole("button", { name }));
}

beforeEach(() => jest.clearAllMocks());

describe("A contact under a company", () => {
  it("starts with the company's details when added from the company", async () => {
    render(<PartnerFormContent mode="create" initialParentId="acme" initialType="individual" />);

    await waitFor(() => expect(box("City").value).toBe("Boston"));
    expect(box("Street address").value).toBe("1 Science Park");
    expect(box("Search company…").value).toBe("Acme Labs");
    expect(phone().value).toBe("+1 617 555 0100");
    expect(box("https://example.com").value).toBe("https://acme.example.com");
    expect(box("e.g. 12-3456789").value).toBe("12-3456789");
    expect(box("USD").value).toBe("EUR");
    expect(box("30").value).toBe("45");
    // The company's email is not the person's.
    expect(box("contact@example.com").value).toBe("");
    expect(screen.getByText(/filled from Acme Labs/)).toBeInTheDocument();

    // Still editable, and saved as the contact's own.
    fireEvent.change(box("City"), { target: { value: "Cambridge" } });
    fireEvent.change(box("Partner name"), { target: { value: "Jane Doe" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Partner" }));
    await waitFor(() => expect(createPartner).toHaveBeenCalled());
    expect(createPartner).toHaveBeenCalledWith(
      expect.objectContaining({
        parent_id: "acme",
        city: "Cambridge",
        address_line1: "1 Science Park",
        currency: "EUR",
        payment_terms: 45,
        email: null,
      }),
    );
  });

  it("keeps what was typed before the company was picked", async () => {
    render(<PartnerFormContent mode="create" initialType="individual" />);
    fireEvent.change(phone(), { target: { value: "+44 20 7946 0000" } });

    await pickCompany("Acme Labs");

    await waitFor(() => expect(box("City").value).toBe("Boston"));
    expect(phone().value).toBe("+44 20 7946 0000");
  });

  it("replaces only what the previous company filled in", async () => {
    render(<PartnerFormContent mode="create" initialType="individual" />);
    await pickCompany("Acme Labs");
    await waitFor(() => expect(box("City").value).toBe("Boston"));
    fireEvent.change(box("Street address"), { target: { value: "9 Home Lane" } });

    await pickCompany("Initech");

    await waitFor(() => expect(box("City").value).toBe("Austin"));
    expect(box("Street address").value).toBe("9 Home Lane");
    expect(box("e.g. 12-3456789").value).toBe("");
    expect(box("USD").value).toBe("USD");
    expect(screen.getByText(/filled from Initech/)).toBeInTheDocument();

    // Clearing the company keeps the details; they are the contact's now.
    fireEvent.click(screen.getByRole("button", { name: "Clear parent company" }));
    expect(box("City").value).toBe("Austin");
    expect(screen.queryByText(/filled from/)).not.toBeInTheDocument();
  });
});
