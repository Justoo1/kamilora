// All exams pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function ExamsLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="exams">{children}</SidebarLayout>;
}
