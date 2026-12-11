import { redirect } from "next/navigation";

export default function SupplyOrderingHome() {
  redirect("/supply/requests?view=board");
}
