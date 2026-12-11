"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import {
  createAuditType,
  createInLifeAuditType,
  getAuditType,
  getInLifeAuditType,
  updateAuditType,
  updateInLifeAuditType,
  QADM_LIMITS,
  AUDIT_TYPE_PAGER_SCOPE,
  IN_LIFE_AUDIT_TYPE_PAGER_SCOPE,
  type AuditTypeResponse,
  type InLifeAuditTypeResponse,
} from "@/lib/qadm";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { QadmDetailHeader } from "./QadmDetailHeader";

/**
 * Create and edit for both audit catalogs (Audit Types, In-Life Audit Types)
 * — one form so both apply the same rules: code = letters/digits/_/- only
 * (stored lower-case), sequence ≥ 0, names unique ignoring case and spacing,
 * every API error under its field (QADM-BUG-10/14/15, CB-06/10/12/13/18).
 */
type Kind = "audit" | "inLife";
type Row = AuditTypeResponse | InLifeAuditTypeResponse;

const CODE_RE = /^[A-Za-z0-9_-]+$/;

const KIND = {
  audit: {
    noun: "Audit Type",
    list: "Audit Types",
    listHref: "/qadm/audits/audit-types",
    pagerScope: AUDIT_TYPE_PAGER_SCOPE,
    codePlaceholder: "e.g. internal_review",
    namePlaceholder: "e.g. Internal Review",
  },
  inLife: {
    noun: "In-Life Audit Type",
    list: "In-Life Audit Types",
    listHref: "/qadm/audits/in-life-audit-types",
    pagerScope: IN_LIFE_AUDIT_TYPE_PAGER_SCOPE,
    codePlaceholder: "e.g. equipment_calibration",
    namePlaceholder: "e.g. Equipment Calibration",
  },
} as const;

function Field({
  label,
  htmlFor,
  required,
  error,
  hint,
  children,
}: {
  label: string;
  htmlFor: string;
  required?: boolean;
  error?: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={htmlFor} className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
      {hint && !error && <p className="text-[11px] text-muted-foreground">{hint}</p>}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}

const inputClass =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary h-9";

function validate(values: { code: string; name: string; sequence: string }): FieldErrors {
  const errors: FieldErrors = {};
  const code = values.code.trim();
  if (!code) errors.code = "Code is required.";
  else if (!CODE_RE.test(code))
    errors.code = "Code can only contain letters, digits, underscores and hyphens.";
  if (!values.name.trim()) errors.name = "Name is required.";
  if (values.sequence.trim() === "") errors.sequence = "Sequence is required.";
  else if (!/^-?\d+$/.test(values.sequence.trim())) errors.sequence = "Sequence must be a whole number.";
  else if (Number(values.sequence) < 0) errors.sequence = "Sequence can't be negative.";
  else if (Number(values.sequence) > QADM_LIMITS.maxSequence)
    errors.sequence = `Sequence must be ${QADM_LIMITS.maxSequence} or less.`;
  return errors;
}

export function AuditCatalogDetail({ kind, id }: { kind: Kind; id: string }) {
  const k = KIND[kind];
  const { data, isLoading, error } = useQuery({
    queryKey:
      kind === "audit"
        ? queryKeys.qadm.auditTypes.detail(id)
        : queryKeys.qadm.inLifeAuditTypes.detail(id),
    queryFn: () => (kind === "audit" ? getAuditType(id) : getInLifeAuditType(id)),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  if (isNotFound(error)) {
    return <RecordNotFound listHref={k.listHref} listLabel={k.list} what={k.noun.toLowerCase()} />;
  }
  if (isLoading || !data) {
    return <p className="p-6 text-sm text-muted-foreground">Loading {k.noun.toLowerCase()}…</p>;
  }
  return <AuditCatalogEditor key={`${data.id}-${JSON.stringify(data)}`} kind={kind} row={data} />;
}

export function AuditCatalogEditor({ kind, row }: { kind: Kind; row?: Row }) {
  const router = useRouter();
  const qc = useQueryClient();
  const k = KIND[kind];
  const isEdit = !!row;

  const initial = {
    code: row?.code ?? "",
    name: row?.name ?? "",
    sequence: String(row?.sequence ?? 0),
    description: row?.description ?? "",
    isInLife: row && "is_in_life" in row ? row.is_in_life : false,
  };
  const [code, setCode] = useState(initial.code);
  const [name, setName] = useState(initial.name);
  const [sequence, setSequence] = useState(initial.sequence);
  const [description, setDescription] = useState(initial.description);
  const [isInLife, setIsInLife] = useState(initial.isInLife);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmToggle, setConfirmToggle] = useState(false);

  const dirty =
    code !== initial.code ||
    name !== initial.name ||
    sequence !== initial.sequence ||
    description !== initial.description ||
    isInLife !== initial.isInLife;

  const invalidateKey =
    kind === "audit" ? queryKeys.qadm.auditTypes.all() : queryKeys.qadm.inLifeAuditTypes.all();

  const save = useMutation({
    mutationFn: async () => {
      const payload = {
        code: code.trim(),
        name: name.trim(),
        sequence: Number(sequence),
        description: description.trim() || null,
      };
      if (kind === "audit") {
        const body = { ...payload, is_in_life: isInLife };
        return row ? updateAuditType(row.id, body) : createAuditType(body);
      }
      return row ? updateInLifeAuditType(row.id, payload) : createInLifeAuditType(payload);
    },
    onSuccess: (saved) => {
      setFieldErrors({});
      setFormError(null);
      void qc.invalidateQueries({ queryKey: invalidateKey });
      toast("Saved");
      if (!isEdit) router.push(`${k.listHref}/${saved.id}`);
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const toggleActive = useMutation({
    mutationFn: () => {
      const body = { is_active: !row!.is_active };
      return kind === "audit" ? updateAuditType(row!.id, body) : updateInLifeAuditType(row!.id, body);
    },
    onSuccess: (saved) => {
      setConfirmToggle(false);
      void qc.invalidateQueries({ queryKey: invalidateKey });
      toast(saved.is_active ? "Activated" : "Deactivated");
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !save.isSuccess);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errors = validate({ code, name, sequence });
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    save.mutate();
  }

  const change =
    (setter: (v: string) => void, field: string) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      setter(e.target.value);
      setFieldErrors((er) => clearField(er, field));
    };

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full" noValidate>
      <QadmDetailHeader
        pager={
          isEdit && (
            <RecordPager scope={k.pagerScope} id={row!.id} hrefFor={(rid) => `${k.listHref}/${rid}`} />
          )
        }
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Configuration" },
          { label: k.list, href: k.listHref },
        ]}
        title={isEdit ? row!.name : `New ${k.noun}`}
        badges={
          isEdit && !row!.is_active ? (
            <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
              Inactive
            </span>
          ) : undefined
        }
        actions={
          <>
            {isEdit && (
              <button
                type="button"
                onClick={() => setConfirmToggle(true)}
                className={cn(
                  "rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors",
                  row!.is_active
                    ? "border-destructive/40 text-destructive hover:bg-destructive/5"
                    : "border-border text-foreground hover:bg-muted/50",
                )}
              >
                {row!.is_active ? "Deactivate" : "Activate"}
              </button>
            )}
            <button
              type="button"
              onClick={() => guard(() => (isEdit ? router.push(k.listHref) : router.back()))}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              {isEdit ? "Back" : "Cancel"}
            </button>
            <button
              type="submit"
              disabled={save.isPending || (isEdit && !dirty)}
              title={isEdit && !dirty ? "Nothing to save — no changes yet." : undefined}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 transition-colors"
            >
              {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </>
        }
      />

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {formError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card">
          <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
            <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              {k.noun}
            </h2>
          </div>
          <div className="px-4 py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field
              label="Code"
              htmlFor="catalog-code"
              required
              error={fieldErrors.code}
              hint={
                isEdit
                  ? "Letters, digits, _ and - only. Can only be changed while no audit uses it."
                  : "Letters, digits, _ and - only; stored lower-case."
              }
            >
              <input
                id="catalog-code"
                type="text"
                value={code}
                maxLength={QADM_LIMITS.code}
                onChange={change(setCode, "code")}
                placeholder={k.codePlaceholder}
                className={inputClass}
              />
            </Field>

            <Field label="Name" htmlFor="catalog-name" required error={fieldErrors.name}>
              <input
                id="catalog-name"
                type="text"
                value={name}
                maxLength={QADM_LIMITS.catalogName}
                onChange={change(setName, "name")}
                placeholder={k.namePlaceholder}
                className={inputClass}
              />
            </Field>

            <Field
              label="Sequence"
              htmlFor="catalog-sequence"
              required
              error={fieldErrors.sequence}
              hint="Display order — lowest first."
            >
              <input
                id="catalog-sequence"
                type="number"
                inputMode="numeric"
                min={0}
                max={QADM_LIMITS.maxSequence}
                step={1}
                value={sequence}
                onChange={change(setSequence, "sequence")}
                className={inputClass}
              />
            </Field>

            {kind === "audit" && (
              <Field label="In-Life Audit" htmlFor="catalog-in-life">
                <label className="flex items-center gap-1.5 text-sm text-foreground h-9">
                  <input
                    id="catalog-in-life"
                    type="checkbox"
                    checked={isInLife}
                    onChange={(e) => setIsInLife(e.target.checked)}
                  />
                  Scopes to a Room instead of a Study
                </label>
              </Field>
            )}

            <div className="sm:col-span-2">
              <Field
                label="Description"
                htmlFor="catalog-description"
                error={fieldErrors.description}
              >
                <textarea
                  id="catalog-description"
                  value={description}
                  maxLength={QADM_LIMITS.reason}
                  onChange={change(setDescription, "description")}
                  rows={3}
                  placeholder="What this type covers…"
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary w-full"
                />
              </Field>
            </div>
          </div>
        </div>
      </div>

      {isEdit && (
        <ConfirmDialog
          open={confirmToggle}
          title={row!.is_active ? `Deactivate ${row!.name}?` : `Activate ${row!.name}?`}
          message={
            row!.is_active
              ? "It will no longer be offered when creating an audit. Existing audits keep it."
              : "It will be offered again when creating an audit."
          }
          confirmLabel={row!.is_active ? "Deactivate" : "Activate"}
          destructive={row!.is_active}
          pending={toggleActive.isPending}
          error={toggleActive.error}
          onConfirm={() => toggleActive.mutate()}
          onCancel={() => {
            toggleActive.reset();
            setConfirmToggle(false);
          }}
        />
      )}
      {dialog}
    </form>
  );
}
