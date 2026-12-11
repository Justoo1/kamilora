/* Unit categories are sections of the Units of Measure screen now. The old
   address is kept only so a bookmark still lands somewhere useful. */
const mockRedirect = jest.fn();
jest.mock("next/navigation", () => ({
  redirect: (...args: unknown[]) => mockRedirect(...args),
}));

import UoMCategoriesPage from "@/app/(dashboard)/products/config/uom-categories/page";

it("sends the old categories address to the units screen", () => {
  UoMCategoriesPage();
  expect(mockRedirect).toHaveBeenCalledWith("/products/config/uom");
});
