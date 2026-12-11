"use client";

import { SidebarLayout } from "@/components/shared/SidebarLayout";
import { InventorySearch } from "./InventorySearch";

/**
 * Sidebar and global search for every Inventory screen.
 *
 * This used to make an exception for `/inventory/go`, a full-screen phone view
 * of receiving, picking, counting and looking up. It was removed: every one of
 * those four jobs already had a browser screen calling the same endpoints, so
 * it was a second surface for the same work — one more thing to keep in step,
 * and untested on a real device.
 */
export function InventoryChrome({ children }: { children: React.ReactNode }) {
  return (
    <SidebarLayout appId="inventory">
      {children}
      {/* Search, not the scanner (NAP-215).

          GlobalScan sat here behind SHOW_SCANNING and was never visible: it
          could only resolve an exact code, and there is no scanner hardware in
          the building. This does what it did — resolve a code by the scanner's
          own rules and route to the right screen — and also finds things by
          name, which is what an operator without a gun actually needs.

          Ungated, because typing is hardware everybody has. The camera stays
          behind the flag. */}
      <InventorySearch />
    </SidebarLayout>
  );
}
