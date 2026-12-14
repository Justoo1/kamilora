"use client";

/**
 * A set of monthly PAYE bands (`/payroll/tax-bands/new`, `/payroll/tax-bands/[id]`):
 * a name, the date it takes effect, and the bands in order — each the next
 * slice of monthly taxable income at a rate, the last one open-ended (the
 * rest of the income). The table shows where each band starts and ends as
 * you type, and a worked example. `configure` edits; a set pay runs were
 * computed with can be edited (a correction) but not deleted.
 */

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { ErpInput, ErpTextarea, Field, FormSection, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import {
  BAND_SET_RES_MODEL,
  PAYROLL_APP,
  PAY_LIMITS,
  bandProblems,
  bandRanges,
  createBandSet,
  decimalText,
  deleteBandSet,
  formatMoney,
  getBandSet,
  payeOn,
  refreshChatter,
  updateBandSet,
  type BandInput,
  type BandSet,
} from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

interface FormState {
  name: string;
  effective_from: string;
  notes: string;
  bands: { key: string; width: string; rate: string }[];
}

let seq = 0;
const key = () => `band-${++seq}`;

function fromSet(s: BandSet | null): FormState {
  if (!s) {
    return {
      name: "",
      effective_from: "",
      notes: "",
      bands: [
        { key: key(), width: "", rate: "0.00" },
        { key: key(), width: "", rate: "" },
      ],
    };
  }
  return {
    name: s.name,
    effective_from: s.effective_from,
    notes: s.notes ?? "",
    bands: s.bands.map((b) => ({ key: key(), width: decimalText(b.width), rate: decimalText(b.rate) })),
  };
}

function BandSetInner() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.payroll.bandSets.detail(id ?? "new"),
    queryFn: () => getBandSet(id as string),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  if (!id) return <BandSetFields key="new" initial={null} />;
  if (isNotFound(error)) {
    return <RecordNotFound listHref="/payroll/tax-bands" listLabel="Tax bands" what="tax band set" />;
  }
  if (error && !data) {
    return (
      <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the tax bands.")}
      </div>
    );
  }
  if (isLoading || !data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <BandSetFields key={data.id} initial={data} />;
}

function BandSetFields({ initial }: { initial: BandSet | null }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const readOnly = !useAppPermissions(PAYROLL_APP).has("configure");
  const isNew = initial === null;

  const [saved, setSaved] = useState(initial);
  const [baseline, setBaseline] = useState(() => fromSet(initial));
  const [form, setForm] = useState(baseline);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [example, setExample] = useState("3000.00");

  const strip = (f: FormState) => JSON.stringify({ ...f, bands: f.bands.map(({ width, rate }) => ({ width, rate })) });
  const dirty = strip(form) !== strip(baseline);
  const bands: BandInput[] = form.bands.map((b, i) => ({
    width: i === form.bands.length - 1 ? null : b.width.trim() || null,
    rate: b.rate.trim(),
  }));
  const ranges = bandRanges(form.bands.map((b) => b.width));
  const problems = bandProblems(bands);
  const exampleTax =
    Object.keys(problems).length === 0 && example.trim()
      ? payeOn(
          Number(example),
          bands.map((b) => ({ width: b.width === null ? null : Number(b.width), rate: Number(b.rate) })),
        )
      : null;

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        name: form.name.trim(),
        effective_from: form.effective_from,
        notes: form.notes.trim() || null,
        bands,
      };
      return isNew ? createBandSet(body) : updateBandSet(saved!.id, body);
    },
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      queryClient.setQueryData(queryKeys.payroll.bandSets.detail(next.id), next);
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.bandSets.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.runs.all() });
      const fresh = fromSet(next);
      setBaseline(fresh);
      setForm(fresh);
      setSaved(next);
      if (isNew) {
        toast("Tax bands created");
        router.replace(`/payroll/tax-bands/${next.id}`);
        return;
      }
      toast("Saved");
      refreshChatter(BAND_SET_RES_MODEL, next.id);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the tax bands."));
    },
  });

  const remove = useMutation({
    mutationFn: () => deleteBandSet(saved!.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.bandSets.all() });
      toast("Tax bands deleted");
      router.push("/payroll/tax-bands");
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const setBand = (index: number, patch: Partial<{ width: string; rate: string }>) => {
    setForm((f) => ({ ...f, bands: f.bands.map((b, i) => (i === index ? { ...b, ...patch } : b)) }));
    setErrors((e) => {
      let next = clearField(e, "bands");
      for (const k of Object.keys(patch)) next = clearField(next, `bands.${index}.${k}`);
      return next;
    });
  };
  // Adding or removing a band moves which one is last: drop the band errors
  // and let the next save re-check.
  const clearBandErrors = () =>
    setErrors((e) => Object.fromEntries(Object.entries(e).filter(([k]) => !k.startsWith("bands"))));
  const addBand = () => {
    setForm((f) => ({ ...f, bands: [...f.bands, { key: key(), width: "", rate: "" }] }));
    clearBandErrors();
  };
  const removeBand = (index: number) => {
    setForm((f) => ({ ...f, bands: f.bands.filter((_, i) => i !== index) }));
    clearBandErrors();
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly) return;
    const next: FieldErrors = { ...problems };
    if (!form.name.trim()) next.name = "Name is required.";
    if (!form.effective_from) next.effective_from = "Effective from is required.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Employees", href: "/hr" },
          { label: "Tax bands", href: "/payroll/tax-bands" },
        ]}
        title={isNew ? "New tax band set" : saved!.name}
        actions={
          !readOnly ? (
            <div className="flex flex-wrap items-center gap-2">
              {!isNew && (
                <GhostButton
                  onClick={() => setDeleteOpen(true)}
                  disabled={saved!.runs > 0}
                  title={saved!.runs > 0 ? "Pay runs were computed with these bands, so they can't be deleted" : undefined}
                >
                  Delete
                </GhostButton>
              )}
              <GhostButton
                onClick={
                  isNew
                    ? () => guard(() => router.push("/payroll/tax-bands"))
                    : () =>
                        guard(() => {
                          setForm(baseline);
                          setErrors({});
                          setFormError(null);
                        })
                }
                disabled={!isNew && !dirty}
                title={!isNew && !dirty ? "Nothing has changed yet" : undefined}
              >
                {isNew ? "Cancel" : "Discard"}
              </GhostButton>
              <PrimaryButton
                type="submit"
                disabled={mutation.isPending || (!isNew && !dirty)}
                title={!isNew && !dirty ? "Nothing has changed yet" : undefined}
              >
                {mutation.isPending ? "Saving…" : isNew ? "Create" : "Save changes"}
              </PrimaryButton>
            </div>
          ) : undefined
        }
      />
      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div role="alert" className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}
        {!isNew && saved!.runs > 0 && (
          <p className="mx-6 mt-6 text-sm text-muted-foreground">
            {saved!.runs} pay run{saved!.runs === 1 ? " was" : "s were"} computed with these bands. A change
            applies to draft runs when they are computed again; posted payslips keep their figures.
          </p>
        )}
        <FormSection heading="Band set" columns={2}>
          <Field label="Name" required>
            <ErpInput
              maxLength={PAY_LIMITS.bandSetName}
              value={form.name}
              disabled={readOnly}
              onChange={(e) => {
                setForm((f) => ({ ...f, name: e.target.value }));
                setErrors((x) => clearField(x, "name"));
              }}
            />
            <FieldError message={errors.name} />
          </Field>
          <Field label="Effective from" required help="Runs for this month and later use these bands.">
            <ErpInput
              type="date"
              value={form.effective_from}
              disabled={readOnly}
              onChange={(e) => {
                setForm((f) => ({ ...f, effective_from: e.target.value }));
                setErrors((x) => clearField(x, "effective_from"));
              }}
            />
            <FieldError message={errors.effective_from} />
          </Field>
          <Field label="Notes" className="md:col-span-2">
            <ErpTextarea
              rows={2}
              maxLength={PAY_LIMITS.notes}
              value={form.notes}
              disabled={readOnly}
              onChange={(e) => {
                setForm((f) => ({ ...f, notes: e.target.value }));
                setErrors((x) => clearField(x, "notes"));
              }}
            />
            <FieldError message={errors.notes} />
          </Field>
        </FormSection>
        <FormSection heading="Monthly bands" columns={1}>
          <p className="text-[13px] text-muted-foreground">
            Each band is the next slice of monthly taxable income. The last band covers the rest of the income
            and has no amount.
          </p>
          <FieldError message={errors.bands} />
          <table className="w-full max-w-3xl text-sm">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="py-1 pr-2 font-medium">#</th>
                <th className="py-1 pr-2 font-medium">Income in band</th>
                <th className="py-1 pr-2 font-medium">Rate (%)</th>
                <th className="py-1 pr-2 font-medium">From</th>
                <th className="py-1 pr-2 font-medium">To</th>
                <th className="py-1">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {form.bands.map((b, i) => {
                const last = i === form.bands.length - 1;
                const range = ranges[i];
                return (
                  <tr key={b.key} className="align-top" data-testid={`band-${i}`}>
                    <td className="py-1 pr-2 pt-2.5 tabular-nums text-muted-foreground">{i + 1}</td>
                    <td className="w-44 py-1 pr-2">
                      {last ? (
                        <p className="pt-2 text-muted-foreground">The rest</p>
                      ) : (
                        <ErpInput
                          aria-label={`Band ${i + 1} income`}
                          inputMode="decimal"
                          value={b.width}
                          disabled={readOnly}
                          onChange={(e) => setBand(i, { width: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) })}
                        />
                      )}
                      <FieldError message={errors[`bands.${i}.width`]} />
                    </td>
                    <td className="w-32 py-1 pr-2">
                      <ErpInput
                        aria-label={`Band ${i + 1} rate`}
                        inputMode="decimal"
                        value={b.rate}
                        disabled={readOnly}
                        onChange={(e) => setBand(i, { rate: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) })}
                      />
                      <FieldError message={errors[`bands.${i}.rate`]} />
                    </td>
                    <td className="py-1 pr-2 pt-2.5 tabular-nums text-muted-foreground">
                      {range.lower === null ? "—" : formatMoney(range.lower)}
                    </td>
                    <td className="py-1 pr-2 pt-2.5 tabular-nums text-muted-foreground">
                      {last ? "and above" : range.upper === null ? "—" : formatMoney(range.upper)}
                    </td>
                    <td className="py-1 pt-2">
                      {!readOnly && form.bands.length > 1 && (
                        <button
                          type="button"
                          aria-label={`Remove band ${i + 1}`}
                          onClick={() => removeBand(i)}
                          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                        >
                          <Trash2 className="size-4" aria-hidden="true" />
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!readOnly && (
            <div>
              <GhostButton onClick={addBand} disabled={form.bands.length >= PAY_LIMITS.bands}>
                <Plus className="size-3.5" aria-hidden="true" />
                Add band
              </GhostButton>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            <span>PAYE on a monthly taxable income of</span>
            <ErpInput
              aria-label="Example taxable income"
              inputMode="decimal"
              className="w-32"
              value={example}
              onChange={(e) => setExample(sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }))}
            />
            <span>
              is{" "}
              <span className="font-medium text-foreground">
                {exampleTax === null ? "—" : formatMoney(exampleTax)}
              </span>
              .
            </span>
          </div>
        </FormSection>
        {!isNew && (
          <div className="border-t border-border px-6 py-5">
            <Chatter resModel={BAND_SET_RES_MODEL} resId={saved!.id} />
          </div>
        )}
      </div>
      {!isNew && (
        <ConfirmDialog
          open={deleteOpen}
          title={`Delete ${saved!.name}?`}
          message="These tax bands are removed for good."
          confirmLabel="Delete permanently"
          destructive
          pending={remove.isPending}
          error={remove.error ?? undefined}
          onConfirm={() => remove.mutate()}
          onCancel={() => {
            remove.reset();
            setDeleteOpen(false);
          }}
        />
      )}
      {dialog}
    </form>
  );
}

export function BandSetForm() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <BandSetInner />
    </PermissionGate>
  );
}
