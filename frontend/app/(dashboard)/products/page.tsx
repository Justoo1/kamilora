import { redirect } from "next/navigation";

// Products has no standalone landing — the catalogue lives in the Inventory
// dashboard's Products tab. Deep CRUD routes (/products/[id], /products/new, …)
// stay and render under the Inventory shell.
export default function ProductsIndexPage() {
  redirect("/inventory?tab=products");
}
