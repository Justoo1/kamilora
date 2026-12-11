// AI Assistant pages require authentication — skip static prerendering.
export const dynamic = "force-dynamic";

import { SidebarLayout } from "@/components/shared/SidebarLayout";

export default function AiAssistantLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // SidebarLayout provides the app nav, the "My Apps" launcher link, and the
  // mobile app bar — the chat page's own conversation list renders INSIDE it.
  return <SidebarLayout appId="ai-assistant">{children}</SidebarLayout>;
}
