import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import { ProductTemplateForm } from "@/app/(dashboard)/products/components/ProductTemplateForm";
import type { ProductTemplate } from "@/lib/products";

/**
 * The Purchase tab (PROD-227, remounted).
 *
 * `SupplierEditor` was written for this tab and then orphaned when the product
 * tabs were restructured. Nothing has been able to set a vendor price since —
 * which quietly made replenishment untestable, because a reordering rule finds
 * its vendor through exactly this pricelist and reports "no vendor" without one.
 *
 * That is the kind of gap only an end-to-end run finds: both halves work, and
 * the thing joining them is missing.
 */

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

import { fetchSuppliers, listTemplateImages } from "@/lib/products";
import { API_BASE } from "@/lib/api-client";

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
  barcode: null,
} as unknown as ProductTemplate;

beforeEach(() => {
  jest.clearAllMocks();
  (fetchSuppliers as jest.Mock).mockResolvedValue([]);
  (listTemplateImages as jest.Mock).mockResolvedValue([]);
});

it("offers a Purchase tab on the product form", async () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  expect(screen.getByRole("tab", { name: /^purchase$/i })).toBeInTheDocument();
});

it("shows the vendor pricelist for this product on it", async () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  fireEvent.click(screen.getByRole("tab", { name: /^purchase$/i }));

  // Scoped to this template — the same editor doubles as a global config
  // surface when given no id, and a product page must not show every vendor
  // price in the tenant.
  await waitFor(() => expect(fetchSuppliers).toHaveBeenCalled());
  const call = (fetchSuppliers as jest.Mock).mock.calls[0][0];
  expect(call).toEqual(expect.objectContaining({ product_tmpl_id: "t1" }));
});

it("takes vendor prices before the product is saved", () => {
  /* They used to wait for the first Save ("Save the product first"). Now
     they are typed here and saved with the product, in one transaction —
     nothing is fetched, because nothing is saved yet. */
  render(<ProductTemplateForm mode="create" />);
  fireEvent.click(screen.getByRole("tab", { name: /^purchase$/i }));

  expect(screen.queryByText(/save the product first/i)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /add vendor price/i })).toBeInTheDocument();
  expect(fetchSuppliers).not.toHaveBeenCalled();
});

/* ── What the form asks for (and what it stops asking for up front) ──────────
 *
 * The tab collected eight fields of equal weight, two of them labelled "Vendor
 * Code" and "Vendor Name" directly beside a Vendor dropdown. Read literally
 * that is the dropdown again as free text, which is how it landed: "if I
 * select the vendor, what is the point of typing the name again?"
 *
 * They are Odoo's `product_supplierinfo.product_code` / `product_name` — what
 * the VENDOR calls OUR product, printed on the order so they recognise it. So
 * the fields stay, and the labels stop lying.
 */

/** The create form only — the list below it has Price and Min Qty columns of
 *  its own, and an unscoped query cannot tell a header from a field. */
const openPurchaseForm = async () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);
  fireEvent.click(screen.getByRole("tab", { name: /^purchase$/i }));
  await waitFor(() => expect(fetchSuppliers).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("button", { name: /add vendor price/i }));
  return within(screen.getByRole("group", { name: /new vendor price/i }));
};

it("asks only for the vendor and the price up front", async () => {
  const form = await openPurchaseForm();

  /* The two that decide whether replenishment can raise a receipt at all,
     and both marked required. */
  expect(form.getByRole("button", { name: /^vendor/i })).toHaveTextContent(/select vendor/i);
  expect(form.getByText(/^price$/i)).toBeInTheDocument();

  /* Everything with a working default is folded away, so the form reads as
     two questions rather than eight. */
  expect(form.queryByText(/their name for this product/i)).not.toBeInTheDocument();
  expect(form.queryByText(/lead time/i)).not.toBeInTheDocument();
});

it("still collects the rest, one click away", async () => {
  const form = await openPurchaseForm();
  fireEvent.click(form.getByRole("button", { name: /more options/i }));

  /* Nothing was dropped — Odoo's fields are all still here. */
  for (const label of [
    /their code for this product/i,
    /their name for this product/i,
    /^min qty$/i,
    /lead time/i,
    /^from$/i,
    /^to$/i,
  ]) {
    expect(form.getByText(label)).toBeInTheDocument();
  }
});

it("says whose name and code those two fields mean", async () => {
  const form = await openPurchaseForm();
  fireEvent.click(form.getByRole("button", { name: /more options/i }));

  /* "Vendor Name" beside a vendor dropdown reads as the vendor's own name.
     The label now says whose words they are, and the placeholder shows what
     it falls back to — our name and our code, passed down from the product. */
  const theirName = form.getByPlaceholderText("Varnish");
  const theirCode = form.getByPlaceholderText("VRN");
  expect(theirName).toHaveValue("");
  expect(theirCode).toHaveValue("");

  expect(
    form.getByText(/what this vendor calls the product/i),
  ).toBeInTheDocument();
});

/* ── The image the tab renders ───────────────────────────────────────────────
 *
 * Upload worked all along: the API stores the original plus four renditions and
 * answers 200 for the path it hands back. The form then put that path straight
 * into `src`, where the browser resolved it against the FRONTEND origin and
 * got a 404 page. Nothing in the request chain looked wrong — the picture just
 * never appeared.
 */


it("loads a product image from the API, not from itself", async () => {
  (listTemplateImages as jest.Mock).mockResolvedValue([
    {
      id: "i1",
      owner_type: "template",
      owner_id: "t1",
      url: "/uploads/products/c0/full.png",
      url_256: "/uploads/products/c0/small.png",
      mime_type: "image/png",
      sequence: 0,
      is_main: true,
    },
  ]);

  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  const img = await screen.findByRole("img", { name: /varnish/i });
  expect(img).toHaveAttribute(
    "src",
    `${API_BASE}/uploads/products/c0/small.png`,
  );
});

/* ── The tabs the form actually has ──────────────────────────────────────────
 *
 * Pinned as a set rather than one absence at a time, so both directions are
 * caught: a placeholder creeping back, and a real tab going missing.
 *
 * Check In and Check Out went because they promised a module that is not on the
 * way — an operator who opens one twice learns to distrust every other tab.
 * Variants went because nothing here sells the same product in several
 * versions, and the attribute editor it needed was orphaned anyway: a
 * half-reachable feature is worse than an absent one.
 */

it("offers exactly the three tabs that do something", () => {
  /* Inventory sits behind General Information: Track Inventory and Track By
     decide whether the thing can hold stock at all, and every batch, receipt
     and count downstream depends on them.

     Sales and Accounting are gone. Each rendered one sentence promising a
     module — "More sales options arrive with the Sales module" — and nothing
     else, ever. Purchase stays: it carries vendor prices, without which a
     reordering rule reports "no vendor", and it is where a product's reorder
     rule is going to live. */
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  expect(
    screen.getAllByRole("tab").map((t) => t.textContent?.trim()),
  ).toEqual(["General Information", "Inventory", "Purchase"]);
});

it("leaves no placeholder tab behind", () => {
  /* The failure mode this closes: an operator opens a tab, reads a promise
     about a module that is not coming, and learns to distrust every other tab
     on the form. */
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  expect(screen.queryByText(/arrive with the/i)).not.toBeInTheDocument();
});

/* ── The rail survived the variants removal ──────────────────────────────────
 *
 * Only the "Variants" link came out of it. The picture, the two remaining
 * links and the record metadata are a separate concern that happened to sit
 * next to it, and pulling one item out of a list is the kind of edit that
 * quietly takes the list with it.
 */

it("keeps the picture and the rest of the rail", async () => {
  (listTemplateImages as jest.Mock).mockResolvedValue([
    {
      id: "i1",
      owner_type: "template",
      owner_id: "t1",
      url: "/uploads/products/c0/full.png",
      url_256: "/uploads/products/c0/small.png",
      mime_type: "image/png",
      sequence: 0,
      is_main: true,
    },
  ]);
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  /* The picture and the two remaining links. Pulling one item out of a list is
     the kind of edit that quietly takes the list with it. */
  expect(await screen.findByRole("img", { name: /varnish/i })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /stock on hand/i })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /batches/i })).toBeInTheDocument();
});

it("no longer links to variants from it", () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  expect(
    screen.queryByRole("link", { name: /^variants$/i }),
  ).not.toBeInTheDocument();
});

it("does not report a variant count nobody can change", () => {
  render(<ProductTemplateForm mode="edit" template={TEMPLATE} />);

  /* It always read "1" — every template has exactly one variant whether or not
     anyone asked for variants — so it was a constant presented as information,
     about a concept the UI no longer has. */
  expect(screen.queryByText(/^variants$/i)).not.toBeInTheDocument();
});

// ── Units in one batch (NAP-211) ─────────────────────────────────────────────

it("asks how big a batch is only when the product is tracked by batches", () => {
  /* It is the question that choice raises, so it belongs beside it — asking
     anywhere else means coming back to the product after saving it. */
  render(<ProductTemplateForm mode="create" />);

  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));
  expect(screen.queryByLabelText(/units in one batch/i)).not.toBeInTheDocument();
});

it("offers it at creation, not only after the product is saved", () => {
  /* The first version only showed this on a saved product, which meant
     choosing By Batches and then being sent back to the form again. */
  render(<ProductTemplateForm mode="create" />);

  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));
  // Track Inventory starts ticked on a new product (2026-10-20).
  fireEvent.change(screen.getByLabelText(/track by/i), {
    target: { value: "lot" },
  });

  expect(screen.getByLabelText(/units in one batch/i)).toBeInTheDocument();
});

// ── Counted by default (Nii, 2026-10-20) ─────────────────────────────────────

it("starts a new product counted, by quantity", () => {
  render(<ProductTemplateForm mode="create" />);
  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));

  expect(screen.getByLabelText(/track inventory/i)).toBeChecked();
  expect(screen.getByLabelText(/track by/i)).toHaveValue("none");
  expect(screen.getByRole("option", { name: "By Quantity" })).toHaveProperty("selected", true);
});

it("keeps a saved product as it was saved", () => {
  /* The default is for new products only: an existing one left uncounted on
     purpose must not read as counted when it is opened. */
  render(
    <ProductTemplateForm mode="edit" template={{ ...TEMPLATE, is_storable: false } as ProductTemplate} />,
  );
  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));
  expect(screen.getByLabelText(/track inventory/i)).not.toBeChecked();
});

it("counts a new product again when it goes from Service back to goods", () => {
  render(<ProductTemplateForm mode="create" />);
  const type = screen.getByLabelText(/product type/i);
  fireEvent.change(type, { target: { value: "service" } });
  fireEvent.change(type, { target: { value: "consu" } });
  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));

  expect(screen.getByLabelText(/track inventory/i)).toBeChecked();
});
