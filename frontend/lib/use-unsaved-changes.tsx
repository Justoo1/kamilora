"use client";

/**
 * The shared "dirty form" guard (QA common bug CB-22).
 *
 * While `dirty` is true:
 * - closing or reloading the tab gets the browser's own leave-page prompt;
 * - clicking any in-app link (sidebar, breadcrumb, a row link) is held and the
 *   user is asked "You have unsaved changes. Leave this page?" (Stay / Leave);
 * - Discard / Cancel / Escape handlers wrapped in `guard(...)` ask the same.
 *
 *   const { guard, dialog } = useUnsavedChanges(isDirty && !saving);
 *   <button onClick={() => guard(() => router.back())}>Discard</button>
 *   {dialog}
 *
 * Pass `false` the moment a save succeeds (before navigating away), or the
 * redirect to the saved record would itself be blocked.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";

// How many mounted forms hold unsaved changes right now, so the idle-timeout
// countdown (auth-context) can say the page has work that will be lost.
let dirtyForms = 0;

/** True while any form on the page holds unsaved changes. */
export function hasUnsavedChanges(): boolean {
  return dirtyForms > 0;
}

export function useUnsavedChanges(dirty: boolean) {
  const router = useRouter();
  const [pending, setPending] = useState<(() => void) | null>(null);
  const dirtyRef = useRef(dirty);

  useEffect(() => {
    if (!dirty) return;
    dirtyForms += 1;
    return () => {
      dirtyForms = Math.max(0, dirtyForms - 1);
    };
  }, [dirty]);

  useEffect(() => {
    dirtyRef.current = dirty;
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    // Capture phase, so the check runs before Next's <Link> handles the click.
    const onClick = (event: MouseEvent) => {
      if (!dirtyRef.current || event.defaultPrevented) return;
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const anchor = (event.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!anchor || anchor.target === "_blank" || anchor.hasAttribute("download")) return;
      const url = new URL(anchor.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      if (url.pathname === window.location.pathname && url.search === window.location.search) return;
      event.preventDefault();
      event.stopPropagation();
      setPending(() => () => router.push(url.pathname + url.search + url.hash));
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("click", onClick, true);
    };
  }, [dirty, router]);

  /** Run `action` now if nothing is unsaved, otherwise after the user confirms. */
  const guard = useCallback((action: () => void) => {
    if (!dirtyRef.current) {
      action();
      return;
    }
    setPending(() => action);
  }, []);

  const dialog = (
    <ConfirmDialog
      open={pending !== null}
      title="Unsaved changes"
      message="You have unsaved changes. Leave this page?"
      confirmLabel="Leave"
      cancelLabel="Stay"
      onCancel={() => setPending(null)}
      onConfirm={() => {
        const action = pending;
        setPending(null);
        dirtyRef.current = false;
        action?.();
      }}
    />
  );

  return { guard, dialog };
}
