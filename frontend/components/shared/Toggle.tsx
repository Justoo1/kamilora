"use client";

/**
 * The settings switch.
 *
 * Lifted out of the Inventory Settings page when Storage Locations moved to
 * Warehouse Management — two screens needed the same control, and a copy of it
 * on each would have drifted the moment either was touched.
 *
 * A real `role="switch"` with `aria-checked` rather than a styled checkbox: a
 * screen reader announces "on"/"off" for a switch, which is what this is, and
 * "checked"/"unchecked" for a checkbox, which it is not.
 */
export function Toggle({
  checked,
  onChange,
  disabled,
  id,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  disabled?: boolean;
  id: string;
}) {
  return (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={[
        "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors",
        "focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-2",
        "disabled:cursor-not-allowed disabled:opacity-50",
        checked ? "bg-primary" : "bg-muted-foreground/30",
      ].join(" ")}
    >
      <span
        className={[
          "inline-block size-3.5 rounded-full bg-background transition-transform",
          checked ? "translate-x-[1.125rem]" : "translate-x-[0.185rem]",
        ].join(" ")}
      />
    </button>
  );
}
