"use client";

/**
 * The Fees tab on the School student page: the student's billed / paid /
 * balance / overdue figures, bills and receipts, with a link to their full
 * fees page. Shown only when the Fees app is enabled and the reader can
 * read fees (the School page decides); says so instead of erroring if not.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import { getStudentFees } from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { FeeFigures, StudentBillsTable, StudentReceiptsTable } from "./StudentFeesTables";

export function StudentFeesPanel({ studentId }: { studentId: string }) {
  const perms = useAppPermissions("fees");
  const { data, error } = useQuery({
    queryKey: queryKeys.fees.students.detail(studentId),
    queryFn: () => getStudentFees(studentId),
    enabled: perms.canRead,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (!perms.canRead) {
    return <p className="text-sm text-muted-foreground">You don&apos;t have access to fees.</p>;
  }
  if (error && !data) {
    return (
      <p className="text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this student's fees.")}
      </p>
    );
  }
  if (!data) {
    return <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />;
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-end">
        <Link
          href={`/fees/students/${studentId}`}
          className="text-[13px] text-primary hover:underline"
        >
          Open in Fees
        </Link>
      </div>
      <FeeFigures
        currency={data.currency}
        billed={data.billed}
        paid={data.paid}
        balance={data.balance}
        overdue={data.overdue}
        creditHeld={data.credit_held}
      />
      <div className="space-y-2">
        <h3 className="text-sm font-semibold text-foreground">Bills</h3>
        <StudentBillsTable bills={data.bills} compact />
      </div>
      <div className="space-y-2">
        <h3 className="text-sm font-semibold text-foreground">Receipts</h3>
        <StudentReceiptsTable receipts={data.receipts} />
      </div>
    </div>
  );
}
