"use client";

/**
 * The photo strip at the top of a student's record: the photo, Upload,
 * Take photo (a phone opens its camera), Remove, and the student's ID card.
 * Each change saves at once and writes a note on the student's thread.
 */

import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { GhostButton } from "@/components/erp";
import { openPdf } from "@/components/exams/files";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  PHOTO_ACCEPT,
  STUDENT_RES_MODEL,
  fetchStudentIdCard,
  photoFileProblem,
  refreshChatter,
  removeStudentPhoto,
  uploadStudentPhoto,
  type Student,
} from "@/lib/school";

import { StudentPhoto } from "./StudentPhoto";

export function StudentPhotoPanel({ student }: { student: Student }) {
  const qc = useQueryClient();
  const pickRef = useRef<HTMLInputElement>(null);
  const cameraRef = useRef<HTMLInputElement>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [cardError, setCardError] = useState<string | null>(null);
  const [cardBusy, setCardBusy] = useState(false);
  const hasPhoto = Boolean(student.photo_version);

  const done = (saved: Student, message: string) => {
    qc.setQueryData(queryKeys.school.students.detail(student.id), saved);
    void qc.invalidateQueries({ queryKey: queryKeys.school.students.all() });
    void qc.invalidateQueries({ queryKey: queryKeys.school.classes.all() });
    refreshChatter(STUDENT_RES_MODEL, student.id);
    toast(message);
  };

  const upload = useMutation({
    mutationFn: (file: File) => uploadStudentPhoto(student.id, file, file.name),
    onSuccess: (saved) => {
      setProblem(null);
      done(saved, hasPhoto ? "Photo replaced" : "Photo added");
    },
    // The server names the `file` field; nothing else on this strip owns it.
    onError: (err) =>
      setProblem(fieldErrorsFrom(err).file ?? formErrorFrom(err, "Couldn't save the photo.")),
  });

  const remove = useMutation({
    mutationFn: () => removeStudentPhoto(student.id),
    onSuccess: (saved) => {
      setConfirmRemove(false);
      done(saved, "Photo removed");
    },
  });

  const onPicked = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const why = photoFileProblem(file);
    if (why) {
      setProblem(why);
      return;
    }
    upload.mutate(file);
  };

  const printCard = async () => {
    setCardError(null);
    setCardBusy(true);
    try {
      await openPdf(() => fetchStudentIdCard(student.id));
    } catch (err) {
      setCardError(formErrorFrom(err, "Couldn't make the ID card."));
    } finally {
      setCardBusy(false);
    }
  };

  const busy = upload.isPending || remove.isPending;

  return (
    <div className="mx-6 mt-6 flex flex-wrap items-center gap-4 rounded-lg border bg-card px-4 py-3">
      <StudentPhoto
        studentId={student.id}
        name={student.full_name}
        version={student.photo_version}
        size="lg"
      />
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-sm text-muted-foreground">
          {hasPhoto
            ? "Shown on registers, report cards, the ID card and the family portal."
            : "No photo yet. A photo shows on registers, report cards, the ID card and the family portal."}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <PermissionGate appId="school" action="update">
            <input
              ref={pickRef}
              type="file"
              accept={PHOTO_ACCEPT}
              className="hidden"
              onChange={onPicked}
              data-testid="photo-file"
            />
            <input
              ref={cameraRef}
              type="file"
              accept="image/*"
              capture="user"
              className="hidden"
              onChange={onPicked}
              data-testid="photo-camera"
            />
            <GhostButton onClick={() => pickRef.current?.click()} disabled={busy}>
              {upload.isPending ? "Saving…" : hasPhoto ? "Replace photo" : "Upload photo"}
            </GhostButton>
            <GhostButton
              onClick={() => cameraRef.current?.click()}
              disabled={busy}
              title="On a phone or tablet this opens the camera"
            >
              Take photo
            </GhostButton>
            {hasPhoto && (
              <GhostButton onClick={() => setConfirmRemove(true)} disabled={busy}>
                Remove
              </GhostButton>
            )}
          </PermissionGate>
          <GhostButton onClick={printCard} disabled={cardBusy}>
            {cardBusy ? "Making card…" : "ID card"}
          </GhostButton>
        </div>
        {problem && <p className="text-xs text-destructive">{problem}</p>}
        {cardError && <p className="text-xs text-destructive">{cardError}</p>}
      </div>
      <ConfirmDialog
        open={confirmRemove}
        title="Remove the photo?"
        message={`${student.full_name}'s photo will be deleted. Registers, report cards and the ID card will show initials instead.`}
        confirmLabel="Remove photo"
        destructive
        pending={remove.isPending}
        error={remove.error ? formErrorFrom(remove.error, "Couldn't remove the photo.") : null}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmRemove(false)}
      />
    </div>
  );
}
