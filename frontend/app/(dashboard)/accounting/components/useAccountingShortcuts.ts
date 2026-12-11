"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

interface ShortcutHandlers {
  /** Open the search command palette (Ctrl/Cmd+K). */
  onSearch: () => void;
  /** Open the keyboard-shortcuts help overlay (Shift+?). */
  onHelp: () => void;
  /** Resolved chart-of-accounts id for the primary bank account, if known. */
  bankAccountId: string | null;
}

function isTypingTarget(el: Element | null): boolean {
  if (!el) return false;
  const tag = el.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    (el as HTMLElement).isContentEditable
  );
}

/**
 * Accounting-wide keyboard shortcuts. Uses `e.code` (physical key) so Alt
 * combinations stay reliable across layouts, and always calls preventDefault on
 * handled combos so they don't trigger browser access keys. Navigation
 * shortcuts are ignored while the user is typing in a form field; Ctrl/Cmd+K
 * works everywhere.
 */
export function useAccountingShortcuts({ onSearch, onHelp, bankAccountId }: ShortcutHandlers) {
  const router = useRouter();

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      // Search palette — available even while typing.
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.code === "KeyK") {
        e.preventDefault();
        onSearch();
        return;
      }

      if (isTypingTarget(document.activeElement)) return;

      // Help overlay — Shift+/ produces "?".
      if (e.key === "?" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        onHelp();
        return;
      }

      // Navigation — Alt+<key>, ignoring when Ctrl/Cmd is also held.
      if (!e.altKey || e.ctrlKey || e.metaKey) return;
      switch (e.code) {
        case "KeyB":
          e.preventDefault();
          router.push(
            bankAccountId
              ? `/accounting/chart-of-accounts/${bankAccountId}`
              : "/accounting/chart-of-accounts",
          );
          break;
        case "KeyA":
          e.preventDefault();
          router.push("/accounting/chart-of-accounts");
          break;
        case "KeyJ":
          e.preventDefault();
          router.push("/accounting/journal-entries");
          break;
        case "KeyI":
          e.preventDefault();
          router.push("/accounting/invoices");
          break;
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [router, onSearch, onHelp, bankAccountId]);
}
