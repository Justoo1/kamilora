/** The product's Description is rich text (TipTap, the editor Accounting
 *  uses). It was a plain "Internal Notes" box; notes written then, and
 *  imports, are still plain text and must keep their line breaks. */

import { render, screen, waitFor } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import type { ProductTemplate } from "@/lib/products";
import { plainTextToRichText } from "@/lib/rich-text";

jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  usePathname: jest.fn(() => "/products/t1"),
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({ formatDate: (iso: string) => iso }),
}));


jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return {
    ...actual,
    fetchProductCategories: jest.fn().mockResolvedValue([]),
    fetchUoMs: jest.fn().mockResolvedValue([]),
    getProductSettings: jest.fn().mockResolvedValue({}),
    listTemplateImages: jest.fn(),
    fetchSuppliers: jest.fn(),
    createSupplier: jest.fn(),
    deleteSupplier: jest.fn(),
  };
});

jest.mock("@/lib/partners", () => ({
  getPartners: jest.fn().mockResolvedValue({ items: [] }),
}));

import { listTemplateImages } from "@/lib/products";

const TEMPLATE = {
  id: "t1",
  name: "Varnish",
  display_name: "Varnish",
  type: "consu",
  active: true,
  is_storable: true,
  tracking: "none",
  cost_method: "standard",
  list_price: "10",
  standard_price: "4",
  product_variant_count: 1,
  pricelist_item_count: 0,
  categ_id: null,
  default_code: "VRN",
  description: "Keep dry.\nStore below 25 °C.",
  barcode: null,
} as unknown as ProductTemplate;

beforeEach(() => {
  jest.clearAllMocks();
  (listTemplateImages as jest.Mock).mockResolvedValue([]);
});

describe("plainTextToRichText", () => {
  it("turns each line of plain text into a paragraph, escaping markup", () => {
    expect(plainTextToRichText("Keep dry.\nStore < 25 °C & sealed")).toBe(
      "<p>Keep dry.</p><p>Store &lt; 25 °C &amp; sealed</p>",
    );
  });

  it("leaves HTML from the editor as it is", () => {
    expect(plainTextToRichText("<p><strong>Keep</strong> dry</p>")).toBe(
      "<p><strong>Keep</strong> dry</p>",
    );
  });

  it("gives nothing for no description", () => {
    expect(plainTextToRichText(null)).toBe("");
    expect(plainTextToRichText("")).toBe("");
  });
});

describe("the Description field on the product form", () => {
  it("says Description once, not Internal Notes", async () => {
    // The section heading names the editor; a field label under it read
    // "Description" twice.
    const { container } = render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
    await waitFor(() =>
      expect(container.querySelector('.ProseMirror[aria-label="Description"]')).not.toBeNull(),
    );
    expect(screen.getAllByText("Description")).toHaveLength(1);
    expect(screen.queryByText("Internal Notes")).not.toBeInTheDocument();
  });

  it("shows a plain-text note line by line in the rich-text editor", async () => {
    const { container } = render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
    await waitFor(() =>
      expect(container.querySelector(".rich-text-editor .ProseMirror")).not.toBeNull(),
    );
    const paragraphs = Array.from(
      container.querySelectorAll(".rich-text-editor .ProseMirror p"),
    ).map((p) => p.textContent);
    expect(paragraphs).toEqual(["Keep dry.", "Store below 25 °C."]);
  });
});
