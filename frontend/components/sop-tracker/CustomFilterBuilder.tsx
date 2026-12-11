"use client";

import { useState } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type {
  CustomFilterCondition,
  CustomFilterField,
  CustomFilterOperator,
  CustomFilterPayload,
} from "@/lib/sop-tracker";

type FieldType = "text" | "select" | "boolean" | "date";

interface FieldOption {
  value: CustomFilterField;
  label: string;
  type: FieldType;
}

const FIELD_OPTIONS: FieldOption[] = [
  { value: "name", label: "Name", type: "text" },
  { value: "type_id", label: "Document Type", type: "select" },
  { value: "owner_id", label: "Owner", type: "select" },
  { value: "review_status", label: "Review Status", type: "select" },
  { value: "active", label: "Active", type: "boolean" },
  { value: "created_at", label: "Created Date", type: "date" },
  { value: "effective_date", label: "Effective Date", type: "date" },
];

const OPERATOR_OPTIONS: Record<FieldType, { value: CustomFilterOperator; label: string }[]> = {
  text: [
    { value: "contains", label: "contains" },
    { value: "not_contains", label: "doesn't contain" },
    { value: "equals", label: "is" },
    { value: "not_equals", label: "is not" },
    { value: "is_empty", label: "is empty" },
    { value: "is_not_empty", label: "is not empty" },
  ],
  select: [
    { value: "equals", label: "is" },
    { value: "not_equals", label: "is not" },
    { value: "is_empty", label: "is empty" },
    { value: "is_not_empty", label: "is not empty" },
  ],
  boolean: [
    { value: "equals", label: "is" },
    { value: "not_equals", label: "is not" },
  ],
  date: [
    { value: "equals", label: "is" },
    { value: "not_equals", label: "is not" },
    { value: "before", label: "is before" },
    { value: "after", label: "is after" },
    { value: "is_empty", label: "is empty" },
    { value: "is_not_empty", label: "is not empty" },
  ],
};

const REVIEW_STATUS_OPTIONS = [
  { value: "current", label: "Current" },
  { value: "due_soon", label: "Due soon" },
  { value: "overdue", label: "Overdue" },
  { value: "no_review_date", label: "No review date" },
];

function fieldTypeOf(field: CustomFilterField): FieldType {
  return FIELD_OPTIONS.find((f) => f.value === field)?.type ?? "text";
}

function emptyCondition(): CustomFilterCondition {
  return { field: "name", operator: "contains", value: "" };
}

interface CustomFilterBuilderProps {
  value: CustomFilterPayload | null;
  onChange: (payload: CustomFilterPayload | null) => void;
  onClose: () => void;
  documentTypes: { id: string; name: string }[];
  users: { id: string; email: string; full_name?: string | null }[];
}

export function CustomFilterBuilder({
  value,
  onChange,
  onClose,
  documentTypes,
  users,
}: CustomFilterBuilderProps) {
  const [draft, setDraft] = useState<CustomFilterPayload>(
    () => value ?? { conditions: [], combinator: "and" },
  );

  function updateCondition(index: number, patch: Partial<CustomFilterCondition>) {
    setDraft((prev) => ({
      ...prev,
      conditions: prev.conditions.map((c, i) => (i === index ? { ...c, ...patch } : c)),
    }));
  }

  function setConditionField(index: number, field: CustomFilterField) {
    // Operator list depends on the field's type — reset to the first valid
    // operator whenever the field changes so the pair never mismatches.
    const type = fieldTypeOf(field);
    updateCondition(index, { field, operator: OPERATOR_OPTIONS[type][0].value, value: "" });
  }

  function addCondition() {
    setDraft((prev) => ({ ...prev, conditions: [...prev.conditions, emptyCondition()] }));
  }

  function removeCondition(index: number) {
    setDraft((prev) => ({ ...prev, conditions: prev.conditions.filter((_, i) => i !== index) }));
  }

  function apply() {
    onChange(draft.conditions.length > 0 ? draft : null);
    onClose();
  }

  function clear() {
    onChange(null);
    onClose();
  }

  return (
    <div className="border-b border-border bg-card/30 px-4 py-3 sm:px-6">
      <div className="flex items-center justify-between gap-3 mb-3">
        <div className="flex items-center gap-2 text-xs">
          <span className="font-medium text-foreground">Match</span>
          <div className="flex items-center rounded-md border border-border overflow-hidden h-7">
            {(["and", "or"] as const).map((c) => (
              <button
                key={c}
                onClick={() => setDraft((prev) => ({ ...prev, combinator: c }))}
                className={cn(
                  "px-2.5 h-full text-xs font-medium transition-colors",
                  draft.combinator === c
                    ? "bg-primary text-white"
                    : "text-muted-foreground hover:bg-muted",
                )}
              >
                {c === "and" ? "All conditions" : "Any condition"}
              </button>
            ))}
          </div>
        </div>
        <button
          onClick={onClose}
          className="text-muted-foreground hover:text-foreground"
          aria-label="Close filter panel"
        >
          <X className="size-4" />
        </button>
      </div>

      <div className="flex flex-col gap-2">
        {draft.conditions.map((condition, index) => {
          const type = fieldTypeOf(condition.field);
          const showValue = condition.operator !== "is_empty" && condition.operator !== "is_not_empty";
          return (
            <div key={index} className="flex items-center gap-2 flex-wrap">
              <select
                value={condition.field}
                onChange={(e) => setConditionField(index, e.target.value as CustomFilterField)}
                className="h-8 rounded-md border border-input bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              >
                {FIELD_OPTIONS.map((f) => (
                  <option key={f.value} value={f.value}>
                    {f.label}
                  </option>
                ))}
              </select>

              <select
                value={condition.operator}
                onChange={(e) =>
                  updateCondition(index, { operator: e.target.value as CustomFilterOperator })
                }
                className="h-8 rounded-md border border-input bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              >
                {OPERATOR_OPTIONS[type].map((op) => (
                  <option key={op.value} value={op.value}>
                    {op.label}
                  </option>
                ))}
              </select>

              {showValue && (
                <ConditionValueInput
                  field={condition.field}
                  type={type}
                  value={condition.value ?? ""}
                  onChange={(v) => updateCondition(index, { value: v })}
                  documentTypes={documentTypes}
                  users={users}
                />
              )}

              <button
                onClick={() => removeCondition(index)}
                className="text-muted-foreground hover:text-destructive"
                aria-label="Remove condition"
              >
                <Trash2 className="size-3.5" />
              </button>
            </div>
          );
        })}
      </div>

      <div className="mt-3 flex items-center justify-between">
        <button
          onClick={addCondition}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-primary hover:text-primary/80"
        >
          <Plus className="size-3.5" />
          Add condition
        </button>
        <div className="flex items-center gap-2">
          <button
            onClick={clear}
            className="rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Clear
          </button>
          <button
            onClick={apply}
            className="rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            Apply
          </button>
        </div>
      </div>
    </div>
  );
}

function ConditionValueInput({
  field,
  type,
  value,
  onChange,
  documentTypes,
  users,
}: {
  field: CustomFilterField;
  type: FieldType;
  value: string;
  onChange: (value: string) => void;
  documentTypes: { id: string; name: string }[];
  users: { id: string; email: string; full_name?: string | null }[];
}) {
  const inputClass =
    "h-8 rounded-md border border-input bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring";

  if (field === "type_id") {
    return (
      <select value={value} onChange={(e) => onChange(e.target.value)} className={inputClass}>
        <option value="">— Select —</option>
        {documentTypes.map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
      </select>
    );
  }

  if (field === "owner_id") {
    return (
      <select value={value} onChange={(e) => onChange(e.target.value)} className={inputClass}>
        <option value="">— Select —</option>
        {users.map((u) => (
          <option key={u.id} value={u.id}>
            {u.full_name || u.email}
          </option>
        ))}
      </select>
    );
  }

  if (field === "review_status") {
    return (
      <select value={value} onChange={(e) => onChange(e.target.value)} className={inputClass}>
        <option value="">— Select —</option>
        {REVIEW_STATUS_OPTIONS.map((s) => (
          <option key={s.value} value={s.value}>
            {s.label}
          </option>
        ))}
      </select>
    );
  }

  if (type === "boolean") {
    return (
      <select value={value} onChange={(e) => onChange(e.target.value)} className={inputClass}>
        <option value="true">Yes</option>
        <option value="false">No</option>
      </select>
    );
  }

  if (type === "date") {
    return (
      <input
        type="date"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={inputClass}
      />
    );
  }

  return (
    <input
      type="text"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder="Value"
      className={cn(inputClass, "w-40")}
    />
  );
}
