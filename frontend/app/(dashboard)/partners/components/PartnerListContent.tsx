"use client";

import { useState, useEffect, useMemo } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  LayoutGrid,
  List,
  Mail,
  Phone,
  Globe,
  Plus,
  Search,
  Users2,
  Building2,
  User,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  getPartners,
  type PartnerListItem,
  type PartnerType,
} from "@/lib/partners";
import { PartnerAvatar } from "./PartnerAvatar";
import { PartnerTypeBadge } from "./PartnerTypeBadge";
import { PartnerRoleBadge } from "./PartnerRoleBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";

// ── Types ─────────────────────────────────────────────────────────────────────

type RoleFilter = "all" | "customer" | "vendor";
type TypeFilter = "all" | "company" | "individual";
type ViewMode = "card" | "list";

const ROLE_TABS: { value: RoleFilter; label: string }[] = [
  { value: "all",      label: "All" },
  { value: "customer", label: "Customers" },
  { value: "vendor",   label: "Vendors" },
];

const TYPE_TABS: { value: TypeFilter; label: string; icon: React.ReactNode }[] = [
  { value: "all",        label: "All",         icon: <Users2 className="size-3" /> },
  { value: "company",    label: "Companies",   icon: <Building2 className="size-3" /> },
  { value: "individual", label: "Individuals", icon: <User className="size-3" /> },
];

const PAGE_SIZE = 24;

// ── Skeleton ──────────────────────────────────────────────────────────────────

function CardSkeleton() {
  return (
    <div className="rounded-xl border border-border bg-card p-4 animate-pulse flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <div className="size-10 rounded-full bg-muted shrink-0" />
        <div className="flex-1 space-y-1.5">
          <div className="h-3 bg-muted rounded w-32" />
          <div className="h-2.5 bg-muted rounded w-20" />
        </div>
      </div>
      <div className="space-y-2">
        <div className="h-2.5 bg-muted rounded w-40" />
        <div className="h-2.5 bg-muted rounded w-28" />
        <div className="h-2.5 bg-muted rounded w-24" />
      </div>
    </div>
  );
}

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="size-8 rounded-full bg-muted shrink-0" />
          <div className="h-3 bg-muted rounded w-32" />
        </div>
      </td>
      <td className="px-4 py-3"><div className="h-4 bg-muted rounded-full w-20" /></td>
      <td className="px-4 py-3"><div className="flex gap-1"><div className="h-4 bg-muted rounded-full w-16" /></div></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-36" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
    </tr>
  );
}

// ── Partner Card ──────────────────────────────────────────────────────────────

function PartnerCard({ partner, onClick }: { partner: PartnerListItem; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className="group w-full h-full text-left rounded-xl border border-border bg-card p-4 hover:border-primary/40 hover:shadow-sm transition-all duration-150 flex flex-col gap-3"
    >
      {/* Avatar + name */}
      <div className="flex items-start gap-3">
        <PartnerAvatar name={partner.name} partnerType={partner.partner_type} size="md" />
        <div className="flex-1 min-w-0">
          <p className="font-semibold text-sm text-foreground truncate leading-tight">
            {partner.name}
          </p>
          {partner.parent && (
            <p className="text-[11px] text-primary truncate">{partner.parent.name}</p>
          )}
          <div className="mt-1 flex items-center gap-1.5 flex-wrap">
            <PartnerTypeBadge type={partner.partner_type} />
            {!partner.is_active && (
              <span className="inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium bg-muted text-muted-foreground">
                Inactive
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Role badges */}
      <PartnerRoleBadge isCustomer={partner.is_customer} isVendor={partner.is_vendor} />

      {/* Contact info */}
      <div className="space-y-1">
        {partner.email && (
          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <Mail className="size-3 shrink-0" />
            <span className="truncate">{partner.email}</span>
          </div>
        )}
        {partner.phone && (
          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <Phone className="size-3 shrink-0" />
            <span className="truncate">{partner.phone}</span>
          </div>
        )}
        {partner.country && (
          <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
            <Globe className="size-3 shrink-0" />
            <span className="truncate">{partner.country}</span>
          </div>
        )}
      </div>

      {/* Tags */}
      {partner.tags.length > 0 && (
        <div className="flex flex-wrap gap-1 pt-0.5">
          {partner.tags.slice(0, 3).map((tag) => (
            <span
              key={tag}
              className="inline-flex items-center rounded-full border border-border px-2 py-0.5 text-[10px] text-muted-foreground"
            >
              {tag}
            </span>
          ))}
          {partner.tags.length > 3 && (
            <span className="inline-flex items-center rounded-full border border-border px-2 py-0.5 text-[10px] text-muted-foreground">
              +{partner.tags.length - 3}
            </span>
          )}
        </div>
      )}
    </button>
  );
}

// ── Main Component ────────────────────────────────────────────────────────────

export function PartnerListContent() {
  const router = useRouter();
  const searchParams = useSearchParams();

  // Derive initial role filter from URL ?role=customer|vendor
  const urlRole = searchParams.get("role") as RoleFilter | null;
  const initialRole: RoleFilter =
    urlRole === "customer" || urlRole === "vendor" ? urlRole : "all";

  const [viewMode, setViewMode] = useState<ViewMode>("card");
  const [roleFilter, setRoleFilter] = useState<RoleFilter>(initialRole);
  const [typeFilter, setTypeFilter] = useState<TypeFilter>("all");
  const [showInactive, setShowInactive] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [page, setPage] = useState(1);

  // Sync role filter when sidebar nav changes the ?role= query param
  useEffect(() => {
    const r = searchParams.get("role") as RoleFilter | null;
    const next: RoleFilter = r === "customer" || r === "vendor" ? r : "all";
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setRoleFilter(next);
    setPage(1);
  }, [searchParams]);

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.partners.list({ q: searchQuery || null, roleFilter, showInactive, page }),
    queryFn: () => getPartners({
      q: searchQuery || undefined,
      is_customer: roleFilter === "customer" ? true : undefined,
      is_vendor: roleFilter === "vendor" ? true : undefined,
      include_inactive: showInactive || undefined,
      page,
      size: PAGE_SIZE,
    }),
  });

  const items = useMemo(() => data?.items ?? [], [data]);
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  // Client-side type filter (no backend param for partner_type in list)
  const filteredItems = useMemo(() => {
    if (typeFilter === "all") return items;
    return items.filter((p) => p.partner_type === (typeFilter as PartnerType));
  }, [items, typeFilter]);

  function handleRoleTab(value: RoleFilter) {
    setRoleFilter(value);
    setPage(1);
  }

  function handleTypeTab(value: TypeFilter) {
    setTypeFilter(value);
  }

  function handleSearch(v: string) {
    setSearchQuery(v);
    setPage(1);
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Partners</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Contacts</h1>
        </div>
        <div className="flex items-center gap-2">
          {/* View toggle */}
          <div className="flex items-center rounded-lg border border-border bg-muted/40 p-0.5">
            <button
              onClick={() => setViewMode("card")}
              title="Card view"
              className={cn(
                "flex items-center justify-center rounded-md p-1.5 transition-colors",
                viewMode === "card"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <LayoutGrid className="size-3.5" />
            </button>
            <button
              onClick={() => setViewMode("list")}
              title="List view"
              className={cn(
                "flex items-center justify-center rounded-md p-1.5 transition-colors",
                viewMode === "list"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <List className="size-3.5" />
            </button>
          </div>
          <PermissionGate appId="partners" action="create">
            <button
              onClick={() => router.push("/partners/new")}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              <Plus className="size-3.5" />
              New Partner
            </button>
          </PermissionGate>
        </div>
      </div>

      {/* Scrollable content */}
      <div className="flex-1 overflow-auto px-4 py-4 flex flex-col gap-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error?.message}
          </div>
        )}

        {/* Filter bar */}
        <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:flex-wrap">
          {/* Role tabs */}
          <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
            {ROLE_TABS.map((tab) => (
              <button
                key={tab.value}
                onClick={() => handleRoleTab(tab.value)}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  roleFilter === tab.value
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {/* Type tabs */}
          <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
            {TYPE_TABS.map((tab) => (
              <button
                key={tab.value}
                onClick={() => handleTypeTab(tab.value)}
                className={cn(
                  "flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                  typeFilter === tab.value
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.icon}
                {tab.label}
              </button>
            ))}
          </div>

          {/* Search */}
          <div className="relative flex-1 min-w-[180px]">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
            <input
              type="text"
              placeholder="Search partners…"
              value={searchQuery}
              onChange={(e) => handleSearch(e.target.value)}
              className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>

          {/* Show inactive toggle */}
          <label className="flex items-center gap-1.5 shrink-0 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={showInactive}
              onChange={(e) => { setShowInactive(e.target.checked); setPage(1); }}
              className="size-3.5 rounded border-border accent-primary"
            />
            <span className="text-xs text-muted-foreground">Show inactive</span>
          </label>
        </div>

        {/* Card view */}
        {viewMode === "card" && (
          <>
            {/* `auto-rows-fr` + `h-full` on the card: grid sizes each row on its
                own content, so one wrapped "Inactive" pill made that row taller
                than its neighbours as soon as inactive partners were shown
                (NAP-200). This levels every row to the tallest. */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 auto-rows-fr">
              {loading
                ? Array.from({ length: 8 }).map((_, i) => <CardSkeleton key={i} />)
                : filteredItems.length === 0
                  ? (
                    <div className="col-span-full flex flex-col items-center gap-2 py-20">
                      <Users2 className="size-12 text-muted-foreground/30" />
                      <p className="text-sm text-muted-foreground">No partners found</p>
                    </div>
                  )
                  : filteredItems.map((partner) => (
                    <PartnerCard
                      key={partner.id}
                      partner={partner}
                      onClick={() => router.push(`/partners/${partner.id}`)}
                    />
                  ))}
            </div>
          </>
        )}

        {/* List view */}
        {viewMode === "list" && (
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    {["Name", "Type", "Role", "Email", "Phone", "Country"].map((col) => (
                      <th
                        key={col}
                        className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide"
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {loading
                    ? Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
                    : filteredItems.length === 0
                      ? (
                        <tr>
                          <td colSpan={6} className="px-4 py-16 text-center">
                            <div className="flex flex-col items-center gap-2">
                              <Users2 className="size-10 text-muted-foreground/30" />
                              <p className="text-sm text-muted-foreground">No partners found</p>
                            </div>
                          </td>
                        </tr>
                      )
                      : filteredItems.map((partner) => (
                        <tr
                          key={partner.id}
                          onClick={() => router.push(`/partners/${partner.id}`)}
                          className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                        >
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-3">
                              <PartnerAvatar
                                name={partner.name}
                                partnerType={partner.partner_type}
                                size="sm"
                              />
                              <div className="min-w-0">
                                <p className="font-medium text-foreground text-sm truncate max-w-[180px]">
                                  {partner.name}
                                </p>
                                {partner.parent && (
                                  <p className="text-[11px] text-primary truncate max-w-[180px]">
                                    {partner.parent.name}
                                  </p>
                                )}
                                {!partner.is_active && (
                                  <span className="text-[10px] text-muted-foreground italic">Inactive</span>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <PartnerTypeBadge type={partner.partner_type} />
                          </td>
                          <td className="px-4 py-3">
                            <PartnerRoleBadge
                              isCustomer={partner.is_customer}
                              isVendor={partner.is_vendor}
                            />
                          </td>
                          <td className="px-4 py-3 text-xs text-muted-foreground max-w-[180px] truncate">
                            {partner.email ?? <span className="opacity-40">—</span>}
                          </td>
                          <td className="px-4 py-3 text-xs text-muted-foreground">
                            {partner.phone ?? <span className="opacity-40">—</span>}
                          </td>
                          <td className="px-4 py-3 text-xs text-muted-foreground">
                            {partner.country ?? <span className="opacity-40">—</span>}
                          </td>
                        </tr>
                      ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* Pagination */}
        {!loading && totalPages > 1 && (
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of {totalItems}
            </span>
            <div className="flex items-center gap-1">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="px-2">{page} / {totalPages}</span>
              <button
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronRight className="size-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
