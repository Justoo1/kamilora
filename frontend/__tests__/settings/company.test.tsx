import { render, screen, fireEvent, waitFor } from "@/test-utils";
import CompanyPage from "@/app/(dashboard)/settings/company/page";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/settings/company"),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: jest.fn(() => ({
    state: {
      status: "authenticated",
      user: { id: "mock-user-id", email: "admin@example.org", full_name: "Administrator", is_admin: true, active: true, email_verified: true, is_locked: false, last_login: null, profile: null, groups: [] },
      accessToken: "test-token",
    },
    login: jest.fn(),
    loginWithSSO: jest.fn(),
    logout: jest.fn(),
  })),
}));

jest.mock("@/context/brand-context", () => ({
  useBrand: jest.fn(() => ({
    colors: null,
    logoUrl: null,
    companyName: "Brightway Science, Inc.",
    reload: jest.fn(),
  })),
}));

jest.mock("@/lib/api-client", () => ({
  apiClient: {
    get: jest.fn(),
    post: jest.fn(),
    patch: jest.fn(),
    patchForm: jest.fn(),
    delete: jest.fn(),
  },
}));

// The editor is a contenteditable; a textarea stands in so jsdom can type —
// same stand-in used elsewhere for this component (e.g. RequestFormContent).
jest.mock("@/components/shared/RichTextEditor", () => ({
  RichTextEditor: ({
    value,
    onChange,
    placeholder,
    disabled,
  }: {
    value: string;
    onChange: (v: string) => void;
    placeholder?: string;
    disabled?: boolean;
  }) => (
    <textarea
      aria-label="Default Terms and Conditions"
      placeholder={placeholder}
      value={value}
      disabled={disabled}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));

import { apiClient } from "@/lib/api-client";

const mockCompanyData = {
  id: 1,
  company_name: "Brightway Science, Inc.",
  tagline: "Science you can trust",
  website: "https://example.org",
  email: "info@example.org",
  phone: "913-308-0700",
  fax: "",
  address_line1: "15010 W 95th St",
  city: "Lenexa",
  state: "KS",
  postal_code: "66215",
  country: "United States",
  default_currency: "USD",
  fiscal_year_end: "December",
  tax_id: "",
  registration_number: "",
  default_terms_and_conditions: "Payment due within 30 days of invoice.",
  expiration_duration: 90,
  primary_color: null,
  secondary_color: null,
  accent_color: null,
  logo: "/media/logo.png",
  favicon: null,
};

beforeEach(() => {
  (apiClient.get as jest.Mock).mockImplementation((url: string) => {
    if (url === "/company/") return Promise.resolve(mockCompanyData);
    return Promise.resolve({});
  });
});

afterEach(() => {
  jest.clearAllMocks();
});

describe("CompanyPage", () => {
  describe("header", () => {
    it("renders the breadcrumb", async () => {
      render(<CompanyPage />);
      await waitFor(() => expect(screen.getByText("Settings")).toBeInTheDocument());
      expect(screen.getByText("Company")).toBeInTheDocument();
    });

    it("renders the Save Changes button", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByRole("button", { name: /save changes/i })).toBeInTheDocument()
      );
    });
  });

  describe("sections", () => {
    it("renders the Branding section", async () => {
      render(<CompanyPage />);
      await waitFor(() => expect(screen.getByText("Branding")).toBeInTheDocument());
    });

    it("renders the General Information section", async () => {
      render(<CompanyPage />);
      await waitFor(() => expect(screen.getByText("General Information")).toBeInTheDocument());
    });

    it("renders the Address section", async () => {
      render(<CompanyPage />);
      await waitFor(() => expect(screen.getByText("Address")).toBeInTheDocument());
    });

    it("renders the Financial & Legal section", async () => {
      render(<CompanyPage />);
      await waitFor(() => expect(screen.getByText("Financial & Legal")).toBeInTheDocument());
    });
  });

  describe("General Information fields", () => {
    it("pre-populates Company Name", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("Brightway Science, Inc.")).toBeInTheDocument()
      );
    });

    it("pre-populates Website", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("https://example.org")).toBeInTheDocument()
      );
    });

    it("pre-populates Company Email", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("info@example.org")).toBeInTheDocument()
      );
    });

    it("pre-populates Phone", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("913-308-0700")).toBeInTheDocument()
      );
    });

    it("allows updating the company name", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("Brightway Science, Inc.")).toBeInTheDocument()
      );
      const input = screen.getByDisplayValue("Brightway Science, Inc.");
      fireEvent.change(input, { target: { value: "New Company Name" } });
      expect(screen.getByDisplayValue("New Company Name")).toBeInTheDocument();
    });
  });

  describe("Address fields", () => {
    it("pre-populates Street Address", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("15010 W 95th St")).toBeInTheDocument()
      );
    });

    it("pre-populates City", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("Lenexa")).toBeInTheDocument()
      );
    });

    it("pre-populates State", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("KS")).toBeInTheDocument()
      );
    });

    it("pre-populates ZIP", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("66215")).toBeInTheDocument()
      );
    });
  });

  describe("Financial & Legal fields", () => {
    it("renders the Currency selector with USD selected", async () => {
      render(<CompanyPage />);
      await waitFor(() => expect(screen.getByText("Financial & Legal")).toBeInTheDocument());
      const usdOption = screen.getByRole("option", {
        name: /USD — US Dollar/i,
      }) as HTMLOptionElement;
      expect(usdOption.selected).toBe(true);
    });

    it("renders the Tax ID field", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByPlaceholderText("XX-XXXXXXX")).toBeInTheDocument()
      );
    });

    it("pre-populates Default Terms and Conditions", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(
          screen.getByDisplayValue("Payment due within 30 days of invoice.")
        ).toBeInTheDocument()
      );
    });

    it("allows editing Default Terms and Conditions", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(
          screen.getByDisplayValue("Payment due within 30 days of invoice.")
        ).toBeInTheDocument()
      );
      const textarea = screen.getByDisplayValue(
        "Payment due within 30 days of invoice."
      );
      fireEvent.change(textarea, { target: { value: "Net 15 terms apply." } });
      expect(screen.getByDisplayValue("Net 15 terms apply.")).toBeInTheDocument();
    });

    it("pre-populates Expiration Duration", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("90")).toBeInTheDocument()
      );
    });

    it("allows editing Expiration Duration", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByDisplayValue("90")).toBeInTheDocument()
      );
      const input = screen.getByDisplayValue("90");
      fireEvent.change(input, { target: { value: "120" } });
      expect(screen.getByDisplayValue("120")).toBeInTheDocument();
    });
  });

  describe("Branding section", () => {
    it("renders Upload Logo button", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByRole("button", { name: /upload logo/i })).toBeInTheDocument()
      );
    });

    it("renders Remove button", async () => {
      render(<CompanyPage />);
      await waitFor(() =>
        expect(screen.getByRole("button", { name: /remove/i })).toBeInTheDocument()
      );
    });
  });
});
