"use client";

/**
 * Study detail.
 *
 * The action bar is built from `GET /studies/{id}/transitions` rather than from
 * a hard-coded list of buttons: the transition table decides what is possible,
 * who may do it, and what must be true first, so mirroring that into the UI
 * would give it two places to drift apart.
 *
 * Unavailable moves are shown disabled with their reason attached, not hidden.
 * An action that silently vanishes is harder to work with than one that
 * explains itself.
 */

import { use, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  FileText,
  Hash,
  Loader2,
  RotateCcw,
  Trash2,
  X,
} from "lucide-react";
import {
  FieldRow,
  OpenRecordLink,
  ReadText,
  SelectField,
  TextField,
} from "@/components/study-radar/OdooFormFields";
import { StudyDetailTabs } from "@/components/study-radar/StudyDetailTabs";
import {
  TransitionDialog,
  type TransitionSubmission,
} from "@/components/study-radar/TransitionDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { OpenRecordChannelButton } from "@/components/shared/OpenRecordChannelButton";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { fetchSaleOrders } from "@/lib/sales";
import { listUserDirectory } from "@/lib/user-directory";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  STATE_LABELS,
  STATE_STYLES,
  changeStudyState,
  deleteStudy,
  fetchStudy,
  fetchReferenceValues,
  fetchStudyNumberPreview,
  fetchTransitions,
  formatMoney,
  generateStudyNumber,
  listPartnerOptions,
  uncancelStudy,
  unarchiveStudy,
  updateStudy,
  type Study,
  type StudyEditDraft as Draft,
  type TransitionOption,
} from "@/lib/study-radar";
import { cn } from "@/lib/utils";
import { StudyRecordExports } from "@/app/(dashboard)/documents/components/RecordExports";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

//: Held back for a future version at the user's request (2026-11-01) — the
//: fields and their data stay; flip this back on to show them again.
const SHOW_SCHEDULING_FLAGS = false;

/** One button on the legacy header's action bar. `variant` mirrors the two
 *  styles the screen it is modelled on used — filled for the terminal moves,
 *  outlined for everything else — independent of whether this app has
 *  actually built the action yet. `title` is how a disabled one says why. */
function HeaderActionButton({
  label,
  variant,
  disabled,
  title,
  pending,
  onClick,
}: {
  label: string;
  variant: "solid" | "outline";
  disabled?: boolean;
  title?: string;
  pending?: boolean;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      title={title}
      onClick={onClick}
      className={cn(
        "h-7 shrink-0 rounded px-2.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        variant === "solid"
          ? "bg-destructive text-destructive-foreground hover:bg-destructive/90"
          : "border border-destructive/50 text-destructive hover:bg-destructive/5",
      )}
    >
      {pending ? "Working…" : label}
    </button>
  );
}

/** Confirms the one truly irreversible action on this page — a real `Modal`
 *  form, never `window.confirm`, matching the Archived Studies list's own
 *  delete dialog (same reason requirement, same all-the-way-to-404 result). */
function DeleteStudyDialog({
  studyId,
  studyTitle,
  open,
  onClose,
}: {
  studyId: string;
  studyTitle: string;
  open: boolean;
  onClose: () => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const remove = useMutation({
    mutationFn: () => deleteStudy(studyId, reason.trim()),
    onSuccess: () => {
      toast("Study deleted");
      queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.studies.all() });
      router.push("/study-radar/studies");
    },
    onError: (err) => setError(messageFor(err)),
  });

  function close() {
    setReason("");
    setError(null);
    onClose();
  }

  return (
    <Modal open={open} onClose={close} title="Delete study" maxWidth="max-w-md">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          This permanently deletes <span className="font-medium text-foreground">{studyTitle}</span>.
          Its activity history is kept, but the record itself cannot be recovered. A
          study with stock issued to it, other records against it, or an accounting
          invoice still linked to it can&apos;t be deleted — cancel or archive it
          instead.
        </p>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">Reason</label>
          <textarea
            value={reason}
            onChange={(e) => { setReason(e.target.value); if (error) setError(null); }}
            maxLength={2000}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Why is this being deleted?"
          />
        </div>
        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={close}
            disabled={remove.isPending}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => {
              if (!reason.trim()) {
                setError("A reason is required.");
                return;
              }
              setError(null);
              remove.mutate();
            }}
            disabled={remove.isPending}
            className="flex items-center gap-1.5 rounded-lg bg-destructive px-3 py-1.5 text-xs font-medium text-destructive-foreground hover:bg-destructive/90 disabled:opacity-60 transition-colors"
          >
            {remove.isPending && <Loader2 className="size-3.5 animate-spin" />}
            {remove.isPending ? "Working…" : "Delete"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

/** "Uncancel"/"Unarchive" restore a study to wherever it left off -- outside
 *  the transition table (the target depends on the study's own history, not
 *  a fixed pair), but still a regulated change that needs a recorded reason,
 *  same as the one-way move into that terminal state did. */
function ReopenStudyDialog({
  studyId,
  action,
  open,
  onClose,
}: {
  studyId: string;
  action: "uncancel" | "unarchive";
  open: boolean;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const label = action === "uncancel" ? "Uncancel" : "Unarchive";

  const restore = useMutation({
    mutationFn: () =>
      action === "uncancel" ? uncancelStudy(studyId, reason.trim()) : unarchiveStudy(studyId, reason.trim()),
    onSuccess: (updated) => {
      toast(`Study ${action === "uncancel" ? "uncancelled" : "unarchived"}`);
      queryClient.setQueryData(queryKeys.studyRadar.studies.detail(studyId), updated);
      queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.studies.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.transitions(studyId) });
      close();
    },
    onError: (err) => setError(messageFor(err)),
  });

  function close() {
    setReason("");
    setError(null);
    onClose();
  }

  return (
    <Modal open={open} onClose={close} title={`${label} study`} maxWidth="max-w-md">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          This restores the study to the state it was{" "}
          {action === "uncancel" ? "cancelled" : "archived"} from.
        </p>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">Reason</label>
          <textarea
            value={reason}
            onChange={(e) => { setReason(e.target.value); if (error) setError(null); }}
            maxLength={2000}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder={`Why is this study being ${action === "uncancel" ? "uncancelled" : "unarchived"}?`}
          />
        </div>
        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={close}
            disabled={restore.isPending}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => {
              if (!reason.trim()) {
                setError("A reason is required.");
                return;
              }
              setError(null);
              restore.mutate();
            }}
            disabled={restore.isPending}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {restore.isPending && <Loader2 className="size-3.5 animate-spin" />}
            {restore.isPending ? "Working…" : label}
          </button>
        </div>
      </div>
    </Modal>
  );
}

/** `design` fields the Study Details tab edits — routed into the PATCH
 *  payload's `design` sub-object rather than sent top-level, since that's the
 *  only shape the API accepts them in. */
const DESIGN_KEYS = new Set<keyof Draft>([
  "reference_number",
  "study_code_id",
  "site_id",
  "category_id",
  "type_id",
  "subtype_id",
  "functional_endpoint_id",
  "dose_route_id",
  "species_id",
  "species_strain_id",
  "species_count",
]);

function draftFrom(study: Study): Draft {
  const design = study.design;
  return {
    title: study.title,
    reference_number: design?.reference_number ?? "",
    sale_order_id: study.sale_order_id ?? "",
    sponsor_id: study.sponsor_id ?? "",
    client_id: study.client_id ?? "",
    salesperson_id: study.salesperson_id ?? "",
    study_director_id: study.study_director_id ?? "",
    external_study_director: study.external_study_director ?? "",
    study_coordinator_id: study.study_coordinator_id ?? "",
    lead_technician_id: study.lead_technician_id ?? "",
    agency_id: study.agency_id ?? "",
    is_glp: study.is_glp,
    study_code_id: design?.study_code_id ?? "",
    site_id: design?.site_id ?? "",
    category_id: design?.category_id ?? "",
    type_id: design?.type_id ?? "",
    subtype_id: design?.subtype_id ?? "",
    functional_endpoint_id: design?.functional_endpoint_id ?? "",
    dose_route_id: design?.dose_route_id ?? "",
    species_id: design?.species_id ?? "",
    species_strain_id: design?.species_strain_id ?? "",
    species_count: design?.species_count != null ? String(design.species_count) : "",
  };
}

/** Which fields actually moved. Drives both the dirty flag and the payload, so
 *  the two can never disagree about what is being saved. */
function changedKeys(study: Study, draft: Draft): (keyof Draft)[] {
  const clean = draftFrom(study);
  return (Object.keys(clean) as (keyof Draft)[]).filter(
    (key) => draft[key] !== clean[key],
  );
}

export default function StudyDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const queryClient = useQueryClient();

  const {
    data: study,
    isLoading,
    isError,
    error: loadError,
  } = useQuery({
    queryKey: queryKeys.studyRadar.studies.detail(id),
    queryFn: () => fetchStudy(id),
  });

  const { data: transitions = [] } = useQuery({
    queryKey: queryKeys.studyRadar.transitions(id),
    queryFn: () => fetchTransitions(id),
    enabled: Boolean(study),
  });

  // Both pickers are tenant-wide lists, cached for the session: they change far
  // less often than a study does.
  const { data: people = [] } = useQuery({
    queryKey: queryKeys.studyRadar.userDirectory(),
    // Active only: a study director who cannot log in cannot act on the study,
    // and offering one records accountability that does not exist.
    queryFn: () => listUserDirectory({ activeOnly: true }),
    staleTime: 5 * 60 * 1000,
  });
  // Every customer, not a page of them, plus this study's own client and
  // sponsor: they must always be in the list or their boxes read "—". Served
  // by Projects under its own read right, so opening a study needs no
  // Partners right (the Partners list answered 403, 2026-10-17).
  const ownPartners = [study?.client_id, study?.sponsor_id].filter((id): id is string => !!id);
  const { data: partnerList } = useQuery({
    queryKey: [...queryKeys.studyRadar.partnerPicker(), ownPartners.join(",")],
    queryFn: () => listPartnerOptions(ownPartners),
    enabled: !!study,
    staleTime: 5 * 60 * 1000,
  });
  // Confirmed and flagged `study_sale` only. A draft quotation's value and
  // even its customer can still change, and a study derived from one would
  // be derived from a guess; a plain order carries no Invoice Schedule to
  // build a billing schedule from.
  const { data: orderPage } = useQuery({
    queryKey: queryKeys.studyRadar.orderPicker(),
    queryFn: () => fetchSaleOrders({ state: "sale", study_sale: true, size: 100 }),
    staleTime: 5 * 60 * 1000,
  });
  const { data: agencies = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues("agency"),
    queryFn: () => fetchReferenceValues({ domain: "agency" }),
    staleTime: 5 * 60 * 1000,
  });

  const peopleOptions = useMemo(
    () =>
      people.map((person) => ({
        id: person.id,
        label: person.full_name || person.email,
      })),
    [people],
  );
  const partnerOptions = useMemo(
    () =>
      (partnerList ?? []).map((partner) => ({
        id: partner.id,
        label: partner.name,
      })),
    [partnerList],
  );
  const orders = useMemo(() => orderPage?.items ?? [], [orderPage]);
  const orderOptions = useMemo(
    () =>
      orders.map((order) => ({
        id: order.id,
        label: `${order.name ?? "Unnamed"} — ${order.partner_name} (${formatMoney(
          order.amount_total,
          order.currency,
        )})`,
      })),
    [orders],
  );
  const agencyOptions = useMemo(
    () => agencies.map((agency) => ({ id: agency.id, label: agency.label })),
    [agencies],
  );

  const { data: numberPreview } = useQuery({
    queryKey: queryKeys.studyRadar.numberPreview(id),
    queryFn: () => fetchStudyNumberPreview(id),
    enabled: Boolean(study) && !study?.study_number,
  });

  const [pendingMove, setPendingMove] = useState<TransitionOption | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [reopenAction, setReopenAction] = useState<"uncancel" | "unarchive" | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Seed the form from the study, and re-seed whenever the server hands back a
  // newer version (after a save or a transition).
  //
  // Adjusted during render rather than in an effect. React sanctions this for
  // exactly this case: an effect would paint one frame showing the old values
  // before correcting itself, which on a save looks like the edit was lost.
  const [seeded, setSeeded] = useState<{ version: number; draft: Draft } | null>(
    null,
  );
  if (study && seeded?.version !== study.version) {
    setSeeded({ version: study.version, draft: draftFrom(study) });
  }
  const draft = seeded?.draft ?? null;
  const setDraft = (update: (current: Draft | null) => Draft | null) =>
    setSeeded((current) =>
      current ? { ...current, draft: update(current.draft) ?? current.draft } : current,
    );

  const changed = useMemo(
    () => (study && draft ? changedKeys(study, draft) : []),
    [study, draft],
  );
  const isDirty = changed.length > 0;

  /* Choosing an order derives the client and the agreed value from it, so say
   *  which ones before the save rather than leaving somebody to discover a
   *  changed base value on the accounting tab afterwards. Detaching says the
   *  opposite, because it is the opposite: the link goes, the figures stay. */
  const chosenOrder = orders.find((order) => order.id === draft?.sale_order_id);
  const orderMoved = changed.includes("sale_order_id");
  const orderNotice = !orderMoved ? (
    <p className="mt-1 text-xs text-muted-foreground">
      {study?.sale_order_id
        ? "The client and the agreed value came from this order."
        : "Only confirmed orders are listed. An enquiry can run without one."}
    </p>
  ) : chosenOrder ? (
    <div className="mt-2 flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs">
      <FileText className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
      <span className="text-foreground">
        On save the client becomes{" "}
        <span className="font-medium">{chosenOrder.partner_name}</span> and the
        base value becomes{" "}
        <span className="font-medium tabular-nums">
          {formatMoney(chosenOrder.amount_total, chosenOrder.currency)}
        </span>
        . Set the client here in the same save to keep a different one.
      </span>
    </div>
  ) : (
    <div className="mt-2 flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs">
      <FileText className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
      <span className="text-foreground">
        On save the order is detached. The client and the agreed value stay as
        they are — finance may already have invoiced against them — and both
        remain editable here.
      </span>
    </div>
  );

  // The unsaved-changes guard the spec asks for. Native `beforeunload` covers
  // reload and tab close; in-app navigation is guarded by the Discard button
  // being visible and the save state being obvious.
  useEffect(() => {
    if (!isDirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [isDirty]);

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.studies.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.transitions(id) });
    queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.audit(id) });
    queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.signatures(id) });
  }

  const save = useMutation({
    mutationFn: () => {
      if (!study || !draft) throw new Error("Nothing to save");
      // Only what actually changed. Resending an unchanged field would
      // manufacture an audit entry for an edit nobody made.
      const payload: Record<string, unknown> = {};
      const design: Record<string, unknown> = {};
      for (const key of changed) {
        if (DESIGN_KEYS.has(key)) {
          design[key] =
            key === "species_count"
              ? draft.species_count === ""
                ? null
                : Number(draft.species_count)
              : draft[key] || null;
          continue;
        }
        payload[key] = key === "is_glp" ? draft.is_glp : draft[key] || null;
      }
      return updateStudy(id, {
        ...payload,
        ...(Object.keys(design).length > 0 ? { design } : {}),
        // Send the version we loaded, so a concurrent edit is a 409 rather than
        // a silent overwrite of someone else's work.
        expected_version: study.version,
      });
    },
    onSuccess: (updated) => {
      setError(null);
      queryClient.setQueryData(queryKeys.studyRadar.studies.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const move = useMutation({
    mutationFn: ({
      target,
      extra,
    }: {
      target: TransitionOption["target"];
      extra?: TransitionSubmission;
    }) =>
      changeStudyState(id, {
        target,
        expected_version: study?.version,
        ...extra,
      }),
    onSuccess: (updated) => {
      setError(null);
      setPendingMove(null);
      queryClient.setQueryData(queryKeys.studyRadar.studies.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const number = useMutation({
    mutationFn: () => generateStudyNumber(id),
    onSuccess: (updated) => {
      setError(null);
      queryClient.setQueryData(queryKeys.studyRadar.studies.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  if (isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading study…</div>;
  }
  if (isError || !study) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        {messageFor(loadError) || "Study not found."}
      </div>
    );
  }

  const stateStyle = STATE_STYLES[study.state];

  // The two terminal moves get their own named buttons on the action bar,
  // Odoo-style. Every other state transition is milestone-driven, not a
  // manual user action, so it has no button here.
  const cancelOption = transitions.find((t) => t.target === "cancelled") ?? null;
  const archiveOption = transitions.find((t) => t.target === "completed") ?? null;

  function fireTransition(option: TransitionOption | null, target: TransitionOption["target"]) {
    if (!option) return;
    setError(null);
    if (option.requires_reason || option.requires_signature) {
      setPendingMove(option);
    } else {
      move.mutate({ target });
    }
  }

  return (
    /* `min-h-full`, not `h-full`: the page fills the app content area when it is
     *  short and grows past it when it is not. Capping it at the viewport while
     *  every band below is `shrink-0` is what left the tab panel with no height
     *  at all once this header gained its people and partner fields. */
    <div className="flex flex-col min-h-full">
      {/* Breadcrumb, save state.
          Deliberately not sticky: the tab bar below is, and two bars pinned at
          the same offset would simply cover each other. This one sits directly
          above the fields it saves, so reaching it means scrolling back to the
          form anyway. */}
      <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-card/50 shrink-0 gap-2 flex-wrap">
        <div className="flex items-center gap-2 text-sm min-w-0">
          <Link
            href="/study-radar/studies"
            className="text-muted-foreground hover:text-primary transition-colors"
          >
            Studies
          </Link>
          <span className="text-muted-foreground">/</span>
          <span className="font-mono font-semibold text-primary truncate">
            {study.study_number ?? "Unnumbered"}
          </span>
          {isDirty && (
            <span className="text-xs text-amber-600 dark:text-amber-400">
              · unsaved changes
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <OpenRecordChannelButton
            resModel="sr_study"
            resId={study.id}
            label="Open study channel"
            className="h-7 px-3 text-xs"
          />
          <Button
            size="sm"
            className="h-7 px-3 text-xs"
            disabled={!isDirty || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? "Saving…" : "Save"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-7 px-3 text-xs"
            disabled={!isDirty || save.isPending}
            onClick={() => setSeeded({ version: study.version, draft: draftFrom(study) })}
          >
            Discard
          </Button>
        </div>
      </div>

      {/* The named action bar. Cancel/Archive are the only manual state
          transitions — every other move is milestone-driven. */}
      <div className="flex items-center gap-1.5 px-4 py-2 border-b border-border flex-wrap shrink-0 bg-card/20">
        <HeaderActionButton
          label="Cancel Study"
          variant="solid"
          disabled={!cancelOption?.allowed || move.isPending}
          title={cancelOption?.reason ?? (cancelOption ? undefined : "Not available from this state")}
          pending={move.isPending && pendingMove?.target === "cancelled"}
          onClick={() => fireTransition(cancelOption, "cancelled")}
        />
        <HeaderActionButton
          label="Archive Study"
          variant="solid"
          disabled={!archiveOption?.allowed || move.isPending}
          title={archiveOption?.reason ?? (archiveOption ? undefined : "Not available from this state")}
          pending={move.isPending && pendingMove?.target === "completed"}
          onClick={() => fireTransition(archiveOption, "completed")}
        />
        {study.state === "cancelled" && (
          <PermissionGate appId="study_radar" action="manage_operations">
            <button
              type="button"
              title="Restore this study to the state it was cancelled from"
              onClick={() => setReopenAction("uncancel")}
              className="flex h-7 shrink-0 items-center gap-1 rounded border border-primary/50 px-2.5 text-xs font-medium text-primary transition-colors hover:bg-primary/5"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Uncancel Study
            </button>
          </PermissionGate>
        )}
        {study.state === "completed" && (
          <PermissionGate appId="study_radar" action="archive_study">
            <button
              type="button"
              title="Restore this study to the state it was archived from"
              onClick={() => setReopenAction("unarchive")}
              className="flex h-7 shrink-0 items-center gap-1 rounded border border-primary/50 px-2.5 text-xs font-medium text-primary transition-colors hover:bg-primary/5"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Unarchive Study
            </button>
          </PermissionGate>
        )}
        <PermissionGate appId="study_radar" action="delete">
          <button
            type="button"
            title="Delete this study"
            onClick={() => setDeleteOpen(true)}
            className="flex h-7 shrink-0 items-center gap-1 rounded border border-destructive/50 px-2.5 text-xs font-medium text-destructive transition-colors hover:bg-destructive/5"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Delete Study
          </button>
        </PermissionGate>
        {/* Documents' exports for this study, where Odoo drew them; each shows
            only with its template ready and the Documents right to export it. */}
        <StudyRecordExports studyId={id} />
      </div>

      {!study.study_number && (
        <div className="flex items-center gap-1.5 px-4 py-2 border-b border-border flex-wrap shrink-0 bg-card/10">
          <Button
            size="sm"
            variant="outline"
            className="h-7 text-xs px-2.5 gap-1"
            disabled={!numberPreview?.can_generate || number.isPending}
            title={
              numberPreview?.can_generate
                ? undefined
                : `Set ${numberPreview?.missing.join(", ")} first`
            }
            onClick={() => number.mutate()}
          >
            <Hash className="h-3.5 w-3.5" />
            Generate study number
          </Button>
        </div>
      )}

      {/* Current state */}
      <div className="flex items-center justify-end px-4 py-2 border-b border-border shrink-0 bg-card/10">
        <span
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold",
            stateStyle.badge,
          )}
        >
          <span className={cn("h-1.5 w-1.5 rounded-full", stateStyle.dot)} />
          {STATE_LABELS[study.state]}
        </span>
      </div>

      {error && (
        <div className="flex items-start gap-2 mx-4 mt-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
          <span className="flex-1">{error}</span>
          <button onClick={() => setError(null)} aria-label="Dismiss">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Header form. Left is what the legacy screen keeps above the tabs —
          identity and the order it was quoted from; right is the four
          scheduling/director flags it shows alongside them. Sponsor and the
          rest of the study's own staffing live in the Study Details tab
          below, matching where that screen puts them. */}
      <div className="px-6 py-5 border-b border-border shrink-0 bg-card/5">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-12">
          <div>
            <div className="mb-2">
              <label
                htmlFor="sr-title"
                className="block text-xs font-medium text-muted-foreground mb-1"
              >
                Study Title
              </label>
              <Input
                id="sr-title"
                value={draft?.title ?? ""}
                onChange={(e) =>
                  setDraft((d) => (d ? { ...d, title: e.target.value } : d))
                }
                className="text-base font-medium h-11"
              />
              <label className="mt-2 flex items-center gap-2 text-xs text-foreground/80">
                <input
                  type="checkbox"
                  checked={draft?.is_glp ?? false}
                  onChange={(e) =>
                    setDraft((d) => (d ? { ...d, is_glp: e.target.checked } : d))
                  }
                />
                GLP study
              </label>
            </div>

            <FieldRow label="Study Number">
              <ReadText value={study.study_number} tone="primary" />
            </FieldRow>
            <FieldRow label="Date Initiated">
              <ReadText value={study.schedule?.date_initiated} />
            </FieldRow>
            <FieldRow label="Order Reference" htmlFor="sr-sale-order">
              <div className="flex items-center">
                <SelectField
                  id="sr-sale-order"
                  value={draft?.sale_order_id ?? ""}
                  options={orderOptions}
                  onChange={(value) =>
                    setDraft((d) => (d ? { ...d, sale_order_id: value } : d))
                  }
                />
                {draft?.sale_order_id && (
                  <OpenRecordLink href={`/sales/${draft.sale_order_id}`} />
                )}
              </div>
              {orderNotice}
            </FieldRow>
            <FieldRow label="Client" htmlFor="sr-client">
              <div className="flex items-center">
                <SelectField
                  id="sr-client"
                  value={draft?.client_id ?? ""}
                  options={partnerOptions}
                  onChange={(value) =>
                    setDraft((d) => (d ? { ...d, client_id: value } : d))
                  }
                />
                {draft?.client_id && (
                  <OpenRecordLink href={`/partners/${draft.client_id}`} />
                )}
              </div>
              {study.sale_order_id && (
                <p className="mt-1 text-xs text-muted-foreground">
                  Taken from the sale order; change it if billing differs.
                </p>
              )}
            </FieldRow>
            <FieldRow label="Salesperson" htmlFor="sr-salesperson">
              <SelectField
                id="sr-salesperson"
                value={draft?.salesperson_id ?? ""}
                options={peopleOptions}
                onChange={(value) =>
                  setDraft((d) => (d ? { ...d, salesperson_id: value } : d))
                }
              />
            </FieldRow>
            <FieldRow label="Reference Number [PO if Available]" htmlFor="sr-reference">
              <TextField
                id="sr-reference"
                value={draft?.reference_number ?? ""}
                onChange={(value) =>
                  setDraft((d) => (d ? { ...d, reference_number: value } : d))
                }
              />
            </FieldRow>
          </div>

          {SHOW_SCHEDULING_FLAGS && (
            <div className="pt-1">
              {/* These four are dates, not booleans (confirmed against the
                  legacy schema) — each set by a workflow step or a header
                  button rather than typed in, so showing the actual date is
                  more honest than collapsing it to a checkmark. All four are
                  read-only here for the same reason. */}
              <FieldRow label="Scheduling Requested">
                <ReadText value={study.schedule?.date_scheduling_requested} />
              </FieldRow>
              <FieldRow label="Scheduling Provided">
                <ReadText value={study.schedule?.date_scheduling_provided} />
              </FieldRow>
              <FieldRow label="Study Director Requested">
                <ReadText value={study.schedule?.date_study_director_requested} />
              </FieldRow>
              <FieldRow label="Study Director Assigned">
                <ReadText value={study.schedule?.date_study_director_assigned} />
              </FieldRow>
            </div>
          )}
        </div>
      </div>

      <StudyDetailTabs
        study={study}
        draft={draft}
        setDraft={setDraft}
        peopleOptions={peopleOptions}
        partnerOptions={partnerOptions}
        agencyOptions={agencyOptions}
      />

      <TransitionDialog
        option={pendingMove}
        studyTitle={study.title}
        pending={move.isPending}
        error={error}
        onCancel={() => {
          setPendingMove(null);
          setError(null);
        }}
        onSubmit={(extra) => {
          if (!pendingMove) return;
          move.mutate({ target: pendingMove.target, extra });
        }}
      />

      <DeleteStudyDialog
        studyId={id}
        studyTitle={study.title}
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
      />

      <ReopenStudyDialog
        studyId={id}
        action={reopenAction ?? "uncancel"}
        open={reopenAction !== null}
        onClose={() => setReopenAction(null)}
      />
    </div>
  );
}
