import { redirect } from "next/navigation";

// Due dates are the "Needs attention" filter of the Test Systems list now.
export default function Page() {
  redirect("/tests/test-systems?scope=due");
}
