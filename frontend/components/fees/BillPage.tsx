"use client";

/**
 * One bill (`/fees/bills/[id]`): whose it is, its lines (the accounting
 * invoice's), what has been paid on it and by which receipt.
 *
 * - A draft's lines and due date can be edited (`update`), then posted
 *   (`update`) or deleted (`delete`).
 * - A posted bill can be paid (`create`: the payment form, with this bill
 *   chosen), emailed to the guardians (`update`), or cancelled with a
 *   reason (`void`). Cancelling is refused while payments are applied: the
 *   server's message says which receipts to void first, and shows as given.
 * - The PDF is accounting's invoice, served under the fees permissions.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Mail, Plus, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ErpInput, GhostButton, ListTable, PageHeader, PrimaryButton, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import {
  BILL_KIND_LABELS,
  BILL_RES_MODEL,
  FEE_LIMITS,
  billPdfUrl,
  cancelBill,
  deleteBill,
  emailBill,
  formatMoney,
  formatPercent,
  fromCents,
  getBill,
  lineNet,
  listItems,
  postBill,
  toCents,
  updateBillLines,
  type Bill,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { BillStatePill, ErrorBanner, FieldError, ReasonDialog, openApiPdf } from "./FeesShared";

const LIST_HREF = "/fees/bills";

interface LineDraft {
  key: string;
  fee_item_id: string;
  description: string;
  price_unit: string;
  discount: string;
}

let lineKey = 0;
const newKey = () => `line-${++lineKey}`;

const amountText = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(2));

function linesFrom(bill: Bill): LineDraft[] {
  return bill.lines.map((ln) => ({
    key: ln.id,
    fee_item_id: ln.fee_item_id ?? "",
    description: ln.description,
    price_unit: amountText(ln.price_unit),
    discount: ln.discount ? String(ln.discount) : "",
  }));
}

function BillInner() {
  const { id } = useParams<{ id: string }>();
  const { data: bill, error, isLoading } = useQuery({
    queryKey: queryKeys.fees.bills.detail(id),
    queryFn: () => getBill(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Bills" what="bill" />;
  }
  if (error && !bill) {
    return <ErrorBanner className="m-6">{formErrorFrom(error, "Couldn't load the bill.")}</ErrorBanner>;
  }
  if (isLoading || !bill) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  // Remount the editor when the server's copy changes (after a save).
  return <BillView key={`${bill.id}-${bill.state}-${bill.total}-${bill.due_date}`} bill={bill} />;
}

function BillView({ bill }: { bill: Bill }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const perms = useAppPermissions("fees");

  const draft = bill.state === "draft";
  const posted = bill.state === "unpaid" || bill.state === "partly_paid" || bill.state === "paid";
  const open = bill.state === "unpaid" || bill.state === "partly_paid";
  const canEdit = draft && perms.canUpdate;

  const [lines, setLines] = useState<LineDraft[]>(() => linesFrom(bill));
  const [dueDate, setDueDate] = useState(bill.due_date ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [banner, setBanner] = useState<string | null>(null);
  const [confirmPost, setConfirmPost] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);

  const { data: items } = useQuery({
    queryKey: queryKeys.fees.items({ includeInactive: true }),
    queryFn: () => listItems({ includeInactive: true }),
    enabled: canEdit,
  });
  const itemOptions = useMemo(
    () =>
      (items ?? [])
        .filter((i) => i.is_active || lines.some((l) => l.fee_item_id === i.id))
        .map((i) => ({ value: i.id, label: `${i.name}${i.is_active ? "" : " (inactive)"}` })),
    [items, lines],
  );

  const original = useMemo(() => linesFrom(bill), [bill]);
  const dirty =
    canEdit &&
    ((dueDate || "") !== (bill.due_date ?? "") ||
      lines.length !== original.length ||
      lines.some((l, i) => {
        const o = original[i];
        return (
          !o ||
          l.fee_item_id !== o.fee_item_id ||
          l.description.trim() !== o.description ||
          toCents(l.price_unit) !== toCents(o.price_unit) ||
          Number(l.discount || 0) !== Number(o.discount || 0)
        );
      }));

  const total = fromCents(lines.reduce((sum, l) => sum + toCents(lineNet(l.price_unit || 0, l.discount || 0)), 0));

  const refresh = (next?: Bill) => {
    if (next) queryClient.setQueryData(queryKeys.fees.bills.detail(bill.id), next);
    queryClient.invalidateQueries({
      queryKey: queryKeys.fees.all(),
      predicate: (q) => !(next && q.queryKey[1] === "bills" && q.queryKey[2] === "detail" && q.queryKey[3] === bill.id),
    });
    refreshChatter(BILL_RES_MODEL, bill.id);
  };

  const save = useMutation({
    mutationFn: () =>
      updateBillLines(
        bill.id,
        lines.map((l) => ({
          fee_item_id: l.fee_item_id,
          description: l.description.trim() || null,
          price_unit: Number(l.price_unit || 0).toFixed(2),
          discount: Number(l.discount || 0).toFixed(2),
        })),
        dueDate || null,
      ),
    onSuccess: (next) => {
      setErrors({});
      setBanner(null);
      toast("Saved");
      refresh(next);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setBanner(formErrorFrom(err, "Couldn't save the bill."));
    },
  });

  const post = useMutation({
    mutationFn: () => postBill(bill.id),
    onSuccess: (next) => {
      setConfirmPost(false);
      toast(`Posted as ${next.number}`);
      refresh(next);
    },
  });

  const remove = useMutation({
    mutationFn: () => deleteBill(bill.id),
    onSuccess: () => {
      setConfirmDelete(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.all() });
      toast("Draft bill deleted");
      router.push(LIST_HREF);
    },
  });

  const email = useMutation({
    mutationFn: () => emailBill(bill.id),
    onSuccess: (res) => {
      setBanner(null);
      refresh();
      toast(
        res.queued > 0
          ? "The bill is being emailed to the guardians"
          : "No guardian of this student has an email address",
        res.queued > 0 ? "success" : "error",
      );
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't email the bill.")),
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !remove.isPending);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (lines.length === 0) next.lines = "A bill needs at least one line.";
    lines.forEach((l, i) => {
      if (!l.fee_item_id) next[`lines.${i}.fee_item_id`] = "Fee item is required.";
      if (!l.price_unit.trim()) next[`lines.${i}.price_unit`] = "Amount is required.";
      else if (Number(l.price_unit) > FEE_LIMITS.maxMoney)
        next[`lines.${i}.price_unit`] = "Amount is too large.";
      if (l.discount && Number(l.discount) > 100) next[`lines.${i}.discount`] = "Discount can be at most 100%.";
    });
    if (dueDate && dueDate < bill.date) next.due_date = "The due date can't be before the bill date.";
    setErrors(next);
    setBanner(null);
    return Object.keys(next).length === 0;
  };

  const setLine = (index: number, patch: Partial<LineDraft>, field?: string) => {
    setLines((prev) => prev.map((l, i) => (i === index ? { ...l, ...patch } : l)));
    if (field) setErrors((prev) => clearField(clearField(prev, `lines.${index}.${field}`), "lines"));
  };

  const openPdf = async () => {
    setPdfBusy(true);
    setBanner(null);
    try {
      await openApiPdf(billPdfUrl(bill.id));
    } catch (err) {
      setBanner(formErrorFrom(err, "Couldn't create the PDF."));
    } finally {
      setPdfBusy(false);
    }
  };

  const title = draft ? `Draft bill · ${bill.student.full_name}` : `${bill.number} · ${bill.student.full_name}`;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Fees", href: "/fees" },
          { label: "Bills", href: LIST_HREF },
        ]}
        title={title}
        status={<BillStatePill state={bill.state} />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!draft && (
              <GhostButton onClick={() => void openPdf()} disabled={pdfBusy}>
                <FileText className="size-3.5" aria-hidden="true" />
                {pdfBusy ? "Preparing…" : "PDF"}
              </GhostButton>
            )}
            {posted && perms.canUpdate && (
              <GhostButton
                onClick={() => email.mutate()}
                disabled={email.isPending || Boolean(bill.emailed_at)}
                title={bill.emailed_at ? `Emailed ${formatDateTime(bill.emailed_at)}` : "Email the bill to the guardians"}
              >
                <Mail className="size-3.5" aria-hidden="true" />
                {email.isPending ? "Sending…" : bill.emailed_at ? "Emailed" : "Email"}
              </GhostButton>
            )}
            {posted && perms.has("void") && (
              <GhostButton onClick={() => setCancelOpen(true)}>Cancel bill</GhostButton>
            )}
            {draft && perms.canDelete && (
              <GhostButton
                onClick={() => {
                  remove.reset();
                  setConfirmDelete(true);
                }}
              >
                Delete
              </GhostButton>
            )}
            {canEdit && (
              <GhostButton
                onClick={() => {
                  if (validate()) save.mutate();
                }}
                disabled={!dirty || save.isPending}
                title={!dirty ? "Nothing has changed yet" : undefined}
              >
                {save.isPending ? "Saving…" : "Save changes"}
              </GhostButton>
            )}
            {canEdit && (
              <PrimaryButton
                onClick={() => {
                  post.reset();
                  setConfirmPost(true);
                }}
                disabled={dirty || bill.total <= 0}
                title={
                  dirty
                    ? "Save your changes before posting"
                    : bill.total <= 0
                      ? "A bill of nothing can't be posted"
                      : undefined
                }
              >
                Post
              </PrimaryButton>
            )}
            {open && perms.canCreate && (
              <PrimaryButton
                onClick={() =>
                  guard(() => router.push(`/fees/payments/new?student_id=${bill.student.id}&bill_ids=${bill.id}`))
                }
              >
                Record payment
              </PrimaryButton>
            )}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="grid gap-x-10 gap-y-3 border-b border-border px-6 py-5 text-sm sm:grid-cols-2 xl:grid-cols-4">
          <Info label="Student">
            <Link href={`/fees/students/${bill.student.id}`} className="text-primary hover:underline">
              {bill.student.full_name}
            </Link>{" "}
            <span className="text-muted-foreground">· {bill.student.student_number}</span>
          </Info>
          <Info label="Billed to">{bill.guardian.name}</Info>
          <Info label="Kind">{BILL_KIND_LABELS[bill.kind]}</Info>
          <Info label="Term">
            {bill.term ? `${bill.term.name}${bill.academic_year ? ` · ${bill.academic_year.name}` : ""}` : "—"}
          </Info>
          <Info label="Class">{bill.school_class?.name ?? "—"}</Info>
          <Info label="Date">{formatDate(bill.date)}</Info>
          <Info label="Due">
            {canEdit ? (
              <>
                <ErpInput
                  type="date"
                  aria-label="Due date"
                  value={dueDate}
                  min={bill.date}
                  onChange={(e) => {
                    setDueDate(e.target.value);
                    setErrors((p) => clearField(p, "due_date"));
                  }}
                  className="h-8 max-w-[11rem]"
                />
                <FieldError message={errors.due_date} />
              </>
            ) : (
              <>
                {bill.due_date ? formatDate(bill.due_date) : "—"} <OverdueBadge due={bill.due_date} open={open} />
              </>
            )}
          </Info>
          <Info label="Emailed">{bill.emailed_at ? formatDateTime(bill.emailed_at) : "Not yet"}</Info>
        </div>

        {bill.state === "cancelled" && (
          <div className="mx-6 mt-4 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
            Cancelled{bill.cancelled_at ? ` on ${formatDateTime(bill.cancelled_at)}` : ""}
            {bill.cancel_reason ? `: ${bill.cancel_reason}` : "."}
          </div>
        )}
        {draft && (
          <p className="mx-6 mt-4 text-sm text-muted-foreground">
            A draft is not owed yet: post it to send it to the guardian&apos;s account.
            {!perms.canUpdate && " You can't change bills."}
          </p>
        )}
        <ErrorBanner className="mx-6 mt-4">{banner}</ErrorBanner>
        <ErrorBanner className="mx-6 mt-4">{errors.lines}</ErrorBanner>

        <section className="px-6 py-5">
          <h2 className="mb-3 text-sm font-semibold text-foreground">Lines</h2>
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <ListTable
              minWidth="min-w-[820px]"
              head={
                <>
                  {canEdit && <Th>Fee item</Th>}
                  <Th>Description</Th>
                  {!canEdit && <Th>Account</Th>}
                  <Th align="right">Amount</Th>
                  <Th align="right">Discount</Th>
                  <Th align="right">Net</Th>
                  {canEdit && (
                    <Th>
                      <span className="sr-only">Remove</span>
                    </Th>
                  )}
                </>
              }
            >
              {canEdit
                ? lines.map((l, i) => (
                    <Tr key={l.key}>
                      <Td className="w-56">
                        <SearchableSelect
                          value={l.fee_item_id}
                          onChange={(v) => setLine(i, { fee_item_id: v }, "fee_item_id")}
                          options={itemOptions}
                          placeholder="Choose an item"
                          searchPlaceholder="Search items…"
                          floating
                        />
                        <FieldError message={errors[`lines.${i}.fee_item_id`]} />
                      </Td>
                      <Td>
                        <ErpInput
                          aria-label="Description"
                          value={l.description}
                          maxLength={FEE_LIMITS.lineDescription}
                          placeholder="The item's name"
                          onChange={(e) => setLine(i, { description: e.target.value }, "description")}
                        />
                        <FieldError message={errors[`lines.${i}.description`]} />
                      </Td>
                      <Td align="right" className="w-36">
                        <ErpInput
                          aria-label="Amount"
                          inputMode="decimal"
                          className="text-right"
                          value={l.price_unit}
                          onChange={(e) =>
                            setLine(i, { price_unit: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) }, "price_unit")
                          }
                        />
                        <FieldError message={errors[`lines.${i}.price_unit`]} />
                      </Td>
                      <Td align="right" className="w-28">
                        <ErpInput
                          aria-label="Discount percent"
                          inputMode="decimal"
                          className="text-right"
                          placeholder="0"
                          value={l.discount}
                          onChange={(e) =>
                            setLine(i, { discount: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) }, "discount")
                          }
                        />
                        <FieldError message={errors[`lines.${i}.discount`]} />
                      </Td>
                      <Td align="right" className="whitespace-nowrap tabular-nums">
                        {formatMoney(lineNet(l.price_unit || 0, l.discount || 0))}
                      </Td>
                      <Td align="right">
                        <button
                          type="button"
                          aria-label="Remove line"
                          title="Remove line"
                          onClick={() => setLines((prev) => prev.filter((_, j) => j !== i))}
                          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                        >
                          <Trash2 className="size-4" aria-hidden="true" />
                        </button>
                      </Td>
                    </Tr>
                  ))
                : bill.lines.map((ln) => (
                    <Tr key={ln.id}>
                      <Td className="max-w-[24rem]">{ln.description}</Td>
                      <Td className="max-w-[14rem] truncate text-muted-foreground" title={ln.account ? `${ln.account.code} ${ln.account.name}` : undefined}>
                        {ln.account ? `${ln.account.code} ${ln.account.name}` : "—"}
                      </Td>
                      <Td align="right" className="tabular-nums">{formatMoney(ln.price_unit)}</Td>
                      <Td align="right" className="tabular-nums">
                        {ln.discount ? formatPercent(ln.discount) : <span className="text-muted-foreground">—</span>}
                      </Td>
                      <Td align="right" className="tabular-nums">{formatMoney(ln.subtotal)}</Td>
                    </Tr>
                  ))}
              {(canEdit ? lines.length : bill.lines.length) === 0 && (
                <Tr>
                  <Td colSpan={canEdit ? 6 : 5} align="center">
                    <span className="text-muted-foreground">No lines.</span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
          {canEdit && (
            <div className="mt-3">
              <GhostButton
                onClick={() =>
                  setLines((prev) => [
                    ...prev,
                    { key: newKey(), fee_item_id: "", description: "", price_unit: "", discount: "" },
                  ])
                }
              >
                <Plus className="size-3.5" aria-hidden="true" />
                Add a line
              </GhostButton>
            </div>
          )}
          <dl className="ml-auto mt-4 w-full max-w-xs space-y-1 text-sm">
            <div className="flex justify-between">
              <dt className="text-muted-foreground">Total</dt>
              <dd className="font-medium tabular-nums">{formatMoney(canEdit ? total : bill.total, bill.currency)}</dd>
            </div>
            {posted && (
              <>
                <div className="flex justify-between">
                  <dt className="text-muted-foreground">Paid</dt>
                  <dd className="tabular-nums">{formatMoney(bill.paid, bill.currency)}</dd>
                </div>
                <div className="flex justify-between border-t border-border pt-1">
                  <dt className="font-medium">Balance</dt>
                  <dd className="font-semibold tabular-nums">{formatMoney(bill.balance, bill.currency)}</dd>
                </div>
              </>
            )}
          </dl>
        </section>

        {bill.payments.length > 0 && (
          <section className="px-6 pb-5">
            <h2 className="mb-3 text-sm font-semibold text-foreground">Payments</h2>
            <div className="overflow-x-auto rounded-xl border border-border bg-card">
              <ListTable
                minWidth="min-w-[640px]"
                head={
                  <>
                    <Th>Date</Th>
                    <Th>Receipt</Th>
                    <Th>Paid into</Th>
                    <Th>State</Th>
                    <Th align="right">Amount</Th>
                  </>
                }
              >
                {bill.payments.map((p) => (
                  <Tr
                    key={p.payment_id}
                    onClick={p.receipt_id ? () => router.push(`/fees/receipts/${p.receipt_id}`) : undefined}
                  >
                    <Td className="whitespace-nowrap">{formatDate(p.date)}</Td>
                    <Td className="font-mono text-xs">{p.receipt_number ?? p.number ?? "—"}</Td>
                    <Td>{p.journal ?? "—"}</Td>
                    <Td className={p.state === "cancelled" ? "text-muted-foreground" : undefined}>
                      {p.state === "cancelled" ? "Cancelled" : p.state === "posted" ? "Posted" : p.state}
                    </Td>
                    <Td align="right" className="tabular-nums">{formatMoney(p.amount, bill.currency)}</Td>
                  </Tr>
                ))}
              </ListTable>
            </div>
          </section>
        )}

        <div className="border-t border-border px-6 py-5">
          {bill.created_by && (
            <p className="mb-3 text-xs text-muted-foreground">
              Created by {bill.created_by}
              {bill.created_at ? ` on ${formatDateTime(bill.created_at)}` : ""}.
            </p>
          )}
          <Chatter resModel={BILL_RES_MODEL} resId={bill.id} />
        </div>
      </div>

      <ConfirmDialog
        open={confirmPost}
        title="Post this bill?"
        message={
          <>
            {formatMoney(bill.total, bill.currency)} becomes owed by {bill.guardian.name} for{" "}
            {bill.student.full_name}, and the bill gets its number. Its lines can&apos;t be edited afterwards.
          </>
        }
        confirmLabel="Post"
        destructive={false}
        pending={post.isPending}
        error={post.error ?? undefined}
        onConfirm={() => post.mutate()}
        onCancel={() => setConfirmPost(false)}
      />
      <ConfirmDialog
        open={confirmDelete}
        title="Delete this draft bill?"
        message="The draft bill and its draft invoice are removed for good. The student can be billed again."
        confirmLabel="Delete permanently"
        destructive
        pending={remove.isPending}
        error={remove.error ?? undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
      {cancelOpen && (
        <ReasonDialog
          title="Cancel this bill"
          intro={
            <>
              {bill.number} for {bill.student.full_name} ({formatMoney(bill.total, bill.currency)}) is cancelled
              in accounting and no longer owed. A bill with payments on it can&apos;t be cancelled: void its
              receipts first.
            </>
          }
          confirmLabel="Cancel bill"
          pendingLabel="Cancelling…"
          onSubmit={(reason) => cancelBill(bill.id, reason)}
          onDone={(next) => {
            setCancelOpen(false);
            toast("Bill cancelled");
            refresh(next);
          }}
          onClose={() => setCancelOpen(false)}
        />
      )}
      {dialog}
    </div>
  );
}

function Info({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-[13px] text-muted-foreground">{label}</span>
      <div className="text-sm">{children}</div>
    </div>
  );
}

export function BillPage() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <BillInner />
    </PermissionGate>
  );
}
