"use client";

/**
 * Every class the student has been in, newest first, as the server orders it.
 * Read-only: enrolling, moving and promoting happen on the class page, where
 * the whole class is in view.
 */

import Link from "next/link";

import { ListTable, StatusPill, Td, Th, Tr } from "@/components/erp";
import { ENROLLMENT_STATUS_LABELS, type EnrollmentStatus, type Student } from "@/lib/school";

const TONE: Record<EnrollmentStatus, "good" | "neutral" | "info" | "warn"> = {
  active: "good",
  promoted: "info",
  completed: "info",
  repeated: "warn",
  moved: "neutral",
  left: "neutral",
};

export function StudentClassesPanel({
  student,
  formatDate,
}: {
  student: Student;
  formatDate: (iso: string) => string;
}) {
  if (student.enrollments.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        {student.status === "active"
          ? "Not in a class yet. Open a class under Classes to add the student to it."
          : "This student was never placed in a class."}
      </p>
    );
  }

  return (
    <ListTable
      head={
        <>
          <Th>Class</Th>
          <Th>Academic year</Th>
          <Th>Grade level</Th>
          <Th>Status</Th>
          <Th>Enrolled on</Th>
          <Th>Ended on</Th>
          <Th>Notes</Th>
        </>
      }
    >
      {student.enrollments.map((e) => (
        <Tr key={e.id}>
          <Td>
            <Link
              href={`/school/classes/${e.class_id}`}
              className="font-medium text-foreground underline-offset-2 hover:underline"
            >
              {e.class_name}
            </Link>
          </Td>
          <Td>{e.academic_year}</Td>
          <Td>{e.grade_level}</Td>
          <Td>
            <StatusPill tone={TONE[e.status]}>{ENROLLMENT_STATUS_LABELS[e.status]}</StatusPill>
          </Td>
          <Td className="tabular-nums">{formatDate(e.enrolled_on)}</Td>
          <Td className="tabular-nums">{e.ended_on ? formatDate(e.ended_on) : "—"}</Td>
          <Td className="max-w-xs truncate text-muted-foreground" title={e.notes ?? undefined}>
            {e.notes || "—"}
          </Td>
        </Tr>
      ))}
    </ListTable>
  );
}
