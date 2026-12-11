import { redirect } from "next/navigation";

/**
 * The app's root is the pipeline, which lives at /crm/opportunities so that
 * the opportunity pages beneath it light the same sidebar entry. The board
 * used to be served here, and "/crm" is a prefix of every CRM address, so the
 * sidebar lit My Pipeline beside whichever page was really open (QA round 1,
 * Q4). The launcher tile and old bookmarks still land here and move on.
 */
export default function CrmPage() {
  redirect("/crm/opportunities");
}
