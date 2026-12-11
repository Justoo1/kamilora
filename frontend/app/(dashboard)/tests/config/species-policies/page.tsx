import { redirect } from "next/navigation";

// The catalogues live on one Configuration page now; old links still land.
export default function Page() {
  redirect("/tests/config#species-policies");
}
