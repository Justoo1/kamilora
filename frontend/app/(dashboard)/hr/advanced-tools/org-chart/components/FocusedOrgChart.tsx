"use client";

import { useState, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search, Loader2, AlertCircle, Users } from "lucide-react";
import { Input } from "@/components/ui/input";
import {
  getOrgTree,
  getEmployees,
  fetchAllPages,
  displayName,
  type EmployeeListItem,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { OrgChartDiagram } from "@/components/shared/org-chart/OrgChartDiagram";
import { orgTreeToDhtmlx } from "./orgChartUtils";

export function FocusedOrgChart() {
  const [search, setSearch] = useState("");
  const [showDropdown, setShowDropdown] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const { data: employees = [], isLoading: empLoading } = useQuery({
    queryKey: queryKeys.hr.orgChart.employees(),
    queryFn: () => fetchAllPages((p) => getEmployees({ status: "active", page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const { data: orgTree, isLoading: treeLoading, error: treeQueryError } = useQuery({
    queryKey: queryKeys.hr.orgChart.tree(selectedId ?? ""),
    queryFn: () => getOrgTree(selectedId!),
    enabled: !!selectedId,
    staleTime: 60_000,
  });

  const treeError = treeQueryError instanceof Error ? treeQueryError.message : treeQueryError ? "Failed to load." : null;
  const records = orgTree ? orgTreeToDhtmlx(orgTree) : null;

  const filtered = useMemo<EmployeeListItem[]>(() => {
    const q = search.toLowerCase();
    if (!q) return employees.slice(0, 8);
    return employees
      .filter(
        (e) =>
          displayName(e.first_name, e.last_name, e.preferred_name).toLowerCase().includes(q) ||
          (e.job_title ?? "").toLowerCase().includes(q) ||
          (e.department?.name ?? "").toLowerCase().includes(q),
      )
      .slice(0, 8);
  }, [employees, search]);

  function selectEmployee(emp: EmployeeListItem) {
    setSelectedId(emp.id);
    setSearch(displayName(emp.first_name, emp.last_name, emp.preferred_name));
    setShowDropdown(false);
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="max-w-sm relative">
        <div className="relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
          <Input
            value={search}
            onChange={(e) => { setSearch(e.target.value); setShowDropdown(true); }}
            onFocus={() => setShowDropdown(true)}
            onBlur={() => setTimeout(() => setShowDropdown(false), 150)}
            placeholder={empLoading ? "Loading employees…" : "Search an employee…"}
            className="pl-8 h-9 text-sm"
            disabled={empLoading}
          />
        </div>
        {showDropdown && filtered.length > 0 && (
          <div className="absolute top-full mt-1 left-0 right-0 z-20 rounded-xl border border-border bg-card shadow-xl overflow-hidden">
            {filtered.map((emp) => (
              <button
                key={emp.id}
                onMouseDown={() => selectEmployee(emp)}
                className="w-full flex items-center gap-3 px-4 py-2.5 text-left hover:bg-muted/50 transition-colors"
              >
                <div className="flex items-center justify-center size-8 rounded-full bg-primary/10 shrink-0">
                  <span className="text-xs font-bold text-primary">
                    {`${emp.first_name[0] ?? ""}${emp.last_name[0] ?? ""}`.toUpperCase()}
                  </span>
                </div>
                <div className="min-w-0">
                  <p className="text-sm font-medium text-foreground truncate">
                    {displayName(emp.first_name, emp.last_name, emp.preferred_name)}
                  </p>
                  <p className="text-[11px] text-muted-foreground truncate">
                    {emp.job_title ?? emp.department?.name ?? ""}
                  </p>
                </div>
              </button>
            ))}
          </div>
        )}
      </div>

      {!selectedId && !treeLoading && (
        <div className="flex flex-col items-center justify-center py-20 gap-3 text-center">
          <div className="flex items-center justify-center size-16 rounded-2xl bg-primary/10">
            <Users className="size-8 text-primary/60" />
          </div>
          <p className="text-sm font-semibold text-foreground">Search for an employee</p>
          <p className="text-xs text-muted-foreground">Select an employee above to view their place in the hierarchy.</p>
        </div>
      )}

      {treeLoading && (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="size-6 text-muted-foreground animate-spin" />
        </div>
      )}

      {treeError && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 max-w-md text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {treeError}
        </div>
      )}

      {records && !treeLoading && (
        <OrgChartDiagram records={records} variant="standard" height="560px" />
      )}
    </div>
  );
}
