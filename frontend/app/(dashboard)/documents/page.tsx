import { redirect } from "next/navigation";

// Odoo's app opens on its first menu, "upload template".
export default function DocumentManagementHome() {
  redirect("/documents/templates");
}
