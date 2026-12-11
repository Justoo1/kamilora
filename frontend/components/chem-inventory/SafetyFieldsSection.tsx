"use client";

/**
 * The 13 safety toggles, shared between the New Chemical form and the detail
 * page's always-editable draft — a plain checkbox grid, not a form kit, so it
 * carries no validation or submit logic of its own.
 */

import {
  SAFETY_FIELDS,
  SAFETY_FIELD_LABELS,
  type SafetyField,
  type SafetyFlags,
} from "@/lib/chem-inventory";

export function SafetyFieldsSection({
  values,
  onChange,
  disabled,
}: {
  values: SafetyFlags;
  onChange: (field: SafetyField, checked: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <section>
      <h2 className="text-sm font-semibold text-foreground mb-1">Safety Information</h2>
      <div className="border-b border-border mb-4" />
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {SAFETY_FIELDS.map((field) => (
          <label key={field} className="flex items-center gap-2 text-sm text-foreground">
            <input
              type="checkbox"
              checked={values[field]}
              onChange={(e) => onChange(field, e.target.checked)}
              disabled={disabled}
            />
            {SAFETY_FIELD_LABELS[field]}
          </label>
        ))}
      </div>
    </section>
  );
}
