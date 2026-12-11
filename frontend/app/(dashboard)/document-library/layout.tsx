export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function DocumentLibraryLayout({ children }: { children: React.ReactNode }) {
  return <SidebarLayout appId="document_library">{children}</SidebarLayout>;
}
