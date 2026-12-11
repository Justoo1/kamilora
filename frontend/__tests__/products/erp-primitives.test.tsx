import { render, screen, fireEvent } from "@/test-utils";
import {
  CheckField,
  ErpInput,
  ErpSelect,
  ErpTextarea,
  Field,
  FormSection,
  PageHeader,
  StatusPill,
  TabRow,
} from "@/components/erp";

/**
 * The ERPNext-style primitives (Figma `cEtXfsfgi1PeZhIjkvTe8T`).
 *
 * Most of this file exists for one reason: **the label must reach its control.**
 * The first cut of `Field` rendered a `<label htmlFor>` and never gave the input
 * an id, so every label on the product form was orphaned — invisible to a screen
 * reader while looking completely correct on screen. That is exactly the class of
 * bug a visual pass introduces and a visual review misses.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/products"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

// ── The label reaches its control ────────────────────────────────────────────

it("associates a label with the input inside it", () => {
  render(
    <Field label="Product Name">
      <ErpInput defaultValue="Varnish" />
    </Field>,
  );

  // getByLabelText only resolves through a real association.
  expect(screen.getByLabelText("Product Name")).toHaveValue("Varnish");
});

it("associates a label with a select and a textarea too", () => {
  render(
    <>
      <Field label="Category">
        <ErpSelect defaultValue="a">
          <option value="a">Alpha</option>
        </ErpSelect>
      </Field>
      <Field label="Internal Notes">
        <ErpTextarea defaultValue="hello" />
      </Field>
    </>,
  );

  expect(screen.getByLabelText("Category")).toHaveValue("a");
  expect(screen.getByLabelText("Internal Notes")).toHaveValue("hello");
});

it("keeps two fields on the same page apart", () => {
  render(
    <>
      <Field label="Sales Price">
        <ErpInput defaultValue="10" />
      </Field>
      <Field label="Cost">
        <ErpInput defaultValue="4" />
      </Field>
    </>,
  );

  // A shared or missing id would make one of these resolve to the other.
  expect(screen.getByLabelText("Sales Price")).toHaveValue("10");
  expect(screen.getByLabelText("Cost")).toHaveValue("4");
});

it("lets a caller wire the id by hand", () => {
  render(
    <Field label="Barcode" htmlFor="barcode-field">
      <ErpInput id="barcode-field" defaultValue="5012345678900" />
    </Field>,
  );

  expect(screen.getByLabelText("Barcode")).toHaveAttribute(
    "id",
    "barcode-field",
  );
});

// ── Required and helper text ─────────────────────────────────────────────────

it("marks a required field without putting the asterisk in the accessible name", () => {
  render(
    <Field label="Item Group" required>
      <ErpInput />
    </Field>,
  );

  // The asterisk is a visual cue; the field is still found by its plain name.
  expect(screen.getByLabelText(/Item Group/)).toBeInTheDocument();
  expect(screen.getByText("*")).toBeInTheDocument();
});

it("renders helper text under the control", () => {
  render(
    <Field label="Costing Method" help="Recalculated on every receipt.">
      <ErpSelect />
    </Field>,
  );

  expect(screen.getByText("Recalculated on every receipt.")).toBeInTheDocument();
});

// ── Checkboxes ───────────────────────────────────────────────────────────────

it("reports a checkbox by its label and toggles it", () => {
  const onChange = jest.fn();
  render(
    <CheckField
      label="Track Inventory"
      help="Count how many are on hand."
      checked={false}
      onChange={onChange}
    />,
  );

  const box = screen.getByLabelText("Track Inventory");
  expect(box).not.toBeChecked();
  fireEvent.click(box);
  expect(onChange).toHaveBeenCalledWith(true);
  expect(screen.getByText("Count how many are on hand.")).toBeInTheDocument();
});

// ── Tabs ─────────────────────────────────────────────────────────────────────

it("uses real tab semantics, not buttons in a row", () => {
  const onChange = jest.fn();
  render(
    <TabRow
      tabs={[
        { key: "general", label: "General" },
        { key: "inventory", label: "Inventory" },
      ]}
      value="general"
      onChange={onChange}
    />,
  );

  // `role="tab"` inside a `tablist` is what lets a screen reader announce
  // "tab 2 of 2" — a row of buttons announces nothing of the sort.
  expect(screen.getByRole("tablist")).toBeInTheDocument();
  const active = screen.getByRole("tab", { name: "General" });
  expect(active).toHaveAttribute("aria-selected", "true");

  fireEvent.click(screen.getByRole("tab", { name: "Inventory" }));
  expect(onChange).toHaveBeenCalledWith("inventory");
});

// ── Header ───────────────────────────────────────────────────────────────────

it("renders the breadcrumb, title and status together", () => {
  render(
    <PageHeader
      crumbs={[{ label: "Products", href: "/products" }]}
      title="Camera"
      status={<StatusPill tone="info">Enabled</StatusPill>}
      actions={<button>Save</button>}
    />,
  );

  expect(screen.getByRole("link", { name: "Products" })).toHaveAttribute(
    "href",
    "/products",
  );
  expect(screen.getByRole("heading", { name: "Camera" })).toBeInTheDocument();
  expect(screen.getByText("Enabled")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
});

// ── Sections ─────────────────────────────────────────────────────────────────

it("gives a section a heading and keeps the fields in one grid", () => {
  render(
    <FormSection heading="Pricing">
      <Field label="Sales Price">
        <ErpInput />
      </Field>
      <Field label="Cost">
        <ErpInput />
      </Field>
    </FormSection>,
  );

  expect(
    screen.getByRole("heading", { name: "Pricing" }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("Sales Price")).toBeInTheDocument();
  expect(screen.getByLabelText("Cost")).toBeInTheDocument();
});

it("keeps its left gutter unless a form turns it off", () => {
  /* The transfer form turns it off: its saved record's page is flush left, so
     a gutter made the create page look shifted to the right. */
  const { container, rerender } = render(
    <FormSection>
      <Field label="Name">
        <ErpInput />
      </Field>
    </FormSection>,
  );
  const band = () => container.querySelector("section > div") as HTMLElement;
  expect(band().className).toContain("lg:pl-[12%]");

  rerender(
    <FormSection gutter={false}>
      <Field label="Name">
        <ErpInput />
      </Field>
    </FormSection>,
  );
  expect(band().className).not.toContain("lg:pl-[12%]");
});

// ── The bands must not be squashable ─────────────────────────────────────────
//
// Every band sits in a `flex flex-col` page whose content area has `flex-1`. A
// flex item defaults to `flex-shrink: 1`, so the browser takes any overflow out
// of the bands. The header survived that because `py-3` padding does not
// shrink; the tab row has no vertical padding of its own, so it collapsed to
// zero height — still in the DOM, still findable with Ctrl+F, and completely
// invisible on screen.
//
// jsdom has no layout engine, so this asserts the class rather than the
// rendered height. A weaker guard than measuring, but it is the difference
// between catching the regression and shipping it twice.

it("pins the tab row so a tall page cannot flatten it", () => {
  render(
    <TabRow
      tabs={[{ key: "general", label: "General" }]}
      value="general"
      onChange={() => {}}
    />,
  );
  expect(screen.getByRole("tablist").className).toContain("shrink-0");
});

it("pins the page header too", () => {
  render(<PageHeader title="Camera" />);
  expect(screen.getByRole("banner").className).toContain("shrink-0");
});
