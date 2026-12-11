"use client";

import { useState, useMemo, useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createPortal } from "react-dom";
import Link from "next/link";
import {
  Search,
  LayoutGrid,
  List,
  Mail,
  Users,
  UserCheck,
  ShieldCheck,
  UserPlus,
  MoreHorizontal,
  KeyRound,
  Loader2,
  X,
  Trash2,
  UserCog,
  Check,
  LockOpen,
  Clock,
  AlertCircle,
  ChevronDown,
  Send,
  ExternalLink,
  MonitorX,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { apiClient } from "@/lib/api-client";
import { fetchAllSecurityGroups } from "@/lib/security-groups";
import { fetchAllUsers } from "@/lib/users";
import { adminForgetTrustedDevices } from "@/lib/trusted-devices";
import { listRemoteAppOptions, type RemoteAppOption } from "@/lib/remote-access";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SortHeader } from "@/components/shared/SortHeader";
import { queryKeys } from "@/lib/query-keys";
import { getPartners, updatePartner, type PartnerListItem } from "@/lib/partners";
import { useAuth } from "@/context/auth-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";
import { useUrlFilters } from "@/lib/use-url-filters";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { useRouter } from "next/navigation";
import { useSynapseStore, selectOnlineUserIds } from "@/store/synapse-store";

// ── Types ────────────────────────────────────────────────────────────────────

type UserStatus = "active" | "inactive" | "suspended";

type UserRole = string;

type PlatformUser = {
  id: string;
  name: string;
  email: string;
  role: UserRole;
  isAdmin: boolean;
  groupNames: string[];
  status: UserStatus;
  lastActive: string;
  /** Raw `last_login` — `lastActive` is display text ("3h ago") and can't be sorted. */
  lastLoginAt: string | null;
  groupIds: string[];
  isNew?: boolean;
  isLocked: boolean;
  emailVerified: boolean;
  active: boolean;
  partnerId: string | null;
  partnerName: string | null;
  allowedIps: string[];
  remoteApps: string[];
};

type ApiUser = {
  id: string;
  email: string;
  active: boolean;
  is_admin: boolean;
  is_locked?: boolean;
  email_verified?: boolean;
  last_login?: string | null;
  profile?: {
    first_name?: string;
    last_name?: string;
    full_name?: string;
  };
  groups?: Array<{ name: string; id: string; app_name: string; permissions: string[] }>;
  partner?: { id: string; name: string } | null;
  allowed_ips?: string[] | null;
  remote_apps?: string[] | null;
};

type ApiGroup = {
  id: string;
  name: string;
  app_name: string;
  permissions: string[];
};

// ── Data mapping ──────────────────────────────────────────────────────────────

const NO_ROLE_LABEL = "No role assigned";

function deriveGroupNames(user: ApiUser): string[] {
  const names = (user.groups ?? []).map((g) => g.name);
  return Array.from(new Set(names)).sort((a, b) => a.localeCompare(b));
}

function deriveRole(user: ApiUser): UserRole {
  if (user.is_admin) return "Administrator";
  const names = deriveGroupNames(user);
  return names.length > 0 ? names.join(", ") : NO_ROLE_LABEL;
}

function deriveStatus(user: ApiUser): UserStatus {
  if (user.is_locked) return "suspended";
  return user.active ? "active" : "inactive";
}

function formatLastActive(
  iso: string | null | undefined,
  formatDate: (iso: string) => string,
): string {
  if (!iso) return "";
  const diff = Date.now() - new Date(iso).getTime();
  const mins  = Math.floor(diff / 60_000);
  const hours = Math.floor(diff / 3_600_000);
  const days  = Math.floor(diff / 86_400_000);
  if (mins  <  1) return "Just now";
  if (mins  < 60) return `${mins}m ago`;
  if (hours < 24) return `${hours}h ago`;
  if (days  <  7) return `${days}d ago`;
  return formatDate(iso);
}

function mapApiUser(u: ApiUser, formatDate: (iso: string) => string): PlatformUser {
  const fullName =
    u.profile?.full_name ||
    [u.profile?.first_name, u.profile?.last_name].filter(Boolean).join(" ") ||
    u.email.split("@")[0];

  return {
    id: String(u.id),
    name: fullName,
    email: u.email,
    role: deriveRole(u),
    isAdmin: u.is_admin,
    groupNames: deriveGroupNames(u),
    status: deriveStatus(u),
    lastActive: formatLastActive(u.last_login, formatDate),
    lastLoginAt: u.last_login ?? null,
    groupIds: u.groups?.map((g) => String(g.id)) ?? [],
    isLocked: u.is_locked ?? false,
    emailVerified: u.email_verified ?? false,
    active: u.active,
    partnerId: u.partner?.id ?? null,
    partnerName: u.partner?.name ?? null,
    allowedIps: u.allowed_ips ?? [],
    remoteApps: u.remote_apps ?? [],
  };
}

// ── Constants ─────────────────────────────────────────────────────────────────

// Filter tabs are built dynamically from loaded groups — see useMemo in the page.

/** Account status filter. Inactive accounts are hidden until asked for, the way
 *  the Employees register hides archived employees. A locked (suspended)
 *  account is still an active one, so it stays under "Active". */
type StatusFilter = "active" | "inactive" | "all";

const STATUS_FILTER_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
  { value: "all", label: "All" },
];

function matchesStatus(user: PlatformUser, status: StatusFilter): boolean {
  if (status === "all") return true;
  return status === "active" ? user.active : !user.active;
}

// Search, group, status and sort live in the URL so a filtered or sorted user
// list is a shareable link (QA CB-16).
const FILTER_DEFAULTS = {
  q: "",
  group: "All",
  status: "active",
  sort: "",
  dir: "asc" as SortDir,
};

const STATUS_SORT_LABEL: Record<UserStatus, string> = {
  active: "Active",
  inactive: "Inactive",
  suspended: "Suspended",
};

const USER_SORT_ACCESSORS: Record<string, (u: PlatformUser) => string | number | null> = {
  name: (u) => u.name,
  email: (u) => u.email,
  role: (u) => u.role,
  status: (u) => STATUS_SORT_LABEL[u.status],
  last_active: (u) => (u.lastLoginAt ? new Date(u.lastLoginAt).getTime() : null),
};

const SORTABLE_TH = "px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide";

// ── Helpers ───────────────────────────────────────────────────────────────────

function getInitials(name: string): string {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join("");
}

/** Account status combined with the user's live online-ness (from the Synapse
 *  presence store): "Suspended"/"Inactive" always come from the account
 *  record, but "Active" only shows green when that user actually has an open
 *  session right now — otherwise it reads as offline, even if activated. */
function getUserStatusDisplay(
  status: UserStatus,
  online: boolean,
): { color: string; label: string } {
  if (status === "suspended") return { color: "bg-amber-400", label: "Suspended" };
  if (status === "inactive") return { color: "bg-muted-foreground/40", label: "Inactive" };
  return online
    ? { color: "bg-emerald-500", label: "Active" }
    : { color: "bg-muted-foreground/40", label: "Offline" };
}

function roleBadgeClass(user: PlatformUser): string {
  if (user.isAdmin) return "text-violet-500 bg-violet-500/10 dark:bg-violet-500/15";
  if (user.role === NO_ROLE_LABEL) return "text-muted-foreground bg-muted";
  return "text-blue-500 bg-blue-500/10 dark:bg-blue-500/15";
}

// ── User Status Badges ────────────────────────────────────────────────────────

function UserBadges({ user }: { user: PlatformUser }) {
  if (user.isLocked) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-red-500 bg-red-500/10 dark:bg-red-500/15 px-1.5 py-0.5 rounded-full">
        <AlertCircle className="size-2.5" />
        Locked
      </span>
    );
  }
  if (!user.active && !user.emailVerified) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-amber-500 bg-amber-500/10 dark:bg-amber-500/15 px-1.5 py-0.5 rounded-full">
        <Clock className="size-2.5" />
        Pending
      </span>
    );
  }
  if (user.active && !user.emailVerified) {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-orange-500 bg-orange-500/10 dark:bg-orange-500/15 px-1.5 py-0.5 rounded-full">
        <Mail className="size-2.5" />
        Unverified
      </span>
    );
  }
  return null;
}

// ── Modal ─────────────────────────────────────────────────────────────────────

function Modal({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md bg-card border border-border rounded-2xl shadow-2xl p-6 mx-4">
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-base font-semibold text-foreground">{title}</h2>
          <button
            onClick={onClose}
            className="flex items-center justify-center size-7 rounded-full text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="size-4" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

// ── Stat Card ─────────────────────────────────────────────────────────────────

function StatCard({
  icon: Icon,
  label,
  value,
}: {
  icon: React.ElementType;
  label: string;
  value: string | number;
}) {
  return (
    <div className="flex items-center gap-4 rounded-xl border border-border bg-card px-5 py-4">
      <div className="flex items-center justify-center size-11 rounded-xl shrink-0 bg-primary/10 dark:bg-primary/20">
        <Icon className="size-5 text-primary" />
      </div>
      <div>
        <p className="text-2xl font-bold text-foreground leading-none">{value}</p>
        <p className="text-xs text-muted-foreground mt-1">{label}</p>
      </div>
    </div>
  );
}

// ── Actions Menu ──────────────────────────────────────────────────────────────

// ── Edit User Modal ───────────────────────────────────────────────────────────

const IPV4_ENTRY = /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/;

/** Loose client-side check so an obvious typo is caught before the request —
 * the backend (core/validators-style `ipaddress.ip_network` parsing) stays
 * the actual source of truth, same division of labor as every other field
 * here that mirrors a server-side rule. */
function isValidIpOrCidr(value: string): boolean {
  const [addr, prefix] = value.split("/");
  if (!addr) return false;
  if (prefix !== undefined && !/^\d{1,3}$/.test(prefix)) return false;
  if (IPV4_ENTRY.test(addr)) {
    return prefix === undefined || Number(prefix) <= 32;
  }
  if (addr.includes(":") && /^[0-9a-fA-F:]+$/.test(addr)) {
    return prefix === undefined || Number(prefix) <= 128;
  }
  return false;
}

function EditUserModal({
  user,
  open,
  onClose,
  onSaved,
}: {
  user: PlatformUser | null;
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [fullName, setFullName] = useState(user?.name ?? "");
  const [active, setActive] = useState(user?.active ?? false);
  const [partnerId, setPartnerId] = useState<string | null>(user?.partnerId ?? null);
  const [partnerSearch, setPartnerSearch] = useState(user?.partnerName ?? "");
  const [partners, setPartners] = useState<PartnerListItem[]>([]);
  const [showPartnerDropdown, setShowPartnerDropdown] = useState(false);
  const [allowedIps, setAllowedIps] = useState<string[]>(user?.allowedIps ?? []);
  const [ipDraft, setIpDraft] = useState("");
  const [ipError, setIpError] = useState<string | null>(null);
  const [remoteApps, setRemoteApps] = useState<string[]>(user?.remoteApps ?? []);
  const [remoteOptions, setRemoteOptions] = useState<RemoteAppOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset form when user changes
  useEffect(() => {
    if (user) {
      setFullName(user.name);
      setActive(user.active);
      setPartnerId(user.partnerId);
      setPartnerSearch(user.partnerName ?? "");
      setAllowedIps(user.allowedIps ?? []);
      setIpDraft("");
      setIpError(null);
      setRemoteApps(user.remoteApps ?? []);
      setError(null);
    }
  }, [user]);

  function handleAddIp() {
    const value = ipDraft.trim();
    if (!value) return;
    if (!isValidIpOrCidr(value)) {
      setIpError(`"${value}" is not a valid IP address or range.`);
      return;
    }
    if (allowedIps.includes(value)) {
      setIpError(`"${value}" is already in the list.`);
      return;
    }
    if (allowedIps.length >= 20) {
      setIpError("You can add up to 20 entries.");
      return;
    }
    setAllowedIps((prev) => [...prev, value]);
    setIpDraft("");
    setIpError(null);
  }

  function handleRemoveIp(value: string) {
    const next = allowedIps.filter((ip) => ip !== value);
    setAllowedIps(next);
    // Apps available from home need an IP list; the server drops them too.
    if (next.length === 0) setRemoteApps([]);
  }

  function toggleRemoteApp(key: string) {
    setRemoteApps((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key],
    );
  }

  // The apps that can be offered for home use
  useEffect(() => {
    if (!open) return;
    listRemoteAppOptions()
      .then(setRemoteOptions)
      .catch(() => setRemoteOptions([]));
  }, [open]);

  // Load partners for picker
  useEffect(() => {
    if (!open) return;
    getPartners({ q: partnerSearch || undefined, size: 20 })
      .then((r) => setPartners(r.items))
      .catch(() => {});
  }, [open, partnerSearch]);

  async function handleSave() {
    if (!user) return;
    setLoading(true);
    setError(null);
    try {
      await apiClient.patch(`/users/${user.id}`, {
        full_name: fullName.trim() || null,
        active,
        allowed_ips: allowedIps,
        remote_apps: allowedIps.length > 0 ? remoteApps : [],
      });

      // Handle partner link changes
      const oldPartnerId = user.partnerId;
      if (partnerId !== oldPartnerId) {
        if (oldPartnerId) await updatePartner(oldPartnerId, { user_id: null });
        if (partnerId)    await updatePartner(partnerId, { user_id: user.id });
      }

      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update user.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={`Edit User — ${user?.name ?? ""}`}>
      <div className="space-y-4">
        {/* Avatar + email header */}
        <div className="flex items-center gap-3 pb-2 border-b border-border">
          <div className="size-10 rounded-full bg-primary flex items-center justify-center text-primary-foreground text-sm font-bold shrink-0">
            {getInitials(user?.name ?? "?")}
          </div>
          <div className="min-w-0">
            <p className="text-sm font-medium text-foreground truncate">{user?.name}</p>
            <p className="text-xs text-muted-foreground truncate">{user?.email}</p>
          </div>
        </div>

        {/* Full name */}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Full Name</label>
          <Input
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            placeholder="Full name"
            className="h-9 text-sm"
          />
        </div>

        {/* Linked Partner */}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Linked Partner</label>
          <div className="relative">
            <Input
              value={partnerSearch}
              onChange={(e) => { setPartnerSearch(e.target.value); setShowPartnerDropdown(true); }}
              onFocus={() => setShowPartnerDropdown(true)}
              placeholder="Search partners…"
              className="h-9 text-sm pr-7"
            />
            {showPartnerDropdown && partners.length > 0 && (
              <div className="absolute z-10 mt-1 w-full rounded-lg border border-border bg-card shadow-lg max-h-48 overflow-y-auto">
                {partners.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => {
                      setPartnerId(p.id);
                      setPartnerSearch(p.name);
                      setShowPartnerDropdown(false);
                    }}
                    className="w-full text-left px-3 py-2 text-sm hover:bg-muted/50 transition-colors"
                  >
                    <span className="text-foreground">{p.name}</span>
                    <span className="ml-2 text-xs text-muted-foreground capitalize">{p.partner_type}</span>
                  </button>
                ))}
              </div>
            )}
            {partnerId && (
              <button
                type="button"
                onClick={() => { setPartnerId(null); setPartnerSearch(""); }}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              >
                <X className="size-3.5" />
              </button>
            )}
          </div>
        </div>

        {/* Active toggle */}
        <div className="flex items-center justify-between py-1">
          <div>
            <p className="text-sm font-medium text-foreground">Active</p>
            <p className="text-xs text-muted-foreground">Inactive users cannot sign in</p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={active}
            onClick={() => setActive((v) => !v)}
            className={cn(
              "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent",
              "transition-colors duration-200 focus-visible:outline-none",
              active ? "bg-primary" : "bg-muted"
            )}
          >
            <span className={cn(
              "pointer-events-none inline-block size-4 rounded-full bg-white shadow-sm",
              "transition-transform duration-200",
              active ? "translate-x-4" : "translate-x-0"
            )} />
          </button>
        </div>

        {/* Allowed IP addresses */}
        <div className="space-y-1.5 pt-2 border-t border-border">
          <div className="pt-2">
            <p className="text-sm font-medium text-foreground">Allowed IP Addresses</p>
            <p className="text-xs text-muted-foreground">
              Leave empty to allow sign-in from any network. When set, sign-in is
              blocked from any IP address not listed here.
            </p>
          </div>
          {allowedIps.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {allowedIps.map((ip) => (
                <span
                  key={ip}
                  className="inline-flex items-center gap-1 rounded-full border border-border bg-muted/50 px-2 py-0.5 text-xs text-foreground"
                >
                  <span className="truncate max-w-[12rem]" title={ip}>{ip}</span>
                  <button
                    type="button"
                    onClick={() => handleRemoveIp(ip)}
                    aria-label={`Remove ${ip}`}
                    title={`Remove ${ip}`}
                    className="text-muted-foreground hover:text-destructive"
                  >
                    <X className="size-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
          <div className="flex gap-1.5 pt-1">
            <Input
              value={ipDraft}
              onChange={(e) => { setIpDraft(e.target.value); setIpError(null); }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleAddIp();
                }
              }}
              placeholder="e.g. 203.0.113.5 or 203.0.113.0/24"
              maxLength={45}
              className="h-9 text-sm"
            />
            <Button type="button" variant="outline" size="sm" onClick={handleAddIp}>
              Add
            </Button>
          </div>
          {ipError && <p className="text-xs text-destructive">{ipError}</p>}
        </div>

        {/* Apps available from home */}
        {remoteOptions.length > 0 && (
          <div className="space-y-1.5">
            <div>
              <p className="text-sm font-medium text-foreground">Apps Available From Home</p>
              <p className="text-xs text-muted-foreground">
                {allowedIps.length > 0
                  ? "Outside the networks above, this user can still sign in, but only these apps open. Sign-in from there always asks for the emailed code."
                  : "Add an allowed IP address first: without one, this user can already use every app from anywhere."}
              </p>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1.5 pt-1">
              {remoteOptions.map((opt) => (
                <label
                  key={opt.key}
                  className={cn(
                    "inline-flex items-center gap-2 text-sm",
                    allowedIps.length > 0 ? "text-foreground cursor-pointer" : "text-muted-foreground cursor-not-allowed",
                  )}
                  title={allowedIps.length > 0 ? undefined : "Add an allowed IP address first"}
                >
                  <input
                    type="checkbox"
                    className="size-4 accent-primary"
                    checked={remoteApps.includes(opt.key)}
                    disabled={allowedIps.length === 0}
                    onChange={() => toggleRemoteApp(opt.key)}
                  />
                  {opt.label}
                </label>
              ))}
            </div>
          </div>
        )}

        {error && <p className="text-xs text-destructive">{error}</p>}

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={loading}>
            Cancel
          </Button>
          <Button size="sm" onClick={handleSave} disabled={loading}>
            {loading && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Save
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Actions Menu ──────────────────────────────────────────────────────────────

// Groups only a system admin may grant or revoke — a User Access Manager can
// assign every other group. Mirrors PROTECTED_GROUPS in
// backend/app/api/v1/users/services.py, which is what actually enforces it.
const PROTECTED_GROUPS: ReadonlyArray<{ name: string; app_name: string }> = [
  { name: "Administrator", app_name: "users" },
  { name: "User Access Manager", app_name: "settings" },
];

function isProtectedGroup(g: { name: string; app_name: string }): boolean {
  return PROTECTED_GROUPS.some((p) => p.name === g.name && p.app_name === g.app_name);
}

/** A missing handler hides its menu item: a User Access Manager only gets
 *  "Assign Groups" (and not on their own row). */
function ActionsMenu({
  user,
  onAssignGroups,
  onEdit,
  onDelete,
  onUnlock,
  onForgetTrusted,
  onResendInvitation,
  resendingId,
  onResetPassword,
  resettingId,
}: {
  user: PlatformUser;
  onAssignGroups?: (user: PlatformUser) => void;
  onEdit?: (user: PlatformUser) => void;
  onDelete?: (user: PlatformUser) => void;
  onUnlock?: (user: PlatformUser) => void;
  onForgetTrusted?: (user: PlatformUser) => void;
  onResendInvitation?: (user: PlatformUser) => void;
  resendingId: string | null;
  onResetPassword?: (user: PlatformUser) => void;
  resettingId: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState({ top: 0, right: 0 });
  const btnRef = useRef<HTMLButtonElement>(null);
  const dropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      const insideBtn = btnRef.current?.closest("[data-actions-menu]")?.contains(e.target as Node);
      const insideDropdown = dropdownRef.current?.contains(e.target as Node);
      if (!insideBtn && !insideDropdown) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  function handleOpen(e: React.MouseEvent) {
    e.stopPropagation();
    if (!open && btnRef.current) {
      const rect = btnRef.current.getBoundingClientRect();
      setCoords({ top: rect.bottom + window.scrollY + 4, right: window.innerWidth - rect.right });
    }
    setOpen((p) => !p);
  }

  return (
    <div data-actions-menu="">
      <button
        ref={btnRef}
        onClick={handleOpen}
        className={cn(
          "flex items-center justify-center size-7 rounded-full",
          "text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors cursor-pointer"
        )}
        title="More actions"
      >
        <MoreHorizontal className="size-3.5" />
      </button>

      {open && typeof document !== "undefined" && createPortal(
        <div
          ref={dropdownRef}
          style={{ position: "absolute", top: coords.top, right: coords.right }}
          className="z-[9999] w-44 bg-card border border-border rounded-xl shadow-lg py-1 text-sm"
        >
          <Link
            href={`/profile?userId=${user.id}`}
            className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors cursor-pointer"
            onClick={() => setOpen(false)}
          >
            <ExternalLink className="size-3.5 shrink-0" />
            View Profile
          </Link>
          {(onEdit || onAssignGroups || onResetPassword) && (
            <div className="h-px bg-border mx-2 my-1" />
          )}
          {onEdit && (
            <button
              className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors cursor-pointer"
              onClick={() => { setOpen(false); onEdit(user); }}
            >
              <UserCog className="size-3.5 shrink-0" />
              Edit User
            </button>
          )}
          {onAssignGroups && (
            <button
              className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors cursor-pointer"
              onClick={() => { setOpen(false); onAssignGroups(user); }}
            >
              <Check className="size-3.5 shrink-0" />
              Assign Groups
            </button>
          )}
          {onResetPassword && (
            <button
              className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              disabled={resettingId === user.id}
              onClick={() => { setOpen(false); onResetPassword(user); }}
            >
              {resettingId === user.id
                ? <Loader2 className="size-3.5 shrink-0 animate-spin" />
                : <KeyRound className="size-3.5 shrink-0" />}
              Reset Password
            </button>
          )}
          {onResendInvitation && !user.active && !user.emailVerified && (
            <>
              <div className="h-px bg-border mx-2 my-1" />
              <button
                className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-sky-600 hover:bg-sky-500/10 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
                disabled={resendingId === user.id}
                onClick={() => { setOpen(false); onResendInvitation(user); }}
              >
                {resendingId === user.id
                  ? <Loader2 className="size-3.5 shrink-0 animate-spin" />
                  : <Send className="size-3.5 shrink-0" />}
                Resend Invitation
              </button>
            </>
          )}
          {onForgetTrusted && (
            <button
              className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors cursor-pointer"
              onClick={() => { setOpen(false); onForgetTrusted(user); }}
            >
              <MonitorX className="size-3.5 shrink-0" />
              Forget Trusted Browsers
            </button>
          )}
          {onUnlock && user.isLocked && (
            <>
              <div className="h-px bg-border mx-2 my-1" />
              <button
                className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-emerald-600 hover:bg-emerald-500/10 transition-colors cursor-pointer"
                onClick={() => { setOpen(false); onUnlock(user); }}
              >
                <LockOpen className="size-3.5 shrink-0" />
                Unlock Account
              </button>
            </>
          )}
          {onDelete && (
            <>
              <div className="h-px bg-border mx-2 my-1" />
              <button
                className="flex items-center gap-2.5 w-full px-3 py-2 text-left text-destructive hover:bg-destructive/10 transition-colors cursor-pointer"
                onClick={() => { setOpen(false); onDelete(user); }}
              >
                <Trash2 className="size-3.5 shrink-0" />
                Delete User
              </button>
            </>
          )}
        </div>,
        document.body
      )}
    </div>
  );
}

// ── User Card (Grid) ──────────────────────────────────────────────────────────

function UserCard({
  user,
  onAssignGroups,
  onEdit,
  onDelete,
  onUnlock,
  onForgetTrusted,
  onResendInvitation,
  resendingId,
  onResetPassword,
  resettingId,
}: {
  user: PlatformUser;
  onAssignGroups?: (u: PlatformUser) => void;
  onEdit?: (u: PlatformUser) => void;
  onDelete?: (u: PlatformUser) => void;
  onUnlock?: (u: PlatformUser) => void;
  onForgetTrusted?: (u: PlatformUser) => void;
  onResendInvitation?: (u: PlatformUser) => void;
  resendingId: string | null;
  onResetPassword?: (u: PlatformUser) => void;
  resettingId: string | null;
}) {
  const online = useSynapseStore(selectOnlineUserIds).has(user.id);
  const status = getUserStatusDisplay(user.status, online);
  return (
    <div
      className={cn(
        "relative flex flex-col items-center gap-3 rounded-xl border border-border bg-card",
        "px-4 pt-5 pb-4 transition-all duration-200",
        "hover:border-primary/40 hover:shadow-[0_0_20px_rgba(0,0,0,0.12)]",
        "hover:bg-primary/[0.02]"
      )}
    >
      <span
        className={cn(
          "absolute top-3 right-3 size-2.5 rounded-full ring-2 ring-card",
          status.color
        )}
        title={status.label}
      />

      {user.isNew && (
        <span className="absolute top-2.5 left-3 text-[10px] font-semibold text-primary bg-primary/10 dark:bg-primary/20 px-1.5 py-0.5 rounded-md">
          New
        </span>
      )}

      <div className="size-14 rounded-full bg-primary flex items-center justify-center text-primary-foreground text-base font-bold shrink-0 shadow-md">
        {getInitials(user.name)}
      </div>

      <div className="text-center w-full min-w-0">
        <p className="font-semibold text-sm text-foreground leading-tight truncate">{user.name}</p>
        <span
          title={user.role}
          className={cn("inline-block mt-1.5 max-w-full truncate text-[10px] font-medium px-2 py-0.5 rounded-full", roleBadgeClass(user))}
        >
          {user.role}
        </span>
        <div className="flex justify-center mt-1.5">
          <UserBadges user={user} />
        </div>
      </div>

      <div className="w-full space-y-1 border-t border-border pt-3 mt-1">
        <div className="flex items-center gap-1.5 min-w-0">
          <Mail className="size-3 text-muted-foreground shrink-0" />
          <span className="text-[11px] text-muted-foreground truncate">{user.email}</span>
        </div>
      </div>

      <div className="w-full flex justify-end mt-1">
        <ActionsMenu user={user} onAssignGroups={onAssignGroups} onEdit={onEdit} onDelete={onDelete} onUnlock={onUnlock} onForgetTrusted={onForgetTrusted} onResendInvitation={onResendInvitation} resendingId={resendingId} onResetPassword={onResetPassword} resettingId={resettingId} />
      </div>
    </div>
  );
}

// ── User Row (List) ───────────────────────────────────────────────────────────

function UserRow({
  user,
  onAssignGroups,
  onEdit,
  onDelete,
  onUnlock,
  onForgetTrusted,
  onResendInvitation,
  resendingId,
  onResetPassword,
  resettingId,
}: {
  user: PlatformUser;
  onAssignGroups?: (u: PlatformUser) => void;
  onEdit?: (u: PlatformUser) => void;
  onDelete?: (u: PlatformUser) => void;
  onUnlock?: (u: PlatformUser) => void;
  onForgetTrusted?: (u: PlatformUser) => void;
  onResendInvitation?: (u: PlatformUser) => void;
  resendingId: string | null;
  onResetPassword?: (u: PlatformUser) => void;
  resettingId: string | null;
}) {
  const online = useSynapseStore(selectOnlineUserIds).has(user.id);
  const status = getUserStatusDisplay(user.status, online);
  return (
    <tr className={cn("border-b border-border transition-colors duration-150", "hover:bg-primary/[0.03]")}>
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="size-9 rounded-full bg-primary flex items-center justify-center text-primary-foreground text-xs font-bold shrink-0">
            {getInitials(user.name)}
          </div>
          <div className="min-w-0">
            <p className="text-sm font-medium text-foreground truncate">{user.name}</p>
            {user.isNew && <span className="text-[10px] font-semibold text-primary">New</span>}
          </div>
        </div>
      </td>
      <td className="px-4 py-3 text-[12px] text-muted-foreground truncate max-w-[200px]">{user.email}</td>
      <td className="px-4 py-3">
        <span
          title={user.role}
          className={cn("inline-block max-w-50 truncate text-[11px] font-medium px-2 py-0.5 rounded-full align-middle", roleBadgeClass(user))}
        >
          {user.role}
        </span>
      </td>
      <td className="px-4 py-3">
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1.5">
            <span className={cn("size-2 rounded-full shrink-0", status.color)} />
            <span className="text-xs text-muted-foreground">{status.label}</span>
          </div>
          <UserBadges user={user} />
        </div>
      </td>
      <td className="px-4 py-3 text-xs whitespace-nowrap">
        {user.lastActive
          ? <span className="text-muted-foreground">{user.lastActive}</span>
          : <span className="text-muted-foreground/50 italic">Not tracked yet</span>}
      </td>
      <td className="px-4 py-3">
        <ActionsMenu user={user} onAssignGroups={onAssignGroups} onEdit={onEdit} onDelete={onDelete} onUnlock={onUnlock} onForgetTrusted={onForgetTrusted} onResendInvitation={onResendInvitation} resendingId={resendingId} onResetPassword={onResetPassword} resettingId={resettingId} />
      </td>
    </tr>
  );
}

// ── Group filter dropdown ─────────────────────────────────────────────────────

function GroupFilterDropdown({
  groups,
  roleCounts,
  activeRole,
  onSelect,
}: {
  groups: ApiGroup[];
  roleCounts: Record<string, number>;
  activeRole: string;
  onSelect: (role: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  const selectedGroup = groups.find((g) => g.name === activeRole) ?? null;
  const filteredGroups = useMemo(
    () => groups.filter((g) => g.name.toLowerCase().includes(query.trim().toLowerCase())),
    [groups, query],
  );

  function closeDropdown() {
    setOpen(false);
    setQuery("");
  }

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) closeDropdown();
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => (open ? closeDropdown() : setOpen(true))}
        className={cn(
          "flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-full border transition-colors duration-150 font-medium",
          selectedGroup
            ? "bg-primary border-primary text-primary-foreground"
            : "border-border text-muted-foreground hover:border-primary/50 hover:text-foreground"
        )}
      >
        {selectedGroup ? (
          <>
            <span>{selectedGroup.name}</span>
            <span className="text-primary-foreground/70">
              {roleCounts[selectedGroup.name] ?? 0}
            </span>
            <X
              className="size-3 shrink-0"
              onClick={(e) => { e.stopPropagation(); onSelect("All"); closeDropdown(); }}
            />
          </>
        ) : (
          <>
            <span>Group</span>
            <ChevronDown className={cn("size-3 shrink-0 transition-transform duration-150", open && "rotate-180")} />
          </>
        )}
      </button>

      {open && (
        <div className="absolute left-0 top-full mt-1.5 w-52 rounded-xl border border-border bg-card shadow-xl z-50 flex flex-col overflow-hidden">
          <div className="relative shrink-0 p-1.5 border-b border-border">
            <Search className="absolute left-4 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
            <input
              autoFocus
              type="text"
              placeholder="Search groups…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full rounded-lg border border-border bg-background pl-7 pr-2 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
          <div className="max-h-64 overflow-y-auto py-1">
            {filteredGroups.length === 0 ? (
              <p className="text-xs text-muted-foreground px-3 py-2.5">No groups found</p>
            ) : (
              filteredGroups.map((group) => (
                <button
                  key={group.id}
                  onClick={() => { onSelect(group.name); closeDropdown(); }}
                  className={cn(
                    "w-full flex items-center justify-between px-3 py-2 text-xs transition-colors",
                    activeRole === group.name
                      ? "bg-primary/10 text-primary font-semibold"
                      : "text-foreground hover:bg-muted/60"
                  )}
                >
                  <span>{group.name}</span>
                  <span className="text-muted-foreground/60 tabular-nums">
                    {roleCounts[group.name] ?? 0}
                  </span>
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function UsersPage() {
  const { state } = useAuth();
  const { formatDate } = useSettings();
  const router = useRouter();
  const qc = useQueryClient();
  // Admins manage users fully. Two delegated groups reach this page for one
  // job each: a User Access Manager (settings/assign_groups) changes other
  // users' groups; User Support (settings/reset_passwords,
  // resend_invitations) sends password resets and resends invitations.
  const isAdmin = state.status === "authenticated" && state.user.is_admin;
  const settingsPerms = useAppPermissions("settings");
  const canAssignGroups = isAdmin || settingsPerms.has("assign_groups");
  const canResetPasswords = isAdmin || settingsPerms.has("reset_passwords");
  const canResendInvitations = isAdmin || settingsPerms.has("resend_invitations");
  const canOpenPage = canAssignGroups || canResetPasswords || canResendInvitations;
  const currentUserId = state.status === "authenticated" ? state.user.id : null;

  useEffect(() => {
    if (state.status === "unauthenticated") router.replace("/login");
    else if (state.status === "authenticated" && !canOpenPage) router.replace("/apps");
  }, [state, router, canOpenPage]);

  const [view, setView] = useState<"grid" | "list">("list");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = filters.q;
  const setSearch = (q: string) => setFilters({ q });
  const activeRole = filters.group;
  const setActiveRole = (group: string) => setFilters({ group });
  const statusFilter: StatusFilter = STATUS_FILTER_OPTIONS.some((o) => o.value === filters.status)
    ? (filters.status as StatusFilter)
    : "active";
  const setStatusFilter = (status: StatusFilter) => setFilters({ status });
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  // ── Modal state ──────────────────────────────────────────────────────────────
  const [createOpen, setCreateOpen] = useState(false);
  const [createEmail, setCreateEmail] = useState("");
  const [createName, setCreateName] = useState("");
  const [createLoading, setCreateLoading] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const [assignOpen, setAssignOpen] = useState(false);
  const [assignUser, setAssignUser] = useState<PlatformUser | null>(null);
  const [assignSelected, setAssignSelected] = useState<Set<string>>(new Set());
  const [assignLoading, setAssignLoading] = useState(false);
  const [assignError, setAssignError] = useState<string | null>(null);
  const [assignGroupQuery, setAssignGroupQuery] = useState("");

  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteUser, setDeleteUser] = useState<PlatformUser | null>(null);
  const [deleteLoading, setDeleteLoading] = useState(false);

  const [forgetTarget, setForgetTarget] = useState<PlatformUser | null>(null);
  const [forgetPending, setForgetPending] = useState(false);
  const [forgetError, setForgetError] = useState<unknown>(null);

  const [editOpen, setEditOpen] = useState(false);
  const [editUser, setEditUser] = useState<PlatformUser | null>(null);

  const [notification, setNotification] = useState<{ message: string; type: "success" | "error" } | null>(null);
  const notifTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [resendingId, setResendingId] = useState<string | null>(null);
  const [resettingId, setResettingId] = useState<string | null>(null);

  useEffect(() => () => {
    if (notifTimerRef.current) clearTimeout(notifTimerRef.current);
  }, []);


  // ── Data fetching ────────────────────────────────────────────────────────────

  const { data: rawUsers, isLoading: loading, error: usersQueryError } = useQuery({
    queryKey: queryKeys.settings.users(),
    queryFn: () => fetchAllUsers<ApiUser>(),
    staleTime: 0,
  });
  const users = (rawUsers ?? []).map((u) => mapApiUser(u, formatDate));
  const error = usersQueryError instanceof Error ? usersQueryError.message : usersQueryError ? "Failed to load users." : null;

  const { data: availableGroups = [] } = useQuery({
    queryKey: queryKeys.settings.groups(),
    queryFn: () => fetchAllSecurityGroups<ApiGroup>(),
    staleTime: 5 * 60 * 1000,
  });

  // ── Filtering ────────────────────────────────────────────────────────────────

  const searched = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return users;
    return users.filter(
      (u) =>
        u.name.toLowerCase().includes(q) ||
        u.email.toLowerCase().includes(q) ||
        u.role.toLowerCase().includes(q)
    );
  }, [users, search]);

  const filtered = useMemo(() => {
    const list = searched.filter(
      (u) =>
        matchesStatus(u, statusFilter) &&
        (activeRole === "All" || u.groupNames.includes(activeRole))
    );
    return sortRows(list, sortState, USER_SORT_ACCESSORS);
    // sortState is rebuilt every render; its two fields are the real deps.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searched, statusFilter, activeRole, filters.sort, filters.dir]);

  // The stat cards describe the rows on screen, so a search or filter narrows
  // them too rather than leaving the company-wide totals up.
  const activeCount = filtered.filter((u) => u.status === "active").length;
  const adminCount = filtered.filter((u) => u.isAdmin).length;
  const newCount = filtered.filter((u) => u.isNew).length;

  // Each pill's count is what clicking it would show, given the other filters.
  const statusScoped = useMemo(
    () => searched.filter((u) => matchesStatus(u, statusFilter)),
    [searched, statusFilter],
  );
  const statusCounts = useMemo(() => {
    const inGroup = searched.filter((u) => activeRole === "All" || u.groupNames.includes(activeRole));
    const active = inGroup.filter((u) => u.active).length;
    return { active, inactive: inGroup.length - active, all: inGroup.length };
  }, [searched, activeRole]);

  const roleCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const u of statusScoped) {
      for (const name of u.groupNames) counts[name] = (counts[name] ?? 0) + 1;
    }
    return counts;
  }, [statusScoped]);

  // ── Create User ──────────────────────────────────────────────────────────────

  function openCreate() {
    setCreateEmail("");
    setCreateName("");
    setCreateError(null);
    setCreateOpen(true);
  }

  async function submitCreate() {
    if (!createEmail.trim() || !createName.trim()) {
      setCreateError("Email and full name are required.");
      return;
    }
    setCreateLoading(true);
    setCreateError(null);
    try {
      await apiClient.post("/users/", { email: createEmail.trim(), full_name: createName.trim() });
      setCreateOpen(false);
      qc.invalidateQueries({ queryKey: queryKeys.settings.users() });
    } catch (e: unknown) {
      const msg = (e as Error).message;
      setCreateError(msg || "Failed to create user.");
    } finally {
      setCreateLoading(false);
    }
  }

  // ── Assign Groups ────────────────────────────────────────────────────────────

  function openAssignGroups(user: PlatformUser) {
    setAssignUser(user);
    setAssignSelected(new Set(user.groupIds));
    setAssignError(null);
    setAssignGroupQuery("");
    setAssignOpen(true);
  }

  function toggleGroup(id: string) {
    setAssignSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) { next.delete(id); } else { next.add(id); }
      return next;
    });
  }

  async function submitAssign() {
    if (!assignUser) return;
    setAssignLoading(true);
    setAssignError(null);
    try {
      await apiClient.patch(`/users/set-groups/${assignUser.id}`, {
        group_ids: Array.from(assignSelected),
      });
      setAssignOpen(false);
      qc.invalidateQueries({ queryKey: queryKeys.settings.users() });
    } catch (e: unknown) {
      setAssignError((e as Error).message || "Failed to update groups.");
    } finally {
      setAssignLoading(false);
    }
  }

  // ── Edit User ────────────────────────────────────────────────────────────────

  function openEdit(user: PlatformUser) {
    setEditUser(user);
    setEditOpen(true);
  }

  // ── Resend Invitation ─────────────────────────────────────────────────────────

  async function submitResendInvitation(user: PlatformUser) {
    setResendingId(user.id);
    try {
      await apiClient.post(`/users/resend-activation/${user.id}`, {});
      setNotification({ message: `Invitation resent to ${user.email}`, type: "success" });
    } catch (err) {
      setNotification({ message: err instanceof Error ? err.message : "Failed to resend invitation.", type: "error" });
    } finally {
      setResendingId(null);
      if (notifTimerRef.current) clearTimeout(notifTimerRef.current);
      notifTimerRef.current = setTimeout(() => setNotification(null), 4000);
    }
  }

  // ── Reset Password ───────────────────────────────────────────────────────────

  async function submitResetPassword(user: PlatformUser) {
    setResettingId(user.id);
    try {
      await apiClient.post("/users/send-password-reset", { email: user.email });
      setNotification({ message: `Password reset email sent to ${user.email}`, type: "success" });
    } catch (err) {
      setNotification({ message: err instanceof Error ? err.message : "Failed to send password reset email.", type: "error" });
    } finally {
      setResettingId(null);
      if (notifTimerRef.current) clearTimeout(notifTimerRef.current);
      notifTimerRef.current = setTimeout(() => setNotification(null), 4000);
    }
  }

  // ── Forget trusted browsers ─────────────────────────────────────────────────

  async function submitForgetTrusted() {
    if (!forgetTarget) return;
    setForgetPending(true);
    setForgetError(null);
    try {
      await adminForgetTrustedDevices(forgetTarget.id);
      setNotification({
        message: `${forgetTarget.name} will need an emailed code on every browser`,
        type: "success",
      });
      setForgetTarget(null);
      if (notifTimerRef.current) clearTimeout(notifTimerRef.current);
      notifTimerRef.current = setTimeout(() => setNotification(null), 4000);
    } catch (err) {
      setForgetError(err);
    } finally {
      setForgetPending(false);
    }
  }

  // ── Unlock User ──────────────────────────────────────────────────────────────

  async function submitUnlock(user: PlatformUser) {
    try {
      await apiClient.post(`/users/unlock/${user.id}`, {});
      qc.invalidateQueries({ queryKey: queryKeys.settings.users() });
    } catch {
      // silently fail — user stays locked, admin can retry
    }
  }

  // ── Delete User ──────────────────────────────────────────────────────────────

  function openDelete(user: PlatformUser) {
    setDeleteUser(user);
    setDeleteOpen(true);
  }

  async function submitDelete() {
    if (!deleteUser) return;
    setDeleteLoading(true);
    try {
      await apiClient.delete(`/users/delete/${deleteUser.id}`);
      setDeleteOpen(false);
      qc.invalidateQueries({ queryKey: queryKeys.settings.users() });
    } catch {
      // keep modal open, user can retry
    } finally {
      setDeleteLoading(false);
    }
  }

  // ── Render ───────────────────────────────────────────────────────────────────

  if (state.status === "loading" || state.status !== "authenticated" || !canOpenPage) {
    return null;
  }

  return (
    <div className="flex flex-col h-full">
      {/* ── Header ──────────────────────────────────────────────── */}
      <div className="flex flex-col gap-2 px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:flex-row sm:items-center sm:gap-3 sm:px-6 sm:py-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <span className="text-foreground font-medium">Settings</span>
            <span>/</span>
            <span>Users</span>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <div className="relative flex items-center flex-1 sm:flex-none">
            <Search className="absolute left-2.5 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              type="search"
              placeholder="Search users…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 h-8 w-full sm:w-52 text-sm bg-muted/40"
            />
          </div>

          {!loading && (
            <span className="hidden sm:inline text-xs text-muted-foreground whitespace-nowrap">
              {filtered.length} / {users.length}
            </span>
          )}

          <div className="flex items-center rounded-md border border-border overflow-hidden">
            <button
              onClick={() => setView("grid")}
              className={cn("flex items-center justify-center px-2 h-8 transition-colors", view === "grid" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted")}
              title="Grid view"
            >
              <LayoutGrid className="size-3.5" />
            </button>
            <button
              onClick={() => setView("list")}
              className={cn("flex items-center justify-center px-2 h-8 transition-colors", view === "list" ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted")}
              title="List view"
            >
              <List className="size-3.5" />
            </button>
          </div>

          {isAdmin && (
            <Button
              size="sm"
              className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-primary-foreground px-2 sm:px-3"
              onClick={openCreate}
            >
              <UserPlus className="size-3.5 shrink-0" />
              <span className="hidden sm:inline">Create User</span>
            </Button>
          )}
        </div>
      </div>

      {/* ── Scrollable content ──────────────────────────────────── */}
      <div className="flex-1 overflow-auto px-3 py-4 space-y-4 sm:px-6 sm:py-5 sm:space-y-5">

        {/* Notification banner */}
        {notification && (
          <div className={cn(
            "flex items-center gap-2 px-4 py-2.5 rounded-lg border text-sm",
            notification.type === "success"
              ? "bg-emerald-500/10 border-emerald-500/20 text-emerald-600 dark:text-emerald-400"
              : "bg-destructive/10 border-destructive/20 text-destructive"
          )}>
            {notification.type === "success"
              ? <Check className="size-4 shrink-0" />
              : <AlertCircle className="size-4 shrink-0" />}
            {notification.message}
          </div>
        )}

        {/* Stats */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <StatCard icon={Users}      label="Total Users"    value={loading ? "—" : filtered.length} />
          <StatCard icon={UserCheck}  label="Active"         value={loading ? "—" : activeCount} />
          <StatCard icon={ShieldCheck} label="Administrators" value={loading ? "—" : adminCount} />
          <StatCard icon={KeyRound}   label="New This Month" value={loading ? "—" : newCount} />
        </div>

        {loading && (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-3">
            {Array.from({ length: 10 }).map((_, i) => (
              <Skeleton key={i} className="h-44 rounded-xl" />
            ))}
          </div>
        )}

        {!loading && error && (
          <div className="flex flex-col items-center justify-center py-20 gap-3">
            <p className="text-sm text-destructive">{error}</p>
            <Button variant="outline" size="sm" onClick={() => qc.invalidateQueries({ queryKey: queryKeys.settings.users() })}>
              <Loader2 className="size-3.5 mr-1.5" />
              Retry
            </Button>
          </div>
        )}

        {/* Group filter */}
        {!loading && !error && (
          <div className="flex flex-wrap items-center gap-2">
            {/* All pill */}
            <button
              onClick={() => setActiveRole("All")}
              className={cn(
                "flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-full border transition-colors duration-150 font-medium",
                activeRole === "All"
                  ? "bg-primary border-primary text-primary-foreground"
                  : "border-border text-muted-foreground hover:border-primary/50 hover:text-foreground"
              )}
            >
              All
              <span className={cn("tabular-nums", activeRole === "All" ? "text-primary-foreground/70" : "text-muted-foreground/60")}>
                {statusScoped.length}
              </span>
            </button>

            {/* Group dropdown */}
            <GroupFilterDropdown
              groups={availableGroups}
              roleCounts={roleCounts}
              activeRole={activeRole}
              onSelect={setActiveRole}
            />

            {/* Account status */}
            <div className="ml-auto flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
              {STATUS_FILTER_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setStatusFilter(opt.value)}
                  aria-pressed={statusFilter === opt.value}
                  className={cn(
                    "flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors",
                    statusFilter === opt.value
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {opt.label}
                  <span className="tabular-nums text-muted-foreground/70">{statusCounts[opt.value]}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Grid view */}
        {!loading && !error && view === "grid" && (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-2 sm:gap-3">
            {filtered.map((user) => (
              <UserCard
                key={user.id}
                user={user}
                onAssignGroups={isAdmin || (canAssignGroups && user.id !== currentUserId) ? openAssignGroups : undefined}
                onEdit={isAdmin ? openEdit : undefined}
                onDelete={isAdmin ? openDelete : undefined}
                onUnlock={isAdmin ? submitUnlock : undefined}
                onForgetTrusted={isAdmin ? setForgetTarget : undefined}
                onResendInvitation={canResendInvitations ? submitResendInvitation : undefined}
                resendingId={resendingId}
                onResetPassword={canResetPasswords ? submitResetPassword : undefined}
                resettingId={resettingId}
              />
            ))}
          </div>
        )}

        {/* List view */}
        {!loading && !error && view === "list" && (
          <div className="rounded-xl border border-border overflow-hidden bg-card overflow-x-auto">
            <table className="w-full text-left min-w-140">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  {(
                    [
                      ["name", "User"],
                      ["email", "Email"],
                      ["role", "Role"],
                      ["status", "Status"],
                      ["last_active", "Last Active"],
                    ] as const
                  ).map(([field, label]) => (
                    <th key={field} aria-sort={ariaSort(field, sortState)} className={SORTABLE_TH}>
                      <SortHeader field={field} state={sortState} onSort={onSort}>
                        {label}
                      </SortHeader>
                    </th>
                  ))}
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {filtered.map((user) => (
                  <UserRow
                    key={user.id}
                    user={user}
                    onAssignGroups={isAdmin || (canAssignGroups && user.id !== currentUserId) ? openAssignGroups : undefined}
                    onEdit={isAdmin ? openEdit : undefined}
                    onDelete={isAdmin ? openDelete : undefined}
                    onUnlock={isAdmin ? submitUnlock : undefined}
                    onForgetTrusted={isAdmin ? setForgetTarget : undefined}
                    onResendInvitation={canResendInvitations ? submitResendInvitation : undefined}
                    resendingId={resendingId}
                    onResetPassword={canResetPasswords ? submitResetPassword : undefined}
                    resettingId={resettingId}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Empty state */}
        {!loading && !error && filtered.length === 0 && (
          <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
            <Users className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No users found</p>
            <p className="text-xs text-muted-foreground">Try a different search, role or status filter.</p>
            <Button variant="ghost" size="sm" onClick={() => setFilters({ q: "", group: "All", status: FILTER_DEFAULTS.status })}>
              Clear filters
            </Button>
          </div>
        )}
      </div>

      {/* ── Edit User Modal ──────────────────────────────────────── */}
      <EditUserModal
        user={editUser}
        open={editOpen}
        onClose={() => setEditOpen(false)}
        onSaved={() => qc.invalidateQueries({ queryKey: queryKeys.settings.users() })}
      />

      {/* ── Create User Modal ────────────────────────────────────── */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create User">
        <div className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Full Name</label>
            <Input
              placeholder="Jane Doe"
              value={createName}
              onChange={(e) => setCreateName(e.target.value)}
              className="h-9 text-sm"
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Email Address</label>
            <Input
              type="email"
              placeholder="jane@example.com"
              value={createEmail}
              onChange={(e) => setCreateEmail(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && submitCreate()}
              className="h-9 text-sm"
            />
          </div>
          <p className="text-xs text-muted-foreground">
            A temporary password and activation link will be emailed to the user.
          </p>
          {createError && <p className="text-xs text-destructive">{createError}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" size="sm" onClick={() => setCreateOpen(false)} disabled={createLoading}>
              Cancel
            </Button>
            <Button size="sm" onClick={submitCreate} disabled={createLoading}>
              {createLoading && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Create User
            </Button>
          </div>
        </div>
      </Modal>

      {/* ── Assign Groups Modal ──────────────────────────────────── */}
      <Modal open={assignOpen} onClose={() => setAssignOpen(false)} title={`Assign Groups — ${assignUser?.name ?? ""}`}>
        <div className="space-y-4">
          {availableGroups.length === 0 ? (
            <p className="text-sm text-muted-foreground text-center py-4">No groups available.</p>
          ) : (
            <>
              <div className="relative">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
                <Input
                  type="text"
                  placeholder="Search groups…"
                  value={assignGroupQuery}
                  onChange={(e) => setAssignGroupQuery(e.target.value)}
                  className="h-8 pl-8 text-xs"
                />
              </div>
              <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
                {availableGroups
                  .filter((g) => {
                    const q = assignGroupQuery.toLowerCase();
                    return !q || g.name.toLowerCase().includes(q) || g.app_name.toLowerCase().includes(q);
                  })
                  .map((g) => {
                    const checked = assignSelected.has(String(g.id));
                    const locked = !isAdmin && isProtectedGroup(g);
                    return (
                      <button
                        key={g.id}
                        onClick={() => toggleGroup(String(g.id))}
                        disabled={locked}
                        title={locked ? "Only an administrator can change this group" : undefined}
                        className={cn(
                          "flex items-center gap-3 w-full rounded-lg border px-3 py-2.5 text-left transition-colors",
                          checked ? "border-primary/50 bg-primary/5" : "border-border hover:bg-muted/40",
                          locked && "opacity-50 cursor-not-allowed hover:bg-transparent"
                        )}
                      >
                        <span className={cn(
                          "flex items-center justify-center size-4 rounded border shrink-0 transition-colors",
                          checked ? "bg-primary border-primary" : "border-border"
                        )}>
                          {checked && <Check className="size-3 text-primary-foreground" />}
                        </span>
                        <div className="min-w-0">
                          <p className="text-sm font-medium text-foreground truncate">{g.name}</p>
                          <p className="text-[11px] text-muted-foreground truncate">{g.app_name}</p>
                        </div>
                      </button>
                    );
                  })}
              </div>
            </>
          )}
          {assignError && <p className="text-xs text-destructive">{assignError}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" size="sm" onClick={() => setAssignOpen(false)} disabled={assignLoading}>
              Cancel
            </Button>
            <Button size="sm" onClick={submitAssign} disabled={assignLoading}>
              {assignLoading && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Save
            </Button>
          </div>
        </div>
      </Modal>

      {/* ── Forget Trusted Browsers Confirm ──────────────────────── */}
      <ConfirmDialog
        open={forgetTarget !== null}
        title="Forget trusted browsers?"
        message={
          <>
            Every browser <span className="font-semibold text-foreground">{forgetTarget?.name}</span>{" "}
            trusted will ask for an emailed sign-in code again. Current sessions stay signed in.
          </>
        }
        confirmLabel="Forget browsers"
        destructive={false}
        pending={forgetPending}
        error={forgetError}
        onConfirm={submitForgetTrusted}
        onCancel={() => { setForgetTarget(null); setForgetError(null); }}
      />

      {/* ── Delete Confirm Modal ─────────────────────────────────── */}
      <Modal open={deleteOpen} onClose={() => setDeleteOpen(false)} title="Delete User">
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Are you sure you want to delete{" "}
            <span className="font-semibold text-foreground">{deleteUser?.name}</span>? This action cannot be undone.
          </p>
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" size="sm" onClick={() => setDeleteOpen(false)} disabled={deleteLoading}>
              Cancel
            </Button>
            <Button
              size="sm"
              className="bg-destructive hover:bg-destructive/90 text-destructive-foreground"
              onClick={submitDelete}
              disabled={deleteLoading}
            >
              {deleteLoading && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Delete
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
