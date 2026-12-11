import { useEffect, useRef, type RefObject } from "react";

/**
 * Close a dropdown when the person moves on: a press outside it, Escape, or
 * focus leaving it (tabbing away). Without this a hand-built picker stayed open
 * over the fields and filters below it until something was picked (partner
 * form, 2026-10-21).
 *
 * Escape is marked handled, so a modal around the dropdown stays open and only
 * the dropdown closes (CB-22).
 */
export function useDismiss(
  ref: RefObject<HTMLElement | null>,
  open: boolean,
  onDismiss: () => void,
) {
  const latest = useRef(onDismiss);
  useEffect(() => {
    latest.current = onDismiss;
  });

  useEffect(() => {
    if (!open) return;
    const outside = (target: EventTarget | null) =>
      ref.current !== null && target instanceof Node && !ref.current.contains(target);
    const onPress = (e: MouseEvent) => {
      if (outside(e.target)) latest.current();
    };
    const onFocus = (e: FocusEvent) => {
      if (outside(e.target)) latest.current();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      latest.current();
    };
    document.addEventListener("mousedown", onPress);
    document.addEventListener("focusin", onFocus);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPress);
      document.removeEventListener("focusin", onFocus);
      document.removeEventListener("keydown", onKey);
    };
  }, [ref, open]);
}
