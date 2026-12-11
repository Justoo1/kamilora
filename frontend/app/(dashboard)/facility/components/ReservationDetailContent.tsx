"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  AlertCircle,
  ChevronDown,
  Loader2,
  Pencil,
  Printer,
  CalendarClock,
  Receipt,
  Ban,
  CheckCircle2,
  RotateCcw,
  FlagTriangleRight,
} from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { Modal } from "@/components/shared/Modal";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ApiError } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { fetchJournals, fetchAccounts } from "@/lib/accounting";
import {
  getReservation,
  setTentativeReservation,
  confirmReservation,
  cancelReservation,
  completeReservation,
  setDraftReservation,
  generateReservationInvoice,
  fetchCalendarPrintPdf,
  fetchCheckinDetailPdf,
  fetchCheckoutDetailPdf,
  fetchRoomDetailPdf,
  type ReservationLine,
  fetchReservationPagerPage,
  LINE_STATE_LABELS,
  RESERVATION_PAGER_SCOPE,
  RESERVATION_STATE_LABELS,
  STUDY_TYPE_LABELS,
  type ReservationState,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

import { ColorSchemeCard } from "./ColorSchemeCard";
import { LineOccupancyEditor } from "./LineOccupancyEditor";
import { refreshReservationChatter } from "./ListControls";
import { NecropsyPanel } from "./NecropsyPanel";
import { ReservationFormContent } from "./ReservationFormContent";
import { ScheduleDetailSection } from "./ScheduleDetailSection";
import { StudyPlanCard } from "./planner/StudyPlanCard";

const STATE_CLASSES: Record<ReservationState, string> = {
  draft: "bg-muted text-muted-foreground",
  tentative: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  confirm: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  done: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  cancel: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

function SectionCard({
  title,
  children,
  className,
}: {
  title: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("rounded-xl border border-border bg-card", className)}>
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
      </div>
      <div className="px-4 py-4">{children}</div>
    </div>
  );
}

function Info({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="text-sm text-foreground">{value ?? "—"}</span>
    </div>
  );
}

function GenerateInvoiceModal({
  open,
  onClose,
  reservationId,
}: {
  open: boolean;
  onClose: () => void;
  reservationId: string;
}) {
  const qc = useQueryClient();
  const { settings } = useSettings();
  const [journalId, setJournalId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [invoiceDate, setInvoiceDate] = useState(() => todayIsoInZone(settings.timezone));
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: fetchJournals,
    staleTime: 5 * 60 * 1000,
    enabled: open,
  });
  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: fetchAccounts,
    staleTime: 5 * 60 * 1000,
    enabled: open,
  });

  const { mutate: generate, isPending } = useMutation({
    mutationFn: () =>
      generateReservationInvoice(reservationId, {
        journal_id: journalId,
        account_id: accountId,
        invoice_date: invoiceDate,
      }),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.facility.reservations.detail(reservationId), updated);
      qc.invalidateQueries({ queryKey: queryKeys.facility.reservations.all() });
      refreshReservationChatter(reservationId);
      toast("Invoice generated");
      onClose();
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Failed to generate invoice."));
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errors: FieldErrors = {};
    if (!journalId) errors.journal_id = "Journal is required.";
    if (!accountId) errors.account_id = "Income account is required.";
    if (!invoiceDate) errors.invoice_date = "Invoice date is required.";
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    generate();
  }

  const errorMessage = formError;

  return (
    <Modal open={open} onClose={onClose} title="Generate Invoice">
      <form onSubmit={handleSubmit} className="flex flex-col gap-4" noValidate>
        {errorMessage && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {errorMessage}
          </div>
        )}
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Journal</label>
          <SearchableSelect
            value={journalId}
            onChange={(v) => {
              setJournalId(v);
              setFieldErrors((prev) => clearField(prev, "journal_id"));
            }}
            options={journals.map((j) => ({ value: j.id, label: j.name }))}
            placeholder="Select a journal"
          />
          {fieldErrors.journal_id && <p className="text-xs text-destructive">{fieldErrors.journal_id}</p>}
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Income Account</label>
          <SearchableSelect
            value={accountId}
            onChange={(v) => {
              setAccountId(v);
              setFieldErrors((prev) => clearField(prev, "account_id"));
            }}
            options={accounts.map((a) => ({ value: a.id, label: `${a.code} — ${a.name}` }))}
            placeholder="Select an account"
          />
          {fieldErrors.account_id && <p className="text-xs text-destructive">{fieldErrors.account_id}</p>}
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Invoice Date</label>
          <input
            type="date"
            value={invoiceDate}
            onChange={(e) => {
              setInvoiceDate(e.target.value);
              setFieldErrors((prev) => clearField(prev, "invoice_date"));
            }}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          {fieldErrors.invoice_date && <p className="text-xs text-destructive">{fieldErrors.invoice_date}</p>}
        </div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors">
            Cancel
          </button>
          <button
            type="submit"
            disabled={isPending}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {isPending && <Loader2 className="size-3.5 animate-spin" />}
            Generate
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function ReservationDetailContent({ reservationId }: { reservationId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const [editMode, setEditMode] = useState(false);
  const [invoiceModalOpen, setInvoiceModalOpen] = useState(false);
  const [cancelConfirmOpen, setCancelConfirmOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [printError, setPrintError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);

  // Opens the tab synchronously (before the await) so popup blockers don't
  // eat it — same idiom as the products module's label/barcode printing and
  // the reservation list's print actions.
  async function openPdf(fetcher: () => Promise<Blob>) {
    if (printing) return;
    setPrintError(null);
    setPrinting(true);
    const win = window.open("", "_blank");
    try {
      const blob = await fetcher();
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setPrintError(err instanceof ApiError ? err.message : "Could not generate the PDF.");
    } finally {
      setPrinting(false);
    }
  }

  function printRoomHistory(line: ReservationLine) {
    void openPdf(() =>
      fetchRoomDetailPdf({
        room_id: line.room_id,
        date_from: line.check_in,
        date_to: line.check_out,
      }),
    );
  }

  const { data: reservation, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.reservations.detail(reservationId),
    queryFn: () => getReservation(reservationId),
    staleTime: 0,
    // A deleted/unknown reservation shows "not found" at once (CB-23).
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  function makeTransition(fn: (id: string) => Promise<typeof reservation>) {
    return async () => {
      setActionError(null);
      try {
        const updated = await fn(reservationId);
        qc.setQueryData(queryKeys.facility.reservations.detail(reservationId), updated);
        qc.invalidateQueries({ queryKey: queryKeys.facility.reservations.all() });
        refreshReservationChatter(reservationId);
        if (updated) toast(`Reservation ${RESERVATION_STATE_LABELS[updated.state].toLowerCase()}`);
      } catch (err) {
        setActionError(err instanceof ApiError ? err.message : "Action failed.");
      }
    };
  }

  const { mutate: doSetTentative, isPending: settingTentative } = useMutation({ mutationFn: makeTransition(setTentativeReservation) });
  const { mutate: doConfirm, isPending: confirming } = useMutation({ mutationFn: makeTransition(confirmReservation) });
  const { mutate: doComplete, isPending: completing } = useMutation({ mutationFn: makeTransition(completeReservation) });
  const { mutate: doSetDraft, isPending: settingDraft } = useMutation({ mutationFn: makeTransition(setDraftReservation) });
  const { mutate: doCancel, isPending: cancelling } = useMutation({
    mutationFn: makeTransition(cancelReservation),
    onSuccess: () => setCancelConfirmOpen(false),
  });

  if (isLoading) {
    return (
      <div className="flex flex-1 items-center justify-center p-8">
        <Loader2 className="size-6 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/facility/reservations" listLabel="Reservations" what="reservation" />;
  }

  if (error || !reservation) {
    return (
      <div className="p-6">
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error instanceof Error ? error.message : "Reservation not found."}
        </div>
      </div>
    );
  }

  if (editMode) {
    return (
      <ReservationFormContent
        mode="edit"
        reservation={reservation}
        onSaved={(updated) => {
          qc.setQueryData(queryKeys.facility.reservations.detail(reservationId), updated);
          setEditMode(false);
        }}
        onCancel={() => setEditMode(false)}
      />
    );
  }

  const canEdit = reservation.state === "draft" || reservation.state === "tentative";
  const canGenerateInvoice = (reservation.state === "confirm" || reservation.state === "done") && !reservation.invoice_id;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => router.push("/facility/reservations")}
            aria-label="Back to reservations"
            title="Back to reservations"
            className="flex items-center justify-center size-8 shrink-0 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
          >
            <ArrowLeft className="size-4" />
          </button>
          <div className="min-w-0">
            <p className="text-[11px] text-muted-foreground">Facility / Reservations</p>
            <div className="flex items-center gap-2 min-w-0">
              <h1 className="truncate text-base font-semibold text-foreground leading-tight" title={reservation.reservation_no}>
                {reservation.reservation_no}
              </h1>
              <span className={cn("shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium", STATE_CLASSES[reservation.state])}>
                {RESERVATION_STATE_LABELS[reservation.state]}
              </span>
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                disabled={printing}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {printing ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
                Print
                <ChevronDown className="size-3 text-muted-foreground" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuItem
                onSelect={() =>
                  void openPdf(() =>
                    fetchCheckinDetailPdf({
                      date_from: reservation.checkin_date,
                      date_to: reservation.checkin_date,
                    }),
                  )
                }
              >
                Check-In Sheet
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={() =>
                  void openPdf(() =>
                    fetchCheckoutDetailPdf({
                      date_from: reservation.checkout_date,
                      date_to: reservation.checkout_date,
                    }),
                  )
                }
              >
                Check-Out Sheet
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={() =>
                  void openPdf(() =>
                    fetchCalendarPrintPdf({
                      date_from: reservation.checkin_date,
                      date_to: reservation.checkout_date,
                    }),
                  )
                }
              >
                Schedule
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
          <PermissionGate appId="facility" action="update">
            {canEdit && (
              <button
                onClick={() => setEditMode(true)}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                <Pencil className="size-3.5" />
                Edit
              </button>
            )}
            {reservation.state === "draft" && (
              <button
                onClick={() => doSetTentative()}
                disabled={settingTentative}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {settingTentative ? <Loader2 className="size-3.5 animate-spin" /> : <CalendarClock className="size-3.5" />}
                Set Tentative
              </button>
            )}
            {reservation.state === "tentative" && (
              <>
                <button
                  onClick={() => doSetDraft()}
                  disabled={settingDraft}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
                >
                  {settingDraft ? <Loader2 className="size-3.5 animate-spin" /> : <RotateCcw className="size-3.5" />}
                  Set Draft
                </button>
                <button
                  onClick={() => doConfirm()}
                  disabled={confirming}
                  className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                >
                  {confirming ? <Loader2 className="size-3.5 animate-spin" /> : <FlagTriangleRight className="size-3.5" />}
                  Confirm
                </button>
              </>
            )}
            {reservation.state === "confirm" && (
              <button
                onClick={() => doComplete()}
                disabled={completing}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              >
                {completing ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCircle2 className="size-3.5" />}
                Complete
              </button>
            )}
          </PermissionGate>
          {/* Invoicing is for accountants only — gated on Accounting's own
              create right, not on any Facility role (backend enforces the same). */}
          <PermissionGate appId="accounting" action="create">
            {canGenerateInvoice && (
              <button
                onClick={() => setInvoiceModalOpen(true)}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                <Receipt className="size-3.5" />
                Generate Invoice
              </button>
            )}
          </PermissionGate>
          <PermissionGate appId="facility" action="update">
            {reservation.state !== "cancel" && reservation.state !== "done" && (
              <button
                onClick={() => setCancelConfirmOpen(true)}
                className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
              >
                <Ban className="size-3.5" />
                Cancel
              </button>
            )}
          </PermissionGate>
          <RecordPager
            scope={RESERVATION_PAGER_SCOPE}
            id={reservationId}
            fetchPage={fetchReservationPagerPage}
            hrefFor={(rid) => `/facility/reservations/${rid}`}
            className="ml-1"
          />
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4 flex flex-col gap-4">
        {actionError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {actionError}
          </div>
        )}
        {printError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {printError}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 flex flex-col gap-4">
            <SectionCard title="Reservation Details">
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">
                <Info label="Check-in" value={formatDate(reservation.checkin_date)} />
                <Info label="Check-out" value={formatDate(reservation.checkout_date)} />
                <Info label="Test Systems" value={reservation.no_of_test_systems} />
                <Info label="Species" value={reservation.species_name} />
                <Info label="Study Related" value={reservation.is_study_related ? "Yes" : "No"} />
                {/* The toggle decides which reference identifies the booking:
                    a real study (number + type) or a plain reference number. */}
                {reservation.is_study_related ? (
                  <>
                    <Info label="Study Number" value={reservation.study_number} />
                    <Info
                      label="Study Type"
                      value={reservation.study_type ? STUDY_TYPE_LABELS[reservation.study_type] : null}
                    />
                  </>
                ) : (
                  <Info label="Reference Number" value={reservation.none_study_number} />
                )}
                <Info label="SC Doses" value={reservation.route_sc_count} />
                <Info label="IV Doses" value={reservation.route_iv_count} />
                <Info label="PO Doses" value={reservation.route_po_count} />
                <Info label="Study Director" value={reservation.study_director} />
                <Info label="Coordinator" value={reservation.coordinator} />
                <Info label="Lead Technician" value={reservation.lead_technician} />
                <Info
                  label="Reservation Entered"
                  value={
                    reservation.created_at ? formatDateTime(reservation.created_at) : null
                  }
                />
              </div>
              {reservation.notes && (
                <div className="mt-4 pt-4 border-t border-border">
                  <Info label="Notes" value={reservation.notes} />
                </div>
              )}
            </SectionCard>

            <SectionCard title="Rooms">
              <div className="flex flex-col gap-2">
                {reservation.lines.map((line) => (
                  <div key={line.id} className="rounded-lg border border-border px-3 py-2 text-sm">
                    <div className="flex items-center justify-between">
                      <div className="flex flex-col">
                        <span className="text-foreground font-medium">{line.room_name}</span>
                        <span className="text-xs text-muted-foreground">
                          {line.room_type_name ?? "—"} · {formatDate(line.check_in)} → {formatDate(line.check_out)}
                        </span>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="text-xs text-muted-foreground">{LINE_STATE_LABELS[line.line_state]}</span>
                        <button
                          onClick={() => printRoomHistory(line)}
                          disabled={printing}
                          title={`Print room history — ${line.room_name}`}
                          aria-label={`Print room history — ${line.room_name}`}
                          className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
                        >
                          <Printer className="size-3.5" />
                        </button>
                      </div>
                    </div>
                    <LineOccupancyEditor lineId={line.id} />
                  </div>
                ))}
              </div>
            </SectionCard>

            <SectionCard title="Necropsy">
              <NecropsyPanel reservation={reservation} />
            </SectionCard>

            <StudyPlanCard reservationId={reservation.id} />

            <ScheduleDetailSection reservation={reservation} />

            <SectionCard title="Activity">
              <Chatter resModel="facility.reservation" resId={reservation.id} />
            </SectionCard>
          </div>

          <div className="flex flex-col gap-4">
            <SectionCard title="Links">
              <div className="flex flex-col gap-3">
                <PermissionGate appId="accounting" action="read">
                  <Info
                    label="Invoice"
                    value={
                      reservation.invoice_number
                        ? `${reservation.invoice_number} (${reservation.invoice_status})`
                        : "Not generated"
                    }
                  />
                </PermissionGate>
                <Info
                  label="Calendar"
                  value={reservation.calendar_event_id ? "On calendar" : "Not scheduled"}
                />
              </div>
            </SectionCard>

            <SectionCard title="Study Colour">
              <ColorSchemeCard reservation={reservation} />
            </SectionCard>
          </div>
        </div>
      </div>

      <GenerateInvoiceModal
        // Fresh state each time it opens (CB-20).
        key={invoiceModalOpen ? "invoice-open" : "invoice-closed"}
        open={invoiceModalOpen}
        onClose={() => setInvoiceModalOpen(false)}
        reservationId={reservationId}
      />

      <Modal open={cancelConfirmOpen} onClose={() => setCancelConfirmOpen(false)} title="Cancel Reservation">
        <p className="text-sm text-muted-foreground">
          Are you sure you want to cancel <strong>{reservation.reservation_no}</strong>? Its rooms will be
          released and this cannot be undone.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setCancelConfirmOpen(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Keep Reservation
          </button>
          <button
            onClick={() => doCancel()}
            disabled={cancelling}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {cancelling && <Loader2 className="size-3.5 animate-spin" />}
            Cancel Reservation
          </button>
        </div>
      </Modal>
    </div>
  );
}
