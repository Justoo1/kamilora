"use client";

import { useQuery } from "@tanstack/react-query";
import { ListTable, Td, Th, Tr } from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import { fetchRevisions } from "@/lib/pt-costing";

export function RevisionsTab({ estimateId }: { estimateId: string }) {
  const { data: revisions = [], isLoading } = useQuery({
    queryKey: queryKeys.ptCosting.estimates.revisions(estimateId),
    queryFn: () => fetchRevisions(estimateId),
  });
  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(),
    queryFn: () => listUserDirectory(),
    staleTime: 5 * 60 * 1000,
  });
  const userName = (id: string | null) => {
    if (!id) return "—";
    const user = users.find((u) => u.id === id);
    return user?.full_name || user?.email || "—";
  };

  if (isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading revisions…</div>;
  }

  if (revisions.length === 0) {
    return (
      <div className="p-6 text-sm text-muted-foreground">
        This estimate has not been revised yet.
      </div>
    );
  }

  return (
    <div className="p-6">
      <ListTable
        head={
          <>
            <Th>Name</Th>
            <Th align="right">Revision Number</Th>
            <Th>Revised Date</Th>
            <Th>Responsible User</Th>
          </>
        }
      >
        {revisions.map((r) => (
          <Tr key={r.id}>
            <Td className="font-mono text-xs">{r.name}</Td>
            <Td align="right">{r.revision_number}</Td>
            <Td>
              <span className="text-xs text-muted-foreground">
                {r.revised_date ? new Date(r.revised_date).toLocaleString() : "—"}
              </span>
            </Td>
            <Td>
              <span className="text-xs text-muted-foreground">{userName(r.user_id)}</span>
            </Td>
          </Tr>
        ))}
      </ListTable>
    </div>
  );
}
