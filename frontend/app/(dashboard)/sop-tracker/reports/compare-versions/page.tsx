"use client";

import { useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { GitCompare, Loader2, Search } from "lucide-react";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Input } from "@/components/ui/input";
import { DiffView } from "@/components/sop-tracker/DiffView";
import { formatReportDate } from "@/components/sop-tracker/ReportShell";
import {
  compareVersions,
  getAllDocuments,
  getDocumentVersions,
  versionStateLabel,
  type DocumentListItem,
  type VersionListItem,
} from "@/lib/sop-tracker";

export default function CompareVersionsPage() {
  return (
    <PermissionGate appId="sop_tracker" action="read" fallback={<AccessDenied />}>
      <CompareVersions />
    </PermissionGate>
  );
}

/** An approved version is known by the day it was approved; anything else by
 * the day it was created. */
function versionOptionLabel(v: VersionListItem): string {
  const when = v.datetime_approved ?? v.created_at;
  return `Rev ${v.rev_number} · ${versionStateLabel(v.state)} · ${formatReportDate(when)}`;
}

/** Matches the backend's ordering in get_versions_for_compare: the diff always
 * renders the chronologically older pick on the left (removed/red) and the
 * newer one on the right (added/green), regardless of which dropdown a user
 * put each version into — so the picker labels don't silently disagree with
 * the diff underneath. */
function chronologicalSortKey(v: VersionListItem): [number, string] {
  return [v.rev_number, v.created_at];
}

function isOlder(a: VersionListItem, b: VersionListItem): boolean {
  const [aRev, aCreated] = chronologicalSortKey(a);
  const [bRev, bCreated] = chronologicalSortKey(b);
  return aRev !== bRev ? aRev < bRev : aCreated < bCreated;
}

function CompareVersions() {
  const searchParams = useSearchParams();
  const preselectedDocId = searchParams.get("document_id");

  const [search, setSearch] = useState("");
  // The user's explicit pick always wins; until they make one, fall back to
  // whatever ?document_id= resolves to once the document list has loaded.
  const [manualDoc, setManualDoc] = useState<DocumentListItem | null>(null);
  const [versionAId, setVersionAId] = useState("");
  const [versionBId, setVersionBId] = useState("");

  const { data: documents = [], isLoading: docsLoading } = useQuery({
    queryKey: queryKeys.sopTracker.documents.all(),
    queryFn: () => getAllDocuments(),
    staleTime: 5 * 60 * 1000,
  });

  const preselectedDoc = useMemo(
    () =>
      preselectedDocId
        ? documents.find((d) => d.id === preselectedDocId) ?? null
        : null,
    [preselectedDocId, documents],
  );
  const selectedDoc = manualDoc ?? preselectedDoc;
  const docId = selectedDoc?.id ?? null;

  const { data: versionPage, isLoading: versionsLoading } = useQuery({
    queryKey: queryKeys.sopTracker.documents.versions(docId ?? ""),
    queryFn: () => getDocumentVersions(docId!),
    enabled: !!docId,
  });
  const versions = versionPage?.items ?? [];

  // A newly picked document starts with no version selection — adjusted
  // during render (React's supported pattern for resetting state when a
  // prop/derived value changes), not in an effect.
  const [lastDocId, setLastDocId] = useState<string | null>(null);
  if (docId !== lastDocId) {
    setLastDocId(docId);
    setVersionAId("");
    setVersionBId("");
  }

  const canCompare = !!versionAId && !!versionBId && versionAId !== versionBId;

  const versionA = versions.find((v) => v.id === versionAId) ?? null;
  const versionB = versions.find((v) => v.id === versionBId) ?? null;
  // Which slot ends up "removed" (older, left) vs "added" (newer, right) in
  // the diff below — computed the same way the backend resolves it, so the
  // badge under each dropdown always matches what actually renders.
  const roleA = canCompare && versionA && versionB
    ? isOlder(versionA, versionB) ? "removed" : "added"
    : null;
  const roleB = roleA ? (roleA === "removed" ? "added" : "removed") : null;

  const {
    data: compareResult,
    isLoading: diffLoading,
    error: diffError,
  } = useQuery({
    queryKey: queryKeys.sopTracker.versions.compare(versionAId, versionBId),
    queryFn: () => compareVersions(versionAId, versionBId),
    enabled: canCompare,
  });

  const filteredDocs = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q
      ? documents.filter(
          (d) =>
            d.name.toLowerCase().includes(q) || d.code.toLowerCase().includes(q),
        )
      : documents;
  }, [documents, search]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Reports</span>
          <span>/</span>
          <span>Compare versions</span>
        </div>
      </div>

      <div className="flex-1 overflow-hidden grid lg:grid-cols-[18rem_1fr]">
        {/* Document picker */}
        <div className="border-r border-border flex flex-col overflow-hidden">
          <div className="p-3 border-b border-border">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search documents…"
                className="pl-8 h-8 text-xs"
              />
            </div>
          </div>
          <div className="flex-1 overflow-auto">
            {docsLoading ? (
              <div className="flex items-center justify-center py-10">
                <Loader2 className="size-5 animate-spin text-muted-foreground" />
              </div>
            ) : (
              filteredDocs.map((d) => (
                <button
                  key={d.id}
                  onClick={() => setManualDoc(d)}
                  className={cn(
                    "w-full text-left px-4 py-2.5 text-sm border-b border-border hover:bg-muted/40 transition-colors",
                    selectedDoc?.id === d.id && "bg-primary/5 text-primary font-medium",
                  )}
                >
                  <span className="block truncate">{d.name}</span>
                  <span className="block text-xs text-muted-foreground font-mono truncate">
                    {d.code}
                  </span>
                </button>
              ))
            )}
          </div>
        </div>

        {/* Version pickers + diff */}
        <div className="overflow-auto px-4 py-5 sm:px-6">
          {!selectedDoc ? (
            <div className="flex items-center justify-center h-full text-sm text-muted-foreground">
              Select a document to compare its versions.
            </div>
          ) : versionsLoading ? (
            <div className="flex items-center justify-center py-16">
              <Loader2 className="size-6 animate-spin text-muted-foreground" />
            </div>
          ) : versions.length === 0 ? (
            <EmptyNote text="This document has no versions yet." />
          ) : versions.length === 1 ? (
            <EmptyNote text="This document only has one version — nothing to compare yet." />
          ) : (
            <>
              <h1 className="text-lg font-bold text-foreground mb-3">{selectedDoc.name}</h1>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-4">
                <VersionSelect
                  label="Version A"
                  versions={versions}
                  value={versionAId}
                  onChange={setVersionAId}
                  role={roleA}
                />
                <VersionSelect
                  label="Version B"
                  versions={versions}
                  value={versionBId}
                  onChange={setVersionBId}
                  role={roleB}
                />
              </div>

              {!canCompare ? (
                <p className="text-xs text-muted-foreground">
                  Pick two different versions to compare.
                </p>
              ) : diffError ? (
                <p className="text-sm text-destructive">{diffError.message}</p>
              ) : diffLoading ? (
                <div className="flex items-center justify-center py-16">
                  <Loader2 className="size-6 animate-spin text-muted-foreground" />
                </div>
              ) : (
                <DiffView html={compareResult?.diff ?? null} />
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function VersionSelect({
  label,
  versions,
  value,
  onChange,
  role,
}: {
  label: string;
  versions: VersionListItem[];
  value: string;
  onChange: (id: string) => void;
  role: "removed" | "added" | null;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
        <GitCompare className="size-3.5" />
        {label}
      </label>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
      >
        <option value="">Select a version…</option>
        {versions.map((v) => (
          <option key={v.id} value={v.id}>
            {versionOptionLabel(v)}
          </option>
        ))}
      </select>
      {/* The diff below always shows the older pick as removed (red, left)
          and the newer as added (green, right) — regardless of which
          dropdown it's in — so this tells the user which role their pick
          just landed in, right where they made the choice. */}
      {role && (
        <span
          className={cn(
            "inline-flex items-center gap-1 self-start rounded-full px-2 py-0.5 text-[10px] font-medium",
            role === "removed"
              ? "bg-destructive/10 text-destructive"
              : "bg-emerald-500/10 text-emerald-600",
          )}
        >
          {role === "removed" ? "Older" : "Newer"}
        </span>
      )}
    </div>
  );
}

function EmptyNote({ text }: { text: string }) {
  return (
    <div className="rounded-xl border border-border bg-muted/30 p-10 text-center text-sm text-muted-foreground">
      {text}
    </div>
  );
}
