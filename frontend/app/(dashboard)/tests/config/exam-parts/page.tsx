import { redirect } from "next/navigation";

// Exam Parts went with the old exam form (2026-10-09); old links land on Configuration.
export default function Page() {
  redirect("/tests/config");
}
