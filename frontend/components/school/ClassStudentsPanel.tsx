"use client";

/**
 * A class's students: who is in it now (and, on request, who was), with the
 * actions that move them: add, move to another class this year, take off,
 * delete a mistaken enrollment, and end-of-year promotion for the ticked rows.
 *
 * Every per-row confirmation is held here, by row id, rather than inside the
 * row: a Modal renders a <div>, which can't sit inside <tbody>.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { openPdf } from "@/components/exams/files";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  ErpTextarea,
  Field,
  GhostButton,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  CLASS_RES_MODEL,
  ENROLLMENT_STATUS_LABELS,
  GENDER_LABELS,
  MAX_LEN,
  deleteEnrollment,
  endEnrollment,
  fetchAcademicYear,
  fetchClassIdCards,
  fetchClassOptions,
  fetchClassStudents,
  moveEnrollment,
  refreshChatter,
  type ClassStudent,
  type SchoolClass,
} from "@/lib/school";

import { ClassFieldError } from "./ClassFailureList";
import { StudentPhoto } from "./StudentPhoto";
import { EnrollStudentsDialog } from "./EnrollStudentsDialog";
import { PromoteDialog } from "./PromoteDialog";

export function useClassInvalidation(classId: string) {
  const queryClient = useQueryClient();
  return () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.classes.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.students.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.years() });
    refreshChatter(CLASS_RES_MODEL, classId);
  };
}

export function ClassStudentsPanel({ schoolClass }: { schoolClass: SchoolClass }) {
  const perms = useAppPermissions("school");
  const { formatDate } = useSettings();
  const invalidate = useClassInvalidation(schoolClass.id);

  const [showPast, setShowPast] = useState(false);
  const [cardsBusy, setCardsBusy] = useState(false);
  const [cardsError, setCardsError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [enrollOpen, setEnrollOpen] = useState(false);
  const [promoteOpen, setPromoteOpen] = useState(false);
  const [moveTarget, setMoveTarget] = useState<ClassStudent | null>(null);
  const [takeOffTarget, setTakeOffTarget] = useState<ClassStudent | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ClassStudent | null>(null);
  const [takeOffReason, setTakeOffReason] = useState("");

  const { data: rows = [], isLoading } = useQuery({
    queryKey: queryKeys.school.classes.students(schoolClass.id, showPast),
    queryFn: () => fetchClassStudents(schoolClass.id, showPast),
  });
  const { data: year } = useQuery({
    queryKey: queryKeys.school.year(schoolClass.academic_year.id),
    queryFn: () => fetchAcademicYear(schoolClass.academic_year.id),
  });

  const activeRows = rows.filter((r) => r.status === "active");
  const selectedActive = activeRows.filter((r) => selected.has(r.student_id));
  const allActiveSelected =
    activeRows.length > 0 && activeRows.every((r) => selected.has(r.student_id));

  const toggleAll = () =>
    setSelected(allActiveSelected ? new Set() : new Set(activeRows.map((r) => r.student_id)));
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const takeOff = useMutation({
    mutationFn: (row: ClassStudent) =>
      endEnrollment(row.enrollment_id, { notes: takeOffReason.trim() || null }),
    onSuccess: (_, row) => {
      toast(`${row.full_name} taken off ${schoolClass.name}`);
      setTakeOffTarget(null);
      setTakeOffReason("");
      invalidate();
    },
  });

  const remove = useMutation({
    mutationFn: (row: ClassStudent) => deleteEnrollment(row.enrollment_id),
    onSuccess: (_, row) => {
      toast(`Enrollment of ${row.full_name} deleted`);
      setDeleteTarget(null);
      invalidate();
    },
  });

  const capacityNote =
    schoolClass.capacity != null
      ? `${schoolClass.student_count} of ${schoolClass.capacity} places taken`
      : `${schoolClass.student_count} student${schoolClass.student_count === 1 ? "" : "s"}`;
  const full = schoolClass.capacity != null && schoolClass.student_count >= schoolClass.capacity;

  const printCards = async () => {
    setCardsError(null);
    setCardsBusy(true);
    try {
      await openPdf(() => fetchClassIdCards(schoolClass.id));
    } catch (err) {
      setCardsError(formErrorFrom(err, "Couldn't make the ID cards."));
    } finally {
      setCardsBusy(false);
    }
  };

  return (
    <section className="border-t border-border px-6 py-6">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold">Students</h2>
          <p className="text-xs text-muted-foreground">{capacityNote}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CheckField label="Show past students" checked={showPast} onChange={setShowPast} />
          <GhostButton
            onClick={printCards}
            disabled={cardsBusy || activeRows.length === 0}
            title={
              activeRows.length === 0
                ? `${schoolClass.name} has no students to print cards for`
                : "An A4 sheet of ID cards, ten to a page"
            }
          >
            {cardsBusy ? "Making cards…" : "ID cards"}
          </GhostButton>
          {perms.canUpdate && (
            <GhostButton
              onClick={() => setPromoteOpen(true)}
              disabled={selectedActive.length === 0}
              title={
                selectedActive.length === 0
                  ? "Tick the students to promote first"
                  : `Promote ${selectedActive.length} student${selectedActive.length === 1 ? "" : "s"}`
              }
            >
              Promote… {selectedActive.length > 0 && `(${selectedActive.length})`}
            </GhostButton>
          )}
          {perms.canCreate && (
            <PrimaryButton
              onClick={() => setEnrollOpen(true)}
              disabled={full}
              title={full ? `${schoolClass.name} is full` : undefined}
            >
              Add students
            </PrimaryButton>
          )}
        </div>
      </div>

      {cardsError && <p className="mb-2 text-xs text-destructive">{cardsError}</p>}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
            <tr>
              {perms.canUpdate && (
                <th className="w-10 px-3 py-2">
                  <input
                    type="checkbox"
                    checked={allActiveSelected}
                    onChange={toggleAll}
                    disabled={activeRows.length === 0}
                    aria-label="Select all current students"
                    className="size-3.5 cursor-pointer"
                  />
                </th>
              )}
              <th className="px-3 py-2 font-medium">No.</th>
              <th className="px-3 py-2 font-medium">Name</th>
              <th className="px-3 py-2 font-medium">Gender</th>
              <th className="px-3 py-2 font-medium">Enrolled on</th>
              {showPast && <th className="px-3 py-2 font-medium">Status</th>}
              {showPast && <th className="px-3 py-2 font-medium">Ended on</th>}
              <th className="px-3 py-2 text-right font-medium">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const active = row.status === "active";
              return (
                <tr key={row.enrollment_id} className="border-t border-border">
                  {perms.canUpdate && (
                    <td className="px-3 py-2">
                      {active && (
                        <input
                          type="checkbox"
                          checked={selected.has(row.student_id)}
                          onChange={() => toggleOne(row.student_id)}
                          aria-label={`Select ${row.full_name}`}
                          className="size-3.5 cursor-pointer"
                        />
                      )}
                    </td>
                  )}
                  <td className="px-3 py-2 font-mono text-xs">{row.student_number}</td>
                  <td className="max-w-[16rem] px-3 py-2" title={row.full_name}>
                    <Link
                      href={`/school/students/${row.student_id}`}
                      className="flex min-w-0 items-center gap-2 text-primary underline-offset-2 hover:underline"
                    >
                      <StudentPhoto
                        studentId={row.student_id}
                        name={row.full_name}
                        version={row.photo_version}
                        size="xs"
                      />
                      <span className="truncate">{row.full_name}</span>
                    </Link>
                  </td>
                  <td className="px-3 py-2">{row.gender ? GENDER_LABELS[row.gender] : "—"}</td>
                  <td className="px-3 py-2">{formatDate(row.enrolled_on)}</td>
                  {showPast && (
                    <td className="px-3 py-2">
                      <StatusPill tone={active ? "good" : "neutral"}>
                        {ENROLLMENT_STATUS_LABELS[row.status]}
                      </StatusPill>
                    </td>
                  )}
                  {showPast && (
                    <td className="px-3 py-2">{row.ended_on ? formatDate(row.ended_on) : "—"}</td>
                  )}
                  <td className="px-3 py-2">
                    <div className="flex justify-end gap-3 text-xs">
                      {active && perms.canUpdate && (
                        <>
                          <button
                            type="button"
                            className="text-primary hover:underline"
                            onClick={() => setMoveTarget(row)}
                          >
                            Move class
                          </button>
                          <button
                            type="button"
                            className="text-primary hover:underline"
                            onClick={() => {
                              takeOff.reset();
                              setTakeOffReason("");
                              setTakeOffTarget(row);
                            }}
                          >
                            Take off class
                          </button>
                        </>
                      )}
                      {perms.canDelete && (
                        <button
                          type="button"
                          className="text-destructive hover:underline"
                          onClick={() => {
                            remove.reset();
                            setDeleteTarget(row);
                          }}
                        >
                          Delete
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={8} className="px-3 py-6 text-center text-muted-foreground">
                  {isLoading
                    ? "Loading students…"
                    : showPast
                      ? "No student has been in this class."
                      : "No students in this class yet."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {enrollOpen && (
        <EnrollStudentsDialog
          schoolClass={schoolClass}
          year={year}
          onClose={() => setEnrollOpen(false)}
          onDone={invalidate}
        />
      )}

      {promoteOpen && (
        <PromoteDialog
          schoolClass={schoolClass}
          students={selectedActive}
          onClose={() => setPromoteOpen(false)}
          onDone={() => {
            setSelected(new Set());
            invalidate();
          }}
        />
      )}

      {moveTarget && (
        <ClassMoveDialog
          key={moveTarget.enrollment_id}
          schoolClass={schoolClass}
          row={moveTarget}
          minDate={moveTarget.enrolled_on}
          maxDate={year?.end_date}
          onClose={() => setMoveTarget(null)}
          onDone={invalidate}
        />
      )}

      <ConfirmDialog
        open={takeOffTarget !== null}
        title={`Take ${takeOffTarget?.full_name ?? ""} off ${schoolClass.name}?`}
        message={
          <div className="space-y-3">
            <p>
              The enrollment ends today and is kept in the student&apos;s class history as
              &ldquo;Left school&rdquo;. To move them to another class this year, use Move
              class instead; if they have left the school, change their status on the student
              record.
            </p>
            <Field label="Reason (optional)">
              <ErpTextarea
                rows={2}
                maxLength={MAX_LEN.enrollmentNotes}
                value={takeOffReason}
                onChange={(e) => setTakeOffReason(e.target.value)}
              />
            </Field>
          </div>
        }
        confirmLabel="Take off class"
        destructive
        pending={takeOff.isPending}
        error={takeOff.error ?? undefined}
        onConfirm={() => takeOffTarget && takeOff.mutate(takeOffTarget)}
        onCancel={() => setTakeOffTarget(null)}
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        title={`Delete this enrollment of ${deleteTarget?.full_name ?? ""}?`}
        message="Only for an enrollment entered by mistake: it is removed from the student's class history (the deletion itself is logged on the student's audit trail). A student who really left the class should be taken off it or moved instead, so the history stays."
        confirmLabel="Delete enrollment"
        destructive
        pending={remove.isPending}
        error={remove.error ?? undefined}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget)}
        onCancel={() => setDeleteTarget(null)}
      />
    </section>
  );
}

function ClassMoveDialog({
  schoolClass,
  row,
  minDate,
  maxDate,
  onClose,
  onDone,
}: {
  schoolClass: SchoolClass;
  row: ClassStudent;
  minDate: string;
  maxDate?: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const [targetId, setTargetId] = useState("");
  const [movedOn, setMovedOn] = useState(() =>
    maxDate && today > maxDate ? maxDate : today < minDate ? minDate : today,
  );
  const [errors, setErrors] = useState<FieldErrors>({});

  const { data: options = [] } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: schoolClass.academic_year.id }),
    queryFn: () => fetchClassOptions({ academic_year_id: schoolClass.academic_year.id, limit: 200 }),
  });
  const targetOptions = useMemo(
    () =>
      options
        .filter((o) => o.id !== schoolClass.id)
        .map((o) => ({
          value: o.id,
          label: `${o.name} (${o.student_count}${o.capacity != null ? ` of ${o.capacity}` : ""})`,
        })),
    [options, schoolClass.id],
  );

  const move = useMutation({
    mutationFn: () =>
      moveEnrollment(row.enrollment_id, { target_class_id: targetId, moved_on: movedOn || null }),
    onSuccess: () => {
      const target = options.find((o) => o.id === targetId);
      toast(`${row.full_name} moved to ${target?.name ?? "the new class"}`);
      onDone();
      onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (!targetId) next.target_class_id = "Target class is required.";
    if (!movedOn) next.moved_on = "Moved on is required.";
    setErrors(next);
    if (Object.keys(next).length === 0) move.mutate();
  };

  const bannerError = move.error ? formErrorFrom(move.error, "Couldn't move the student.") : null;

  return (
    <Modal open onClose={onClose} title={`Move ${row.full_name}`} maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Moves the student to another class in {schoolClass.academic_year.name}. Their time in{" "}
          {schoolClass.name}{" "}ends on the same day and stays in their history as &ldquo;Moved
          class&rdquo;.
        </p>
        <Field label="Move to" required>
          <SearchableSelect
            value={targetId}
            onChange={(v) => {
              setTargetId(v);
              setErrors((p) => clearField(p, "target_class_id"));
            }}
            options={targetOptions}
            placeholder={targetOptions.length ? "Choose a class" : "No other class this year"}
            searchPlaceholder="Search classes…"
          />
          <ClassFieldError message={errors.target_class_id} />
        </Field>
        <Field label="Moved on" required>
          <ErpInput
            type="date"
            min={minDate}
            max={maxDate}
            value={movedOn}
            onChange={(e) => {
              setMovedOn(e.target.value);
              setErrors((p) => clearField(p, "moved_on"));
            }}
          />
          <ClassFieldError message={errors.moved_on} />
        </Field>
        {bannerError && (
          <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {bannerError}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose}>Cancel</GhostButton>
          <PrimaryButton onClick={submit} disabled={move.isPending}>
            {move.isPending ? "Moving…" : "Move"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
