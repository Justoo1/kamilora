"use client";

import { useEffect, useState } from "react";
import {
  Bell,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileText,
  Loader2,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { ApiError } from "@/lib/api-client";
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
  type CurriculumRecord,
  type TrainingCatalogItem,
  addCurriculumSession,
  applyCurriculumApproval,
  createCurriculum,
  deleteCurriculum,
  deleteCurriculumSession,
  displayName,
  getCurriculumSkills,
  getEmployeeCurriculum,
  getTrainerOptions,
  notifyCurriculumTrainer,
  updateCurriculum,
  ARCHIVED_EMPLOYEE_REASON,
  userLabel,
} from "@/lib/hr";
import { ArchivedNotice } from "@/components/hr/TrainingTab";

interface TrainerOption {
  userId: string;
  label: string;
}

/**
 * Top-level Curriculum tab. Record management is gated on hr_training, but
 * approvals/sign-off are a separated duty under hr_curriculum (approverPerms).
 */
export function CurriculumTab({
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
  const approverPerms = useAppPermissions("hr_curriculum");

  const [records, setRecords] = useState<CurriculumRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const bump = () => setReloadKey((k) => k + 1);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await getEmployeeCurriculum(employeeId);
        if (!cancelled) {
          setRecords(data);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) {
          setError(e instanceof ApiError ? e.message : "Failed to load curriculum");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [employeeId]);

  function upsert(updated: CurriculumRecord) {
    setRecords((prev) =>
      prev ? prev.map((r) => (r.id === updated.id ? updated : r)) : prev,
    );
    bump();
  }

  if (error) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-5 text-sm text-destructive">
        {error}
      </div>
    );
  }

  if (records === null) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {archived && <ArchivedNotice />}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Curriculum</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Skill competency records with Perform/Train sign-off.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <PrintMenu employeeId={employeeId} documentType="curriculum" />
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

      {records.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border p-10 text-center">
          <FileText className="mx-auto size-6 text-muted-foreground/40" />
          <p className="mt-2 text-sm text-muted-foreground">
            No curriculum records yet.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {records.map((rec) => (
            <CurriculumCard
              key={rec.id}
              record={rec}
              perms={perms}
              approverPerms={approverPerms}
              isOwnRecord={isOwnRecord}
              archived={archived}
              onChange={upsert}
              onDeleted={() => {
                setRecords((prev) => prev?.filter((r) => r.id !== rec.id) ?? prev);
                bump();
              }}
            />
          ))}
        </div>
      )}

      <SignOffPanel
        documentType="curriculum"
        employeeId={employeeId}
        perms={perms}
        approverPerms={approverPerms}
        reloadKey={reloadKey}
        isOwnRecord={isOwnRecord}
      />

      {showCreate && (
        <CurriculumFormModal
          employeeId={employeeId}
          onClose={() => setShowCreate(false)}
          onSaved={(rec) => {
            setRecords((prev) => (prev ? [rec, ...prev] : [rec]));
            setShowCreate(false);
            bump();
          }}
        />
      )}
    </div>
  );
}

function CurriculumCard({
  record,
  perms,
  approverPerms,
  isOwnRecord,
  archived,
  onChange,
  onDeleted,
}: {
  record: CurriculumRecord;
  perms: Perms;
  approverPerms: Perms;
  isOwnRecord: boolean;
  archived: boolean;
  onChange: (r: CurriculumRecord) => void;
  onDeleted: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const canApprovePerform = approverPerms.has("approve_perform");
  const canApproveTrain = approverPerms.has("approve_train");
  // Your own approved row is edited, not deleted: the edit sends it back for approval.
  const approved = record.state_perform === "approved" || record.state_train === "approved";

  async function doApproval(track: ApprovalTrack, action: ApprovalAction) {
    setBusy(`${track}:${action}`);
    try {
      onChange(await applyCurriculumApproval(record.id, track, action));
    } catch {
      /* surfaced inline via the unchanged state */
    } finally {
      setBusy(null);
    }
  }

  async function handleNotify() {
    setBusy("notify");
    try {
      onChange(await notifyCurriculumTrainer(record.id));
    } finally {
      setBusy(null);
    }
  }

  async function handleDeleteConfirm() {
    setDeleteError(null);
    setBusy("delete");
    try {
      await deleteCurriculum(record.id);
      setConfirmDeleteOpen(false);
      onDeleted();
    } catch (e) {
      setDeleteError(
        formErrorFrom(e, "Couldn't delete the curriculum record.") ?? "",
      );
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card">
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

          <CurriculumSessionList
            record={record}
            canEdit={perms.canUpdate || isOwnRecord}
            canAdd={(perms.canUpdate || isOwnRecord) && !archived}
            onChange={onChange}
          />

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
        <CurriculumFormModal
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
        title="Delete Curriculum Record"
        message="Delete this curriculum record? This cannot be undone."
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

function CurriculumSessionList({
  record,
  canEdit,
  canAdd,
  onChange,
}: {
  record: CurriculumRecord;
  canEdit: boolean;
  canAdd: boolean;
  onChange: (r: CurriculumRecord) => void;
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
      const updated = await addCurriculumSession(record.id, {
        session_date: date || null,
        comment: comment || null,
      });
      onChange(updated);
      setDate("");
      setComment("");
      setAdding(false);
      toast("Saved");
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setError(fields.session_date ?? formErrorFrom(err));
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

  async function remove(sessionId: string) {
    onChange(await deleteCurriculumSession(record.id, sessionId));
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
      {record.sessions.length === 0 && !adding && (
        <p className="text-xs text-muted-foreground">No training sessions logged.</p>
      )}
      <ul className="space-y-1.5">
        {record.sessions.map((s) => (
          <li
            key={s.id}
            className="flex items-center gap-2 text-xs text-muted-foreground"
          >
            <span className="w-20 shrink-0 text-foreground">{formatDate(s.session_date)}</span>
            <span className="flex-1 truncate">{s.comment ?? "—"}</span>
            {canEdit && (
              <button
                onClick={() => { setRemoveError(null); setRemoveId(s.id); }}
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

function CurriculumFormModal({
  employeeId,
  existing,
  onClose,
  onSaved,
}: {
  employeeId: string;
  existing?: CurriculumRecord;
  onClose: () => void;
  onSaved: (rec: CurriculumRecord) => void;
}) {
  const [skills, setSkills] = useState<TrainingCatalogItem[]>([]);
  const [trainers, setTrainers] = useState<TrainerOption[]>([]);
  const [optsLoaded, setOptsLoaded] = useState(false);

  const [skillId, setSkillId] = useState(existing?.skill?.id ?? "");
  const [trainerId, setTrainerId] = useState(existing?.trainer?.id ?? "");
  const [description, setDescription] = useState(existing?.description ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const clearErr = (field: string) => setFieldErrors((f) => clearField(f, field));

  useEffect(() => {
    (async () => {
      const [sk, trainerOpts] = await Promise.all([
        getCurriculumSkills(),
        getTrainerOptions(),
      ]);
      setSkills(sk);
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
    const errs: Record<string, string> = {};
    if (!skillId) errs.skill_id = "Skill is required.";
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
        ? await updateCurriculum(existing.id, {
            skill_id: skillId,
            ...(trainerId ? { trainer_id: trainerId } : {}),
            description: description || null,
          })
        : await createCurriculum(employeeId, {
            skill_id: skillId,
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
    <Modal open onClose={onClose} title={existing ? "Edit curriculum record" : "Add curriculum record"}>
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
              onChange={(e) => setDescription(e.target.value)}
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
