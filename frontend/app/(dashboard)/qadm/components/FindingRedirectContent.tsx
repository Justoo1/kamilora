"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { getFinding } from "@/lib/qadm";
import { isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";

import { RecordNotFound } from "@/components/shared/RecordNotFound";

export function findingHref(auditId: string, findingId: string) {
  return `/qadm/audits/${auditId}/findings/${findingId}`;
}

export function FindingRedirectContent({ findingId }: { findingId: string }) {
  const router = useRouter();
  const { data: finding, error } = useQuery({
    queryKey: queryKeys.qadm.findings.detail(findingId),
    queryFn: () => getFinding(findingId),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  useEffect(() => {
    if (finding) router.replace(findingHref(finding.audit_id, finding.id));
  }, [finding, router]);

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/qadm/audits" listLabel="Audits" what="finding" />;
  }
  return <p className="p-6 text-sm text-muted-foreground">Opening finding…</p>;
}
