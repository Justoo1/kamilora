"use client";

/**
 * `/exams/students/[id]`: one student's results, reached from the
 * broadsheet. The year is in the URL (`?academic_year_id=`).
 */

import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { PageHeader } from "@/components/erp";
import { isNotFound } from "@/lib/api-errors";
import { getStudentResults } from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";

import { StudentResultsPanel } from "./StudentResultsPanel";

const FILTER_DEFAULTS = { academic_year_id: "" };

function StudentResultsInner() {
  const { id } = useParams<{ id: string }>();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  // The same query the panel runs (shared through the cache), for the title.
  const params = { student_id: id, academic_year_id: filters.academic_year_id || undefined };
  const { data, error } = useQuery({
    queryKey: queryKeys.exams.studentResults(params),
    queryFn: () => getStudentResults(params),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/exams/results" listLabel="Results" what="student" />;
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Exams", href: "/exams" },
          { label: "Results", href: "/exams/results" },
        ]}
        title={data ? `${data.student.name} · ${data.student_number}` : "Student results"}
        actions={
          <Link
            href={`/school/students/${id}`}
            className="text-sm font-medium text-primary underline-offset-2 hover:underline"
          >
            Student record
          </Link>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        <StudentResultsPanel
          studentId={id}
          yearId={filters.academic_year_id}
          onYearChange={(y) => setFilters({ academic_year_id: y })}
        />
      </div>
    </div>
  );
}

export function StudentResultsPage() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <StudentResultsInner />
    </PermissionGate>
  );
}
