import { render, screen, within } from "@/test-utils";
import { Breadcrumbs, PageHeader } from "@/components/erp";

/**
 * The breadcrumb trail is the way back — there is no back button — so every
 * part of it before the current screen has to go somewhere.
 */

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory/moves"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

it("links every part of the trail and marks the screen itself", () => {
  render(
    <Breadcrumbs
      trail={[
        { label: "Inventory", href: "/inventory" },
        { label: "Reporting", href: "/inventory/reports" },
      ]}
      current="Product Moves"
    />,
  );

  const trail = within(screen.getByRole("navigation", { name: "Breadcrumb" }));
  expect(trail.getByRole("link", { name: "Inventory" })).toHaveAttribute("href", "/inventory");
  expect(trail.getByRole("link", { name: "Reporting" })).toHaveAttribute("href", "/inventory/reports");
  // The screen you are on is not a link to itself.
  expect(trail.queryByRole("link", { name: "Product Moves" })).not.toBeInTheDocument();
  expect(trail.getByText("Product Moves")).toHaveAttribute("aria-current", "page");
});

it("keeps the page title as the heading inside the page header's trail", () => {
  render(
    <PageHeader
      crumbs={[
        { label: "Inventory", href: "/inventory" },
        { label: "Receipts", href: "/inventory/receipts" },
      ]}
      title="WH/IN/00001"
    />,
  );

  expect(screen.getByRole("heading", { level: 1, name: "WH/IN/00001" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  expect(screen.getByRole("link", { name: "Receipts" })).toHaveAttribute("href", "/inventory/receipts");
});
