"use client";

import { useEffect, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Loader2,
  Plus,
  ChevronDown,
  ChevronRight,
  Trash2,
  Pencil,
  CheckCircle2,
  Bell,
  FileText,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { Pager } from "@/components/erp";
import {
  SUB_LIST_PAGE_SIZE,
  SubListSearch,
  useClampPage,
  useSubListState,
} from "@/components/hr/sub-list";
import {
  type Perms,
  ApprovalTrackPanel,
  PrintMenu,
  SignOffPanel,
  StateBadge,
  useHrDate,
  useHrToday,
} from "@/components/hr/document-signoff";
import {
  type ApprovalAction,
  type ApprovalTrack,
  type HandsOnRecord,
  type Page,
  type Session,
  type SessionReviewAction,
  type TrainingCatalogItem,
  addPractice,
  applyHandsonApproval,
  createHandson,
  createSession,
  deleteHandson,
  deletePractice,
  deleteSession,
  displayName,
  getEmployeeHandson,
  getEmployeeSessions,
  getSpeciesList,
  getTrainerOptions,
  getTrainingSkills,
  getTrainingsList,
  notifyTrainer,
  reviewSession,
  updateHandson,
  updateSession,
  ARCHIVED_EMPLOYEE_REASON,
  userLabel,
} from "@/lib/hr";

interface TrainerOption {
  userId: string;
  label: string;
}

type TrainingSubTab = "handson" | "sessions";

export function TrainingTab({
  employeeId,
  isOwnRecord = false,
  archived = false,
}: {
  employeeId: string;
  isOwnRecord?: boolean;
  /** Inactive employee: no new records (the API refuses them). */
  archived?: boolean;
}) {
  const perms = useAppPermissions("hr_training");
  const [sub, setSub] = useState<TrainingSubTab>("handson");

  const tabs: { id: TrainingSubTab; label: string }[] = [
    { id: "handson", label: "Hands-On" },
    { id: "sessions", label: "Sessions" },
  ];

  return (
    <div className="space-y-4">
      {archived && <ArchivedNotice />}
      {tabs.length > 1 && (
        <div className="inline-flex rounded-lg border border-border bg-muted/30 p-0.5">
          {tabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setSub(t.id)}
              className={cn(
                "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                sub === t.id
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
      )}

      {sub === "handson" && (
        <HandsOnSection employeeId={employeeId} perms={perms} isOwnRecord={isOwnRecord} archived={archived} />
      )}
      {sub === "sessions" && (
        <SessionsSection employeeId={employeeId} perms={perms} isOwnRecord={isOwnRecord} archived={archived} />
      )}
    </div>
  );
}

export function ArchivedNotice() {
  return (
    <div className="rounded-lg border border-amber-400/30 bg-amber-400/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
      {ARCHIVED_EMPLOYEE_REASON}
    </div>
  );
}

function HandsOnSection({
  employeeId,
  perms,
  isOwnRecord,
  archived,
}: {
  employeeId: string;
  perms: Perms;
  isOwnRecord: boolean;
  archived: boolean;
}) {
  const qc = useQueryClient();
  const { search, setSearch, q, page, setPage } = useSubListState();
  const [showCreate, setShowCreate] = useState(false);
  // Bumped on any record change so the tab-level sign-off re-checks its dirty state.
  const [reloadKey, setReloadKey] = useState(0);
  const bump = () => setReloadKey((k) => k + 1);

  const params = { q: q || undefined, page, size: SUB_LIST_PAGE_SIZE };
  const listKey = queryKeys.hr.handson.list(employeeId, params);
  const { data, error, isFetching } = useQuery({
    queryKey: listKey,
    queryFn: () => getEmployeeHandson(employeeId, params),
    placeholderData: keepPreviousData,
  });
  useClampPage(page, data?.pages, setPage);

  function upsertRecord(updated: HandsOnRecord) {
    qc.setQueryData<Page<HandsOnRecord>>(listKey, (prev) =>
      prev
        ? { ...prev, items: prev.items.map((r) => (r.id === updated.id ? updated : r)) }
        : prev,
    );
    bump();
  }

  function refetchList() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.handson.all(employeeId) });
    bump();
  }

  if (error && !data) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-5 text-sm text-destructive">
        {error instanceof ApiError ? error.message : "Failed to load training records"}
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const records = data.items;
  // "No records yet" and "nothing matches the search" read differently.
  const unfiltered = !q && data.total === 0;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Hands-On Training</h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Skill × species competency records with sign-off.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <PrintMenu employeeId={employeeId} documentType="handson" />
          {(perms.canCreate || isOwnRecord) && (
            <Button
              size="sm"
              onClick={() => setShowCreate(true)}
              disabled={archived}
              title={archived ? ARCHIVED_EMPLOYEE_REASON : undefined}
            >
              <Plus className="size-3.5" />
              Add record
            </Button>
          )}
        </div>
      </div>

      {unfiltered ? (
        <div className="rounded-xl border border-dashed border-border p-10 text-center">
          <FileText className="mx-auto size-6 text-muted-foreground/40" />
          <p className="mt-2 text-sm text-muted-foreground">
            No hands-on training records yet.
          </p>
        </div>
      ) : (
        <>
          <SubListSearch
            value={search}
            onChange={setSearch}
            placeholder="Search by skill, species or trainer"
          />
          {records.length === 0 ? (
            <p className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
              No hands-on records match &ldquo;{q}&rdquo;.
            </p>
          ) : (
            <div className="space-y-3">
              {records.map((rec) => (
                <HandsOnCard
                  key={rec.id}
                  record={rec}
                  perms={perms}
                  isOwnRecord={isOwnRecord}
                  archived={archived}
                  onChange={upsertRecord}
                  onDeleted={refetchList}
                />
              ))}
            </div>
          )}
          <Pager
            page={page}
            pages={data.pages}
            size={SUB_LIST_PAGE_SIZE}
            total={data.total}
            onPage={setPage}
            busy={isFetching}
            noun="records"
          />
        </>
      )}

      {/* Tab-level sign-off — the whole Hands-On report is signed once per
          employee (mirrors the legacy Odoo report). */}
      <SignOffPanel
        documentType="handson"
        employeeId={employeeId}
        perms={perms}
        reloadKey={reloadKey}
        isOwnRecord={isOwnRecord}
      />

      {showCreate && (
        <RecordFormModal
          employeeId={employeeId}
          onClose={() => setShowCreate(false)}
          onSaved={() => {
            // Newest first: clear the search and go to page 1 so the new record shows.
            setSearch("");
            setShowCreate(false);
            refetchList();
          }}
        />
      )}
    </div>
  );
}


function HandsOnCard({
  record,
  perms,
  isOwnRecord,
  archived,
  onChange,
  onDeleted,
}: {
  record: HandsOnRecord;
  perms: Perms;
  isOwnRecord: boolean;
  archived: boolean;
  onChange: (r: HandsOnRecord) => void;
  onDeleted: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [approvalError, setApprovalError] = useState<string | null>(null);

  // Backend blocks approving/rejecting your own record (self-approval guard) —
  // hide the actions here so the buttons don't 403 silently.
  const canApprovePerform = perms.has("approve_perform") && !isOwnRecord;
  const canApproveTrain = perms.has("approve_train") && !isOwnRecord;
  // Your own approved row is edited, not deleted: the edit sends it back for approval.
  const approved = record.state_perform === "approved" || record.state_train === "approved";

  async function doApproval(track: ApprovalTrack, action: ApprovalAction) {
    setBusy(`${track}:${action}`);
    setApprovalError(null);
    try {
      onChange(await applyHandsonApproval(record.id, track, action));
    } catch (e) {
      setApprovalError(
        e instanceof ApiError ? e.message : "Failed to update the approval status",
      );
    } finally {
      setBusy(null);
    }
  }

  async function handleNotify() {
    setBusy("notify");
    try {
      onChange(await notifyTrainer(record.id));
    } finally {
      setBusy(null);
    }
  }

  async function handleDeleteConfirm() {
    setDeleteError(null);
    setBusy("delete");
    try {
      await deleteHandson(record.id);
      setConfirmDeleteOpen(false);
      onDeleted();
    } catch (e) {
      setDeleteError(
        formErrorFrom(e, "Couldn't delete the training record.") ?? "",
      );
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card">
      {/* Header */}
      <div className="flex items-center gap-3 p-4">
        <button
          onClick={() => setExpanded((v) => !v)}
          className="text-muted-foreground hover:text-foreground"
        >
          {expanded ? (
            <ChevronDown className="size-4" />
          ) : (
            <ChevronRight className="size-4" />
          )}
        </button>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-foreground">
            {record.skill?.name ?? "—"}
            <span className="text-muted-foreground"> · {record.species?.name ?? "—"}</span>
          </p>
          <p className="truncate text-xs text-muted-foreground">
            Trainer: {userLabel(record.trainer) ?? "—"}
          </p>
        </div>
        <div className="hidden items-center gap-1.5 sm:flex">
          <span className="text-[10px] uppercase text-muted-foreground">Perform</span>
          <StateBadge state={record.state_perform} />
          <span className="ml-2 text-[10px] uppercase text-muted-foreground">Train</span>
          <StateBadge state={record.state_train} />
        </div>
      </div>

      {expanded && (
        <div className="space-y-4 border-t border-border px-4 py-4">
          {record.description && (
            <p className="text-sm text-muted-foreground">{record.description}</p>
          )}

          {/* Approval tracks */}
          <div className="grid gap-3 sm:grid-cols-2">
            <ApprovalTrackPanel
              label="Competent to Perform"
              state={record.state_perform}
              date={record.date_signed_perform}
              approver={userLabel(record.approver_perform)}
              canApprove={canApprovePerform}
              busy={busy}
              prefix="perform"
              onAction={(a) => doApproval("perform", a)}
            />
            <ApprovalTrackPanel
              label="Competent to Train"
              state={record.state_train}
              date={record.date_signed_train}
              approver={userLabel(record.approver_train)}
              canApprove={canApproveTrain}
              busy={busy}
              prefix="train"
              onAction={(a) => doApproval("train", a)}
            />
          </div>

          {approvalError && (
            <p className="text-xs text-destructive">{approvalError}</p>
          )}

          {/* Practices */}
          <PracticeList
            record={record}
            canAdd={(perms.canUpdate || isOwnRecord) && !archived}
            canEdit={perms.canUpdate || isOwnRecord}
            onChange={onChange}
          />

          {/* Footer actions */}
          <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
            {!record.sent && (
              <Button
                size="xs"
                variant="outline"
                onClick={handleNotify}
                disabled={busy === "notify"}
              >
                <Bell className="size-3" />
                Notify trainer
              </Button>
            )}
            {record.sent && (
              <span className="inline-flex items-center gap-1 text-xs text-emerald-600">
                <CheckCircle2 className="size-3" /> Trainer notified
              </span>
            )}
            <div className="ml-auto flex items-center gap-2">
              {(perms.canUpdate || isOwnRecord) && (
                <Button size="xs" variant="ghost" onClick={() => setEditing(true)}>
                  <Pencil className="size-3" />
                  Edit
                </Button>
              )}
              {(perms.canDelete || (isOwnRecord && !approved)) && (
                <Button
                  size="xs"
                  variant="destructive"
                  onClick={() => setConfirmDeleteOpen(true)}
                  disabled={busy === "delete"}
                >
                  <Trash2 className="size-3" />
                  Delete
                </Button>
              )}
            </div>
          </div>
        </div>
      )}

      {editing && (
        <RecordFormModal
          employeeId={record.employee_id}
          existing={record}
          onClose={() => setEditing(false)}
          onSaved={(rec) => {
            onChange(rec);
            setEditing(false);
          }}
        />
      )}

      <ConfirmDialog
        open={confirmDeleteOpen}
        title="Delete Training Record"
        message="Delete this hands-on training record? This cannot be undone."
        confirmLabel="Delete"
        destructive
        pending={busy === "delete"}
        error={deleteError ? new Error(deleteError) : null}
        onConfirm={handleDeleteConfirm}
        onCancel={() => { setConfirmDeleteOpen(false); setDeleteError(null); }}
      />
    </div>
  );
}

function PracticeList({
  record,
  canAdd,
  canEdit,
  onChange,
}: {
  record: HandsOnRecord;
  canAdd: boolean;
  canEdit: boolean;
  onChange: (r: HandsOnRecord) => void;
}) {
  const formatDate = useHrDate();
  const todayIso = useHrToday();
  const [adding, setAdding] = useState(false);
  const [date, setDate] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [removeId, setRemoveId] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<unknown>(null);

  async function add() {
    if (date && date > todayIso) {
      setError("Date can't be in the future.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await addPractice(record.id, {
        practiced_on: date || null,
        comment: comment || null,
      });
      onChange(updated);
      setDate("");
      setComment("");
      setAdding(false);
      toast("Saved");
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setError(fields.practiced_on ?? formErrorFrom(err));
    } finally {
      setBusy(false);
    }
  }

  async function confirmRemove() {
    if (!removeId) return;
    setRemoving(true);
    setRemoveError(null);
    try {
      await remove(removeId);
      setRemoveId(null);
    } catch (err) {
      setRemoveError(err);
    } finally {
      setRemoving(false);
    }
  }

  async function remove(practiceId: string) {
    onChange(await deletePractice(record.id, practiceId));
  }

  return (
    <div className="rounded-lg border border-border p-3">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-medium text-foreground">Training sessions</p>
        {canAdd && !adding && (
          <Button size="xs" variant="ghost" onClick={() => setAdding(true)}>
            <Plus className="size-3" />
            Add
          </Button>
        )}
      </div>
      {record.practices.length === 0 && !adding && (
        <p className="text-xs text-muted-foreground">No training sessions logged.</p>
      )}
      <ul className="space-y-1.5">
        {record.practices.map((p) => (
          <li
            key={p.id}
            className="flex items-center gap-2 text-xs text-muted-foreground"
          >
            <span className="w-20 shrink-0 text-foreground">{formatDate(p.practiced_on)}</span>
            <span className="flex-1 truncate">{p.comment ?? "—"}</span>
            {canEdit && (
              <button
                onClick={() => { setRemoveError(null); setRemoveId(p.id); }}
                className="text-muted-foreground hover:text-destructive"
                title="Remove session"
                aria-label="Remove session"
              >
                <Trash2 className="size-3" />
              </button>
            )}
          </li>
        ))}
      </ul>
      {adding && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={date}
            max={todayIso}
            onChange={(e) => { setDate(e.target.value); setError(null); }}
            className="h-8 rounded-md border border-input bg-background px-2 text-xs"
          />
          <Input
            placeholder="Comment"
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            className="h-8 flex-1 text-xs"
          />
          <Button size="xs" onClick={add} disabled={busy}>
            {busy && <Loader2 className="size-3 animate-spin" />}
            Save
          </Button>
          <Button size="xs" variant="ghost" onClick={() => { setAdding(false); setError(null); }}>
            Cancel
          </Button>
          {error && <p className="w-full text-xs text-destructive">{error}</p>}
        </div>
      )}
      <ConfirmDialog
        open={removeId !== null}
        title="Remove training session"
        message="Remove this training session from the record?"
        confirmLabel="Remove"
        destructive
        pending={removing}
        error={removeError}
        onConfirm={confirmRemove}
        onCancel={() => setRemoveId(null)}
      />
    </div>
  );
}

// ── Training Sessions Attended ──────────────────────────────────────────────────

function SessionsSection({
  employeeId,
  perms,
  isOwnRecord,
  archived,
}: {
  employeeId: string;
  perms: Perms;
  isOwnRecord: boolean;
  archived: boolean;
}) {
  const qc = useQueryClient();
  const { search, setSearch, q, page, setPage } = useSubListState();
  const [showCreate, setShowCreate] = useState(false);
  // Bumped on any change so the tab-level sign-off re-checks its dirty state.
  const [reloadKey, setReloadKey] = useState(0);
  const bump = () => setReloadKey((k) => k + 1);

  const params = { q: q || undefined, page, size: SUB_LIST_PAGE_SIZE };
  const listKey = queryKeys.hr.sessions.list(employeeId, params);
  const { data, error, isFetching } = useQuery({
    queryKey: listKey,
    queryFn: () => getEmployeeSessions(employeeId, params),
    placeholderData: keepPreviousData,
  });
  useClampPage(page, data?.pages, setPage);

  function upsert(updated: Session) {
    qc.setQueryData<Page<Session>>(listKey, (prev) =>
      prev
        ? { ...prev, items: prev.items.map((s) => (s.id === updated.id ? updated : s)) }
        : prev,
    );
    bump();
  }

  function refetchList() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.sessions.all(employeeId) });
    bump();
  }

  if (error && !data) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-5 text-sm text-destructive">
        {error instanceof ApiError ? error.message : "Failed to load training sessions"}
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  const sessions = data.items;
  // "No sessions yet" and "nothing matches the search" read differently.
  const unfiltered = !q && data.total === 0;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-foreground">
            Training Sessions Attended
          </h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Sessions attended, reviewed by a proctor.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <PrintMenu employeeId={employeeId} documentType="session" />
          {(perms.canCreate || isOwnRecord) && (
            <Button
              size="sm"
              onClick={() => setShowCreate(true)}
              disabled={archived}
              title={archived ? ARCHIVED_EMPLOYEE_REASON : undefined}
            >
              <Plus className="size-3.5" />
              Add session
            </Button>
          )}
        </div>
      </div>

      {unfiltered ? (
        <div className="rounded-xl border border-dashed border-border p-10 text-center">
          <FileText className="mx-auto size-6 text-muted-foreground/40" />
          <p className="mt-2 text-sm text-muted-foreground">
            No training sessions attended yet.
          </p>
        </div>
      ) : (
        <>
          <SubListSearch
            value={search}
            onChange={setSearch}
            placeholder="Search by training, trainer or reviewer"
          />
          {sessions.length === 0 ? (
            <p className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
              No sessions match &ldquo;{q}&rdquo;.
            </p>
          ) : (
            <div className="space-y-3">
              {sessions.map((s) => (
                <SessionCard
                  key={s.id}
                  session={s}
                  perms={perms}
                  isOwnRecord={isOwnRecord}
                  onChange={upsert}
                  onDeleted={refetchList}
                />
              ))}
            </div>
          )}
          <Pager
            page={page}
            pages={data.pages}
            size={SUB_LIST_PAGE_SIZE}
            total={data.total}
            onPage={setPage}
            busy={isFetching}
            noun="sessions"
          />
        </>
      )}

      {/* Tab-level sign-off — the whole Sessions report is signed once per
          employee (mirrors the legacy Odoo report). */}
      <SignOffPanel
        documentType="session"
        employeeId={employeeId}
        perms={perms}
        reloadKey={reloadKey}
        isOwnRecord={isOwnRecord}
      />

      {showCreate && (
        <SessionFormModal
          employeeId={employeeId}
          onClose={() => setShowCreate(false)}
          onSaved={() => {
            // Newest first: clear the search and go to page 1 so the new session shows.
            setSearch("");
            setShowCreate(false);
            refetchList();
          }}
        />
      )}
    </div>
  );
}

function SessionCard({
  session,
  perms,
  isOwnRecord,
  onChange,
  onDeleted,
}: {
  session: Session;
  perms: Perms;
  isOwnRecord: boolean;
  onChange: (s: Session) => void;
  onDeleted: () => void;
}) {
  const formatDate = useHrDate();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [reviewError, setReviewError] = useState<string | null>(null);

  // Backend blocks reviewing your own session (self-approval guard) — hide the
  // actions here so the buttons don't 403 silently.
  const canReview = perms.has("approve_session") && !isOwnRecord;

  async function doReview(action: SessionReviewAction) {
    setBusy(action);
    setReviewError(null);
    try {
      onChange(await reviewSession(session.id, action));
    } catch (e) {
      setReviewError(
        e instanceof ApiError ? e.message : "Failed to update the review status",
      );
    } finally {
      setBusy(null);
    }
  }

  async function handleDeleteConfirm() {
    setDeleteError(null);
    setBusy("delete");
    try {
      await deleteSession(session.id);
      setConfirmDeleteOpen(false);
      onDeleted();
    } catch (e) {
      setDeleteError(
        formErrorFrom(e, "Couldn't delete the training session.") ?? "",
      );
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-foreground">
            {session.training?.name ?? "—"}
          </p>
          <p className="mt-0.5 truncate text-xs text-muted-foreground">
            Attended {formatDate(session.date_attended)}
            {session.trainer_name ? ` · Trainer: ${session.trainer_name}` : ""}
          </p>
          {session.state !== "submitted" && (
            <p className="mt-0.5 truncate text-xs text-muted-foreground">
              Proctor: {userLabel(session.reviewer) ?? "—"}
            </p>
          )}
        </div>
        <StateBadge state={session.state} />
      </div>

      {reviewError && (
        <p className="mt-2 text-xs text-destructive">{reviewError}</p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border pt-3">
        {canReview && (
          <div className="flex flex-wrap gap-1.5">
            {session.state !== "approved" && (
              <Button
                size="xs"
                onClick={() => doReview("reviewed")}
                disabled={busy === "reviewed"}
              >
                Mark reviewed
              </Button>
            )}
            {session.state === "submitted" && (
              <Button
                size="xs"
                variant="destructive"
                onClick={() => doReview("rejected")}
                disabled={busy === "rejected"}
              >
                Reject
              </Button>
            )}
            {session.state !== "submitted" && (
              <Button
                size="xs"
                variant="outline"
                onClick={() => doReview("cancel")}
                disabled={busy === "cancel"}
              >
                Cancel
              </Button>
            )}
          </div>
        )}
        <div className="ml-auto flex items-center gap-2">
          {(perms.canUpdate || isOwnRecord) && (
            <Button size="xs" variant="ghost" onClick={() => setEditing(true)}>
              <Pencil className="size-3" />
              Edit
            </Button>
          )}
          {(perms.canDelete || (isOwnRecord && session.state !== "approved")) && (
            <Button
              size="xs"
              variant="destructive"
              onClick={() => setConfirmDeleteOpen(true)}
              disabled={busy === "delete"}
            >
              <Trash2 className="size-3" />
              Delete
            </Button>
          )}
        </div>
      </div>

      {editing && (
        <SessionFormModal
          employeeId={session.employee_id}
          existing={session}
          onClose={() => setEditing(false)}
          onSaved={(s) => {
            onChange(s);
            setEditing(false);
          }}
        />
      )}

      <ConfirmDialog
        open={confirmDeleteOpen}
        title="Delete Training Session"
        message="Delete this training session? This cannot be undone."
        confirmLabel="Delete"
        destructive
        pending={busy === "delete"}
        error={deleteError ? new Error(deleteError) : null}
        onConfirm={handleDeleteConfirm}
        onCancel={() => { setConfirmDeleteOpen(false); setDeleteError(null); }}
      />
    </div>
  );
}

function SessionFormModal({
  employeeId,
  existing,
  onClose,
  onSaved,
}: {
  employeeId: string;
  existing?: Session;
  onClose: () => void;
  onSaved: (s: Session) => void;
}) {
  const [trainings, setTrainings] = useState<TrainingCatalogItem[]>([]);
  const [optsLoaded, setOptsLoaded] = useState(false);

  const [trainingId, setTrainingId] = useState(existing?.training?.id ?? "");
  const [dateAttended, setDateAttended] = useState(existing?.date_attended ?? "");
  const [trainerName, setTrainerName] = useState(existing?.trainer_name ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const todayIso = useHrToday();

  useEffect(() => {
    getTrainingsList()
      .then((t) => {
        setTrainings(t);
        setOptsLoaded(true);
      })
      .catch(() => setOptsLoaded(true));
  }, []);

  async function submit() {
    const errs: Record<string, string> = {};
    if (!trainingId) errs.training_id = "Training is required.";
    if (dateAttended && dateAttended > todayIso) {
      errs.date_attended = "Date attended can't be in the future.";
    }
    if (Object.keys(errs).length > 0) {
      setFieldErrors(errs);
      return;
    }
    setBusy(true);
    setError(null);
    setFieldErrors({});
    try {
      const s = existing
        ? await updateSession(existing.id, {
            training_id: trainingId,
            date_attended: dateAttended || null,
            trainer_name: trainerName || null,
          })
        : await createSession(employeeId, {
            training_id: trainingId,
            date_attended: dateAttended || null,
            trainer_name: trainerName || null,
          });
      toast("Saved");
      onSaved(s);
    } catch (e) {
      setFieldErrors(fieldErrorsFrom(e));
      setError(formErrorFrom(e));
    } finally {
      setBusy(false);
    }
  }

  const selectClass =
    "w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring";

  return (
    <Modal open onClose={onClose} title={existing ? "Edit training session" : "Add training session"}>
      {!optsLoaded ? (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="size-5 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <div className="space-y-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">
              Training
            </label>
            <SearchableSelect
              value={trainingId}
              onChange={(v) => { setTrainingId(v); setFieldErrors((f) => clearField(f, "training_id")); }}
              placeholder="Select a training…"
              options={trainings.map((t) => ({ value: t.id, label: t.name }))}
            />
            {fieldErrors.training_id && <p className="mt-1 text-xs text-destructive">{fieldErrors.training_id}</p>}
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">
              Date attended
            </label>
            <input
              type="date"
              value={dateAttended}
              max={todayIso}
              onChange={(e) => { setDateAttended(e.target.value); setFieldErrors((f) => clearField(f, "date_attended")); }}
              className={selectClass}
            />
            {fieldErrors.date_attended && <p className="mt-1 text-xs text-destructive">{fieldErrors.date_attended}</p>}
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">
              Name of trainer
            </label>
            <Input
              value={trainerName}
              onChange={(e) => { setTrainerName(e.target.value); setFieldErrors((f) => clearField(f, "trainer_name")); }}
              placeholder="e.g. Stericycle"
              maxLength={255}
            />
            {fieldErrors.trainer_name && <p className="mt-1 text-xs text-destructive">{fieldErrors.trainer_name}</p>}
          </div>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button size="sm" onClick={submit} disabled={busy}>
              {busy && <Loader2 className="size-3 animate-spin" />}
              {existing ? "Save" : "Create"}
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

function RecordFormModal({
  employeeId,
  existing,
  onClose,
  onSaved,
}: {
  employeeId: string;
  existing?: HandsOnRecord;
  onClose: () => void;
  onSaved: (rec: HandsOnRecord) => void;
}) {
  const [skills, setSkills] = useState<TrainingCatalogItem[]>([]);
  const [species, setSpecies] = useState<TrainingCatalogItem[]>([]);
  const [trainers, setTrainers] = useState<TrainerOption[]>([]);
  const [optsLoaded, setOptsLoaded] = useState(false);

  const [skillId, setSkillId] = useState(existing?.skill?.id ?? "");
  const [speciesId, setSpeciesId] = useState(existing?.species?.id ?? "");
  const [trainerId, setTrainerId] = useState(existing?.trainer?.id ?? "");
  const [description, setDescription] = useState(existing?.description ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const clearErr = (field: string) => setFieldErrors((f) => clearField(f, field));

  useEffect(() => {
    (async () => {
      const [sk, sp, trainerOpts] = await Promise.all([
        getTrainingSkills(),
        getSpeciesList(),
        getTrainerOptions(),
      ]);
      setSkills(sk);
      setSpecies(sp);
      setTrainers(
        trainerOpts.map((t) => ({
          userId: t.user_id,
          label: displayName(t.first_name, t.last_name, t.preferred_name),
        })),
      );
      setOptsLoaded(true);
    })().catch(() => setOptsLoaded(true));
  }, []);

  async function submit() {
    // List every missing field at once (QA CB-18).
    const errs: Record<string, string> = {};
    if (!skillId) errs.skill_id = "Skill is required.";
    if (!speciesId) errs.species_id = "Species is required.";
    if (!existing && !trainerId) errs.trainer_id = "Trainer is required.";
    if (Object.keys(errs).length > 0) {
      setFieldErrors(errs);
      return;
    }
    setBusy(true);
    setError(null);
    setFieldErrors({});
    try {
      const rec = existing
        ? await updateHandson(existing.id, {
            skill_id: skillId,
            species_id: speciesId,
            ...(trainerId ? { trainer_id: trainerId } : {}),
            description: description || null,
          })
        : await createHandson(employeeId, {
            skill_id: skillId,
            species_id: speciesId,
            trainer_id: trainerId,
            description: description || null,
          });
      toast("Saved");
      onSaved(rec);
    } catch (e) {
      setFieldErrors(fieldErrorsFrom(e));
      setError(formErrorFrom(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={existing ? "Edit training record" : "Add training record"}>
      {!optsLoaded ? (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="size-5 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <div className="space-y-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">Skill</label>
            <SearchableSelect
              value={skillId}
              onChange={(v) => { setSkillId(v); clearErr("skill_id"); }}
              options={skills.map((s) => ({ value: s.id, label: s.name }))}
              placeholder="Select a skill…"
            />
            {fieldErrors.skill_id && <p className="mt-1 text-xs text-destructive">{fieldErrors.skill_id}</p>}
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">Species</label>
            <SearchableSelect
              value={speciesId}
              onChange={(v) => { setSpeciesId(v); clearErr("species_id"); }}
              options={species.map((s) => ({ value: s.id, label: s.name }))}
              placeholder="Select a species…"
            />
            {fieldErrors.species_id && <p className="mt-1 text-xs text-destructive">{fieldErrors.species_id}</p>}
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">Trainer</label>
            <SearchableSelect
              value={trainerId}
              onChange={(v) => { setTrainerId(v); clearErr("trainer_id"); }}
              options={trainers.map((t) => ({ value: t.userId, label: t.label }))}
              placeholder="Select a trainer…"
              searchPlaceholder="Search trainers…"
            />
            {fieldErrors.trainer_id && <p className="mt-1 text-xs text-destructive">{fieldErrors.trainer_id}</p>}
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">
              Description
            </label>
            <textarea
              value={description}
              onChange={(e) => { setDescription(e.target.value); clearErr("description"); }}
              rows={3}
              className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            />
          </div>
          {error && <p className="text-xs text-destructive">{error}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button size="sm" onClick={submit} disabled={busy}>
              {busy && <Loader2 className="size-3 animate-spin" />}
              {existing ? "Save" : "Create"}
            </Button>
          </div>
        </div>
      )}
    </Modal>
  );
}

