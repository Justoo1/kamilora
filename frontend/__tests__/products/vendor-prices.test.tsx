import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import type { ProductSupplier, ProductTemplate } from "@/lib/products";

/**
 * Vendor prices (Nii, 2026-10-20).
 *
 * A new product's vendor prices are typed on its form and saved with it —
 * the server takes both in one transaction, so a refused price leaves nothing
 * half-saved and everything still typed. A saved price can be edited, and an
 * edit over someone else's newer save is refused with a way to reload, never
 * a silent overwrite. Removing one asks first.
 */

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: jest.fn(() => ({ push, replace: jest.fn() })),
  usePathname: jest.fn(() => "/products/new"),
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


jest.mock("@/lib/toast", () => ({ toast: jest.fn() }));

jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return {
    ...actual,
    fetchProductCategories: jest.fn().mockResolvedValue([]),
    fetchUoMs: jest.fn().mockResolvedValue([]),
    getProductSettings: jest.fn().mockResolvedValue({}),
    listTemplateImages: jest.fn().mockResolvedValue([]),
    createProductTemplate: jest.fn(),
    fetchSuppliers: jest.fn(),
    createSupplier: jest.fn(),
    updateSupplier: jest.fn(),
    deleteSupplier: jest.fn(),
  };
});

jest.mock("@/lib/partners", () => ({
  getPartners: jest.fn().mockResolvedValue({
    items: [
      { id: "v1", name: "Medline Industries" },
      { id: "v2", name: "Fisher Scientific" },
    ],
  }),
  getPartner: jest.fn((id: string) =>
    Promise.resolve({ id, name: id === "v1" ? "Medline Industries" : "Fisher Scientific" }),
  ),
}));

import {
  createProductTemplate,
  deleteSupplier,
  fetchSuppliers,
  updateSupplier,
} from "@/lib/products";
import { ApiError } from "@/lib/api-client";
import { getPartners } from "@/lib/partners";
import { toast } from "@/lib/toast";

const TEMPLATE = {
  id: "t1",
  name: "Nitrile gloves",
  display_name: "Nitrile gloves",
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
  default_code: "GLV",
  barcode: null,
} as unknown as ProductTemplate;

const SAVED: ProductSupplier = {
  id: "s1",
  partner_id: "v1",
  product_tmpl_id: "t1",
  product_id: null,
  product_name: null,
  product_code: "MED-486802",
  sequence: 1,
  min_qty: "10.000000",
  price: "14.500000",
  currency: "USD",
  date_start: null,
  date_end: null,
  delay: 2,
  product_uom: null,
  updated_at: "2026-10-20T09:00:00.000000+00:00",
};

beforeEach(() => {
  jest.clearAllMocks();
  (fetchSuppliers as jest.Mock).mockResolvedValue({ items: [SAVED] });
});

async function pickVendor(scope: ReturnType<typeof within>, name: string) {
  // The picker is named by its label; it shows the vendor chosen.
  fireEvent.click(scope.getByRole("button", { name: /^vendor/i }));
  fireEvent.mouseDown(await scope.findByText(name));
}

/** A new product named "Nitrile gloves", on its Purchase tab. */
function newProduct() {
  render(<ProductTemplateForm mode="create" />);
  fireEvent.change(screen.getByLabelText(/product name/i), {
    target: { value: "Nitrile gloves" },
  });
  fireEvent.click(screen.getByRole("tab", { name: /^purchase$/i }));
}

const saveProduct = () => fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

// ── On a new product ─────────────────────────────────────────────────────────

describe("vendor prices on a new product", () => {
  it("are sent with the product, so both are saved together", async () => {
    (createProductTemplate as jest.Mock).mockResolvedValue({ ...TEMPLATE, id: "t9" });
    newProduct();

    fireEvent.click(screen.getByRole("button", { name: /add vendor price/i }));
    const row = within(screen.getByRole("group", { name: /vendor price 1/i }));
    await pickVendor(row, "Medline Industries");
    fireEvent.change(row.getByRole("spinbutton"), { target: { value: "14.5" } });
    saveProduct();

    await waitFor(() => expect(createProductTemplate).toHaveBeenCalledTimes(1));
    const payload = (createProductTemplate as jest.Mock).mock.calls[0][0];
    expect(payload.name).toBe("Nitrile gloves");
    expect(payload.suppliers).toEqual([
      expect.objectContaining({ partner_id: "v1", price: "14.5", min_qty: "0", delay: 1 }),
    ]);
    await waitFor(() => expect(push).toHaveBeenCalledWith("/products/t9"));
  });

  it("are not sent half-filled: every missing field is named, and nothing is saved", async () => {
    newProduct();
    fireEvent.click(screen.getByRole("button", { name: /add vendor price/i }));
    const row = within(screen.getByRole("group", { name: /vendor price 1/i }));
    fireEvent.change(row.getByRole("spinbutton"), { target: { value: "" } });

    // Save from another tab: the form brings the problem into view.
    fireEvent.click(screen.getByRole("tab", { name: /general information/i }));
    saveProduct();

    expect(await screen.findByText("Vendor is required.")).toBeInTheDocument();
    expect(screen.getByText("Price is required.")).toBeInTheDocument();
    expect(createProductTemplate).not.toHaveBeenCalled();
  });

  it("show a refusal from the server under the row it is about", async () => {
    (createProductTemplate as jest.Mock).mockRejectedValue(
      new ApiError("Medline Industries is not marked as a vendor in Contacts.", 422, null, {
        fields: {
          "suppliers.1.partner_id": "Medline Industries is not marked as a vendor in Contacts.",
        },
      }),
    );
    newProduct();
    fireEvent.click(screen.getByRole("button", { name: /add vendor price/i }));
    await pickVendor(within(screen.getByRole("group", { name: /vendor price 1/i })), "Fisher Scientific");
    fireEvent.click(screen.getByRole("button", { name: /add vendor price/i }));
    await pickVendor(within(screen.getByRole("group", { name: /vendor price 2/i })), "Medline Industries");
    saveProduct();

    const second = within(screen.getByRole("group", { name: /vendor price 2/i }));
    expect(
      await second.findByText("Medline Industries is not marked as a vendor in Contacts."),
    ).toBeInTheDocument();
    const first = within(screen.getByRole("group", { name: /vendor price 1/i }));
    expect(first.queryByText(/not marked as a vendor/i)).not.toBeInTheDocument();
    // Everything typed is still there to fix.
    expect(second.getByRole("button", { name: /^vendor/i })).toHaveTextContent("Medline Industries");
  });

  it("refuse dates out of order before sending", async () => {
    newProduct();
    fireEvent.click(screen.getByRole("button", { name: /add vendor price/i }));
    const row = within(screen.getByRole("group", { name: /vendor price 1/i }));
    await pickVendor(row, "Medline Industries");
    fireEvent.click(row.getByRole("button", { name: /more options/i }));
    fireEvent.change(row.getByLabelText(/^from$/i), { target: { value: "2026-11-02" } });
    fireEvent.change(row.getByLabelText(/^to$/i), { target: { value: "2026-11-01" } });
    saveProduct();

    expect(await row.findByText("To must be on or after From.")).toBeInTheDocument();
    expect(createProductTemplate).not.toHaveBeenCalled();
  });

  it("can be taken off again before saving", async () => {
    (createProductTemplate as jest.Mock).mockResolvedValue({ ...TEMPLATE, id: "t9" });
    newProduct();
    fireEvent.click(screen.getByRole("button", { name: /add vendor price/i }));
    fireEvent.click(screen.getByRole("button", { name: /remove vendor price 1/i }));
    saveProduct();

    await waitFor(() => expect(createProductTemplate).toHaveBeenCalledTimes(1));
    expect((createProductTemplate as jest.Mock).mock.calls[0][0].suppliers).toEqual([]);
  });
});

// ── On a saved product ───────────────────────────────────────────────────────

async function savedProduct() {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  fireEvent.click(screen.getByRole("tab", { name: /^purchase$/i }));
  await screen.findByText("14.50 USD");
}

describe("a saved vendor price", () => {
  it("can be edited, and the save carries the version that was opened", async () => {
    (updateSupplier as jest.Mock).mockResolvedValue({ ...SAVED, price: "15.250000" });
    await savedProduct();

    fireEvent.click(screen.getByRole("button", { name: /edit vendor price/i }));
    const form = within(screen.getByRole("group", { name: /edit vendor price/i }));
    // Opened with what is saved.
    // As typed, not as stored ("14.500000").
    expect(form.getByRole("spinbutton")).toHaveDisplayValue("14.5");
    await waitFor(() =>
      expect(form.getByRole("button", { name: /^vendor/i })).toHaveTextContent("Medline Industries"),
    );

    fireEvent.change(form.getByRole("spinbutton"), { target: { value: "15.25" } });
    fireEvent.click(form.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(updateSupplier).toHaveBeenCalledTimes(1));
    expect(updateSupplier).toHaveBeenCalledWith(
      "s1",
      expect.objectContaining({
        partner_id: "v1",
        price: "15.25",
        product_code: "MED-486802",
        expected_updated_at: SAVED.updated_at,
      }),
    );
    await waitFor(() => expect(toast).toHaveBeenCalledWith("Saved"));
    expect(screen.queryByRole("group", { name: /edit vendor price/i })).not.toBeInTheDocument();
  });

  it("is not overwritten when someone else saved it first: Reload starts again from theirs", async () => {
    (updateSupplier as jest.Mock).mockRejectedValue(
      new ApiError(
        "This vendor price was changed by someone else after you opened it. Reload to see their change, then make yours.",
        409,
      ),
    );
    await savedProduct();
    fireEvent.click(screen.getByRole("button", { name: /edit vendor price/i }));
    let form = within(screen.getByRole("group", { name: /edit vendor price/i }));
    fireEvent.change(form.getByRole("spinbutton"), { target: { value: "13" } });
    fireEvent.click(form.getByRole("button", { name: /^save$/i }));

    expect(await form.findByText(/changed by someone else/i)).toBeInTheDocument();

    const theirs = { ...SAVED, price: "16.000000", updated_at: "2026-10-20T09:05:00+00:00" };
    (fetchSuppliers as jest.Mock).mockResolvedValue({ items: [theirs] });
    fireEvent.click(form.getByRole("button", { name: /reload/i }));

    await waitFor(() => {
      form = within(screen.getByRole("group", { name: /edit vendor price/i }));
      expect(form.getByRole("spinbutton")).toHaveValue(16);
    });
    expect(form.queryByText(/changed by someone else/i)).not.toBeInTheDocument();

    // The next save is made against their version.
    (updateSupplier as jest.Mock).mockResolvedValue(theirs);
    fireEvent.click(form.getByRole("button", { name: /^save$/i }));
    await waitFor(() =>
      expect(updateSupplier).toHaveBeenLastCalledWith(
        "s1",
        expect.objectContaining({ expected_updated_at: theirs.updated_at }),
      ),
    );
  });

  it("opens on its own vendor even when the vendor list does not carry it", async () => {
    // Past the first hundred vendors, or no longer flagged as one.
    (getPartners as jest.Mock).mockResolvedValueOnce({
      items: [{ id: "v2", name: "Fisher Scientific" }],
    });
    await savedProduct();

    fireEvent.click(screen.getByRole("button", { name: /edit vendor price/i }));
    const form = within(screen.getByRole("group", { name: /edit vendor price/i }));
    await waitFor(() =>
      expect(form.getByRole("button", { name: /^vendor/i })).toHaveTextContent("Medline Industries"),
    );
  });

  it("is removed only after the removal is confirmed", async () => {
    (deleteSupplier as jest.Mock).mockResolvedValue(undefined);
    await savedProduct();

    fireEvent.click(screen.getByRole("button", { name: /remove vendor price/i }));
    expect(await screen.findByText(/remove this vendor price\?/i)).toBeInTheDocument();
    expect(deleteSupplier).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /^remove$/i }));
    await waitFor(() => expect(deleteSupplier).toHaveBeenCalledWith("s1"));
  });
});
