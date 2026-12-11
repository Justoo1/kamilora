/**
 * The Inventory shell's two sidebar entries actually switch.
 *
 * Overview links to bare `/inventory`, Products to `/inventory?tab=products`.
 * Both land on this same route, so the component is never remounted — and the
 * tab was seeded into `useState` from the query, read once and then ignored.
 * Clicking either entry while already on the page changed the URL and nothing
 * else, which reads as a dead link.
 */
import { render, screen, fireEvent } from "@/test-utils";
import InventoryPage from "@/app/(dashboard)/inventory/page";

const replace = jest.fn();
let params = new URLSearchParams();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace }),
  usePathname: () => "/inventory",
  useSearchParams: () => params,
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

jest.mock("@/app/(dashboard)/inventory/components/InventoryOverview", () => ({
  __esModule: true,
  default: () => <div>OVERVIEW PANEL</div>,
  InventoryOverview: () => <div>OVERVIEW PANEL</div>,
}));

jest.mock("@/app/(dashboard)/products/components/ProductListContent", () => ({
  ProductListContent: () => <div>PRODUCTS PANEL</div>,
}));

beforeEach(() => {
  jest.clearAllMocks();
  params = new URLSearchParams();
});

it("opens on Overview when there is no tab in the URL", () => {
  render(<InventoryPage />);
  expect(screen.getByRole("tab", { name: /^overview$/i })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

it("follows the URL to Products on a fresh arrival", () => {
  params = new URLSearchParams("tab=products");
  render(<InventoryPage />);

  expect(screen.getByRole("tab", { name: /^products$/i })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

it("follows the URL when the sidebar changes it under a mounted page", () => {
  // This is the actual regression, and the reason the test above is not enough:
  // a first render reads the query either way. Both sidebar entries point at
  // this same route, so clicking one re-renders rather than remounts — and
  // seeded state ignored every change after the first.
  const { rerender } = render(<InventoryPage />);
  expect(screen.getByRole("tab", { name: /^overview$/i })).toHaveAttribute(
    "aria-selected",
    "true",
  );

  params = new URLSearchParams("tab=products");
  rerender(<InventoryPage />);

  expect(screen.getByRole("tab", { name: /^products$/i })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(screen.getByText("PRODUCTS PANEL")).toBeInTheDocument();
});

it("follows the URL back to Overview the same way", () => {
  params = new URLSearchParams("tab=products");
  const { rerender } = render(<InventoryPage />);

  params = new URLSearchParams();
  rerender(<InventoryPage />);

  expect(screen.getByRole("tab", { name: /^overview$/i })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(screen.getByText("OVERVIEW PANEL")).toBeInTheDocument();
});

it("sends Overview to the bare path, matching the sidebar's own link", () => {
  params = new URLSearchParams("tab=products");
  render(<InventoryPage />);

  fireEvent.click(screen.getByRole("tab", { name: /^overview$/i }));

  // Not `?tab=overview`: the sidebar's Overview entry points at the bare path
  // and is only highlighted when there is no query, so the two routes to the
  // same tab have to agree.
  expect(replace).toHaveBeenCalledWith("/inventory", { scroll: false });
});

it("sends Products to the query the sidebar uses", () => {
  render(<InventoryPage />);
  fireEvent.click(screen.getByRole("tab", { name: /^products$/i }));

  expect(replace).toHaveBeenCalledWith("/inventory?tab=products", {
    scroll: false,
  });
});
