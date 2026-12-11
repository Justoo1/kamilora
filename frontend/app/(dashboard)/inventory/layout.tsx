export const dynamic = "force-dynamic";

import { InventoryChrome } from "./components/InventoryChrome";

export default function InventoryLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return <InventoryChrome>{children}</InventoryChrome>;
}
