import { redirect } from "next/navigation";

/* Unit categories are sections of the Units of Measure screen now, each created
   with its base unit. This address stays so an old link or bookmark lands
   there rather than on a 404. */
export default function UoMCategoriesPage() {
  redirect("/products/config/uom");
}
