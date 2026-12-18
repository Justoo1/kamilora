"use client";

/**
 * One student as downloaded to this device (`/offline/students/view?id=`),
 * read-only: profile, the class they are in today, guardians with links to
 * call or write, and medical notes.
 */

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { FormSection, ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useSettings } from "@/context/settings-context";
import { todayIn } from "@/lib/offline/roster";
import type { OfflineGuardian, OfflineStudent, SchoolBundle } from "@/lib/offline/types";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import { RELATIONSHIP_LABELS, type GuardianRelationship } from "@/lib/school";

import { DeviceLoading, DeviceReadError, NothingDownloaded, classHref, classesOn } from "./common";
import { genderLabel, statusLabel, statusTone } from "./OfflineStudents";
import { StudentPhoto } from "@/components/school/StudentPhoto";

const NONE = <span className="text-muted-foreground">—</span>;

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 break-words text-sm text-foreground">{children}</dd>
    </div>
  );
}

function Tel({ number }: { number: string | null }) {
  if (!number) return NONE;
  return (
    <a href={`tel:${number.replace(/\s+/g, "")}`} className="text-primary underline-offset-2 hover:underline">
      {number}
    </a>
  );
}

function Mail({ address }: { address: string | null }) {
  if (!address) return NONE;
  return (
    <a href={`mailto:${address}`} className="break-all text-primary underline-offset-2 hover:underline">
      {address}
    </a>
  );
}

const relationship = (r: string) => RELATIONSHIP_LABELS[r as GuardianRelationship] ?? r;

function Guardians({ guardians }: { guardians: OfflineGuardian[] }) {
  if (guardians.length === 0) {
    return <p className="text-sm text-muted-foreground">No guardian was downloaded for this student.</p>;
  }
  const ordered = [...guardians].sort(
    (a, b) => Number(b.is_primary) - Number(a.is_primary) || a.name.localeCompare(b.name),
  );
  return (
    <div className="overflow-x-auto">
      <ListTable
        minWidth="min-w-[760px]"
        head={
          <>
            <Th>Name</Th>
            <Th>Relationship</Th>
            <Th>Mobile</Th>
            <Th>Phone</Th>
            <Th>Email</Th>
            <Th>Flags</Th>
          </>
        }
      >
        {ordered.map((g, i) => (
          <Tr key={`${g.name}-${i}`}>
            <Td className="max-w-[14rem] truncate font-medium" title={g.name}>
              {g.name}
            </Td>
            <Td>{relationship(g.relationship)}</Td>
            <Td className="whitespace-nowrap">
              <Tel number={g.mobile} />
            </Td>
            <Td className="whitespace-nowrap">
              <Tel number={g.phone} />
            </Td>
            <Td className="max-w-[16rem]">
              <Mail address={g.email} />
            </Td>
            <Td>
              <span className="flex flex-wrap gap-1">
                {g.is_primary && <StatusPill tone="good">Primary</StatusPill>}
                {g.is_emergency_contact && <StatusPill tone="warn">Emergency contact</StatusPill>}
                {!g.is_primary && !g.is_emergency_contact && NONE}
              </span>
            </Td>
          </Tr>
        ))}
      </ListTable>
    </div>
  );
}

function StudentProfile({ school, student }: { school: SchoolBundle; student: OfflineStudent }) {
  const { formatDate } = useSettings();
  const today = todayIn(school.time_zone);
  const cls = classesOn(school, today).get(student.id) ?? null;
  return (
    <div className="flex min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Offline", href: "/offline" },
          { label: "Students", href: "/offline/students" },
        ]}
        title={student.full_name}
        status={<StatusPill tone={statusTone(student.status)}>{statusLabel(student.status)}</StatusPill>}
      />
      <div className="mx-6 mt-4">
        <StudentPhoto
          studentId={student.id}
          name={student.full_name}
          dataUri={student.photo ?? null}
          size="lg"
        />
      </div>
      {student.medical_notes && (
        <div
          role="note"
          className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-900 dark:text-amber-200"
        >
          <p className="font-medium">Medical notes</p>
          <p className="mt-1 whitespace-pre-wrap break-words">{student.medical_notes}</p>
        </div>
      )}
      <FormSection heading="Student" gutter={false}>
        <dl className="contents">
          <Item label="Student no.">
            <span className="font-mono">{student.student_number}</span>
          </Item>
          <Item label="Class today">
            {cls ? (
              <Link href={classHref(cls.id)} className="text-primary underline-offset-2 hover:underline">
                {cls.name}
              </Link>
            ) : (
              <span className="text-muted-foreground">Not in a class today</span>
            )}
          </Item>
          <Item label="Gender">{genderLabel(student.gender) ?? NONE}</Item>
          <Item label="Date of birth">
            {student.date_of_birth ? formatDate(student.date_of_birth) : NONE}
          </Item>
          <Item label="Phone">
            <Tel number={student.phone} />
          </Item>
          <Item label="Email">
            <Mail address={student.email} />
          </Item>
          <Item label="Address">
            {student.address ? <span className="whitespace-pre-wrap">{student.address}</span> : NONE}
          </Item>
          {!student.medical_notes && <Item label="Medical notes">None recorded</Item>}
        </dl>
      </FormSection>
      <FormSection heading={`Guardians (${student.guardians.length})`} columns={1} gutter={false}>
        <Guardians guardians={student.guardians} />
      </FormSection>
    </div>
  );
}

export function OfflineStudentView() {
  const id = useSearchParams().get("id") ?? "";
  const school = useOfflineBundle("school");
  const frame = (body: React.ReactNode) => (
    <div className="flex min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Offline", href: "/offline" },
          { label: "Students", href: "/offline/students" },
        ]}
        title="Student"
      />
      {body}
    </div>
  );
  if (school.loading) return frame(<DeviceLoading />);
  if (school.error) return frame(<DeviceReadError message={school.error} />);
  if (!school.data) return frame(<NothingDownloaded />);
  const student = school.data.students.find((s) => s.id === id);
  if (!student) {
    return frame(<RecordNotFound listHref="/offline/students" listLabel="Students" what="student" />);
  }
  return <StudentProfile school={school.data} student={student} />;
}
