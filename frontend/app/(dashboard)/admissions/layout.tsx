// All admissions pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

/** Admissions is a section of the School app: its sidebar, its launcher card. */
export default function AdmissionsLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="school">{children}</SidebarLayout>;
}
