"use client";

/**
 * A student's discounts and scholarships: a percent or a fixed amount, off
 * one fee item or the whole bill, for one academic year or until removed.
 * They apply when a bill is made; changing one changes later bills only.
 * Fees Managers (`discount`) add, change and remove them; everyone who can
 * read fees sees them.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  ErpSelect,
  Field,
  GhostButton,
  ListTable,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  DISCOUNT_KIND_LABELS,
  FEE_LIMITS,
  createDiscount,
  deleteDiscount,
  describeDiscount,
  listItems,
  moneyText,
  updateDiscount,
  type Discount,
  type DiscountKind,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

export function StudentDiscounts({
  studentId,
  discounts,
  currency,
  onChanged,
}: {
  studentId: string;
  discounts: Discount[];
  currency: string;
  onChanged: () => void;
}) {
  const canDiscount = useAppPermissions("fees").has("discount");
  const [editing, setEditing] = useState<Discount | null>(null);
  const [open, setOpen] = useState(false);
  const [toDelete, setToDelete] = useState<Discount | null>(null);

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteDiscount(id),
    onSuccess: () => {
      setToDelete(null);
      toast("Deleted");
      onChanged();
    },
  });

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">Discounts</h2>
          <p className="text-[13px] text-muted-foreground">
            Applied when a bill is made. Percents on the same item add up (at most 100%).
          </p>
        </div>
        {canDiscount && (
          <GhostButton
            onClick={() => {
              setEditing(null);
              setOpen(true);
            }}
          >
            Add discount
          </GhostButton>
        )}
      </div>
      <div className="overflow-x-auto rounded-lg border border-border">
        <ListTable
          minWidth="min-w-[640px]"
          head={
            <>
              <Th>Name</Th>
              <Th>Discount</Th>
              <Th>Year</Th>
              <Th>Status</Th>
              {canDiscount && <Th className="w-0"><span className="sr-only">Actions</span></Th>}
            </>
          }
        >
          {discounts.map((d) => (
            <Tr key={d.id}>
              <Td className="max-w-[14rem] truncate font-medium" title={d.name}>{d.name}</Td>
              <Td className="whitespace-nowrap">{describeDiscount(d, currency)}</Td>
              <Td className="whitespace-nowrap">
                {d.academic_year ? d.academic_year.name : <span className="text-muted-foreground">Until removed</span>}
              </Td>
              <Td>
                {d.is_active ? (
                  <StatusPill tone="good">Active</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Inactive</StatusPill>
                )}
              </Td>
              {canDiscount && (
                <Td>
                  <div className="flex items-center justify-end gap-1">
                    <button
                      type="button"
                      aria-label={`Edit ${d.name}`}
                      title="Edit"
                      onClick={() => {
                        setEditing(d);
                        setOpen(true);
                      }}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label={`Remove ${d.name}`}
                      title="Remove"
                      onClick={() => {
                        deleteMutation.reset();
                        setToDelete(d);
                      }}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                </Td>
              )}
            </Tr>
          ))}
          {discounts.length === 0 && (
            <Tr>
              <Td colSpan={canDiscount ? 5 : 4} align="center">
                <span className="text-muted-foreground">No discounts.</span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </div>

      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title={editing ? `Edit ${editing.name}` : "Add discount"}
        maxWidth="max-w-lg"
      >
        {open && (
          <DiscountFields
            studentId={studentId}
            discount={editing}
            currency={currency}
            onClose={() => setOpen(false)}
            onSaved={() => {
              setOpen(false);
              onChanged();
            }}
          />
        )}
      </Modal>
      <ConfirmDialog
        open={toDelete !== null}
        title={`Remove ${toDelete?.name ?? "discount"}?`}
        message="Bills already made keep the discount; later bills won't have it. To pause it instead, mark it inactive."
        confirmLabel="Remove"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
    </section>
  );
}

function DiscountFields({
  studentId,
  discount,
  currency,
  onClose,
  onSaved,
}: {
  studentId: string;
  discount: Discount | null;
  currency: string;
  onClose: () => void;
  onSaved: () => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(discount?.name ?? "");
  const [kind, setKind] = useState<DiscountKind>(discount?.kind ?? "percent");
  const [value, setValue] = useState(discount ? discount.value.toFixed(2) : "");
  const [itemId, setItemId] = useState(discount?.fee_item?.id ?? "");
  const [yearId, setYearId] = useState(discount?.academic_year?.id ?? "");
  const [isActive, setIsActive] = useState(discount?.is_active ?? true);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: items } = useQuery({
    queryKey: queryKeys.fees.items({ includeInactive: true }),
    queryFn: () => listItems({ includeInactive: true }),
  });
  const itemOptions = useMemo(
    () => [
      { value: "", label: "The whole bill" },
      ...(items ?? [])
        .filter((i) => i.is_active || i.id === itemId)
        .map((i) => ({ value: i.id, label: i.name })),
    ],
    [items, itemId],
  );
  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const yearOptions = useMemo(
    () => [
      { value: "", label: "Every year, until removed" },
      ...(years ?? []).map((y) => ({
        value: y.id,
        label: `${y.name}${y.is_current ? " (current)" : ""}`,
      })),
    ],
    [years],
  );

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        kind,
        value: moneyText(value) ?? "",
        fee_item_id: itemId || null,
        academic_year_id: yearId || null,
        is_active: isActive,
      };
      return discount
        ? updateDiscount(discount.id, body)
        : createDiscount({ ...body, student_id: studentId });
    },
    onSuccess: () => {
      toast("Saved");
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.students.all() });
      onSaved();
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the discount."));
    },
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const next: FieldErrors = {};
    if (!name.trim()) next.name = "Name is required.";
    const v = moneyText(value);
    if (!v) next.value = "Value is required.";
    else if (Number(v) <= 0) next.value = "Value must be more than 0.";
    else if (kind === "percent" && Number(v) > 100) next.value = "A percent discount can be at most 100.";
    else if (Number(v) > FEE_LIMITS.maxMoney) next.value = "Value is too large.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length) return;
    mutation.mutate();
  };

  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  return (
    <form onSubmit={submit} className="space-y-4">
      {formError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {formError}
        </div>
      )}
      <Field label="Name" required help='For example "Staff child" or "Scholarship".'>
        <ErpInput
          value={name}
          maxLength={FEE_LIMITS.discountName}
          autoFocus
          onChange={(e) => {
            setName(e.target.value);
            change("name");
          }}
        />
        <FieldError message={errors.name} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Kind" required>
          <ErpSelect
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as DiscountKind);
              change("kind");
              change("value");
            }}
          >
            {(Object.keys(DISCOUNT_KIND_LABELS) as DiscountKind[]).map((k) => (
              <option key={k} value={k}>
                {DISCOUNT_KIND_LABELS[k]}
              </option>
            ))}
          </ErpSelect>
          <FieldError message={errors.kind} />
        </Field>
        <Field label={kind === "percent" ? "Percent off" : `Amount off (${currency})`} required>
          <ErpInput
            inputMode="decimal"
            className="tabular-nums"
            value={value}
            placeholder={kind === "percent" ? "25" : "0.00"}
            onChange={(e) => {
              setValue(sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }));
              change("value");
            }}
          />
          <FieldError message={errors.value} />
        </Field>
      </div>
      <Field
        label="Off"
        htmlFor="discount-item"
        help="A fixed amount off the whole bill comes off its lines in order; a bill never goes below zero."
      >
        <SearchableSelect
          id="discount-item"
          value={itemId}
          onChange={(v) => {
            setItemId(v);
            change("fee_item_id");
          }}
          options={itemOptions}
          placeholder="The whole bill"
          searchPlaceholder="Search items…"
        />
        <FieldError message={errors.fee_item_id} />
      </Field>
      <Field label="Academic year" htmlFor="discount-year">
        <SearchableSelect
          id="discount-year"
          value={yearId}
          onChange={(v) => {
            setYearId(v);
            change("academic_year_id");
          }}
          options={yearOptions}
          placeholder="Every year, until removed"
          searchPlaceholder="Search years…"
        />
        <FieldError message={errors.academic_year_id} />
      </Field>
      <CheckField
        label="Active"
        help="An inactive discount is kept but not applied to new bills."
        checked={isActive}
        onChange={(v) => {
          setIsActive(v);
          change("is_active");
        }}
      />
      <div className="flex justify-end gap-2 pt-1">
        <GhostButton onClick={onClose}>Cancel</GhostButton>
        <PrimaryButton type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? "Saving…" : discount ? "Save changes" : "Add discount"}
        </PrimaryButton>
      </div>
    </form>
  );
}
