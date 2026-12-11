"use client";

import { useState, useEffect, useRef, useMemo } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  Save,
  Lock,
  Loader2,
  Check,
  LogIn,
  LogOut,
  AlertTriangle,
  RefreshCw,
  ShieldCheck,
  Users,
  RotateCcw,
  Camera,
  KeyRound,
  Activity,
  UserCircle2,
  ArrowLeft,
  LayoutGrid,
  Mail,
  Clock,
  Building2,
} from "lucide-react";
import Image from "next/image";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { SignaturePinDialog } from "@/components/shared/SignaturePinDialog";
import { TrustedBrowsersSection } from "@/components/auth/TrustedBrowsersSection";
import { apiClient, API_BASE } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import type { SessionUser } from "@/context/auth-context";

// ── Types ─────────────────────────────────────────────────────────────────────

type UserProfile = {
  id: string;
  full_name: string | null;
  picture: string | null;
};

type LinkedPartner = {
  id: string;
  name: string;
};

type AuthEvent = {
  id: string;
  event_type: string;
  ip_address: string | null;
  user_agent: string | null;
  detail: Record<string, unknown> | null;
  created_at: string;
};

type ActivityFilter = "today" | "week" | "month" | "all";

// ── Event display helpers ─────────────────────────────────────────────────────

const EVENT_META: Record<
  string,
  { label: string; icon: React.ElementType; color: string }
> = {
  login_success:     { label: "Signed in",                icon: LogIn,         color: "text-emerald-500" },
  login_failure:     { label: "Failed sign-in attempt",   icon: AlertTriangle, color: "text-destructive" },
  logout:            { label: "Signed out",               icon: LogOut,        color: "text-muted-foreground" },
  password_changed:  { label: "Password changed",         icon: KeyRound,      color: "text-blue-500" },
  password_reset:    { label: "Password reset",           icon: RotateCcw,     color: "text-blue-500" },
  account_activated: { label: "Account activated",        icon: Check,         color: "text-emerald-500" },
  token_refreshed:   { label: "Session refreshed",        icon: RefreshCw,     color: "text-muted-foreground" },
  account_locked:    { label: "Account locked",           icon: Lock,          color: "text-destructive" },
  group_changed:     { label: "Group membership changed", icon: Users,         color: "text-blue-500" },
  admin_bypass:      { label: "Admin access",             icon: ShieldCheck,   color: "text-violet-500" },
};

function getEventMeta(type: string) {
  return (
    EVENT_META[type] ?? {
      label: type.replace(/_/g, " "),
      icon: Activity,
      color: "text-muted-foreground",
    }
  );
}

// ── Avatar ────────────────────────────────────────────────────────────────────

function Avatar({
  picture,
  name,
  email,
  uploading,
  onClick,
}: {
  picture: string | null;
  name: string | null;
  email: string;
  uploading: boolean;
  onClick: () => void;
}) {
  const initials = name
    ? name.split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase()
    : email[0].toUpperCase();

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={uploading}
      className="relative group size-20 rounded-full overflow-hidden shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {picture ? (
        <Image
          src={picture.startsWith("http") ? picture : `${API_BASE}${picture}`}
          alt={name ?? email}
          width={80}
          height={80}
          className="size-full object-cover"
          unoptimized
        />
      ) : (
        <div className="size-full bg-primary/15 flex items-center justify-center">
          <span className="text-2xl font-semibold text-primary">{initials}</span>
        </div>
      )}
      <div
        className={cn(
          "absolute inset-0 bg-black/40 flex items-center justify-center",
          "opacity-0 group-hover:opacity-100 transition-opacity",
          uploading && "opacity-100"
        )}
      >
        {uploading ? (
          <Loader2 className="size-5 text-white animate-spin" />
        ) : (
          <Camera className="size-5 text-white" />
        )}
      </div>
    </button>
  );
}

// ── Section ───────────────────────────────────────────────────────────────────

function Section({
  icon: Icon,
  title,
  description,
  children,
}: {
  icon: React.ElementType;
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <div className="flex items-center gap-3 px-5 py-4 border-b border-border bg-muted/20">
        <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
          <Icon className="size-4 text-primary" />
        </div>
        <div>
          <p className="text-sm font-semibold text-foreground">{title}</p>
          <p className="text-xs text-muted-foreground">{description}</p>
        </div>
      </div>
      <div className="p-5 space-y-4">{children}</div>
    </div>
  );
}

// ── Filter helpers ────────────────────────────────────────────────────────────

const FILTERS: { key: ActivityFilter; label: string }[] = [
  { key: "today", label: "Today" },
  { key: "week",  label: "This Week" },
  { key: "month", label: "This Month" },
  { key: "all",   label: "All" },
];

function startOf(filter: ActivityFilter): Date | null {
  const now = new Date();
  if (filter === "today") {
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  }
  if (filter === "week") {
    const d = new Date(now);
    d.setDate(d.getDate() - d.getDay()); // Sunday
    d.setHours(0, 0, 0, 0);
    return d;
  }
  if (filter === "month") {
    return new Date(now.getFullYear(), now.getMonth(), 1);
  }
  return null; // "all" — no cutoff
}

// ── Page ─────────────────────────────────────────────────────────────────────

// ── Admin read-only user view ─────────────────────────────────────────────────

function AdminUserView({ user, loading }: { user: SessionUser | null; loading: boolean }) {
  const qc = useQueryClient();
  const userId = user?.id ?? "";

  const { data: eventsData, isLoading: loadingEvents } = useQuery({
    queryKey: queryKeys.profile.events(userId),
    queryFn: () =>
      apiClient.get<AuthEvent[]>(`/auth/events/${userId}`).then((d) => d.slice(0, 20)),
    enabled: !!userId,
    staleTime: 0,
  });

  const events = useMemo(() => eventsData ?? [], [eventsData]);

  // ── Edit state (admin editing another user's name / picture) ─────────────
  const [fullName, setFullName] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);
  const [savedProfile, setSavedProfile] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // ── Admin-triggered password reset ────────────────────────────────────────
  const [sendingReset, setSendingReset] = useState(false);
  const [resetSent, setResetSent] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  async function handleSendPasswordReset() {
    if (!user) return;
    setSendingReset(true);
    setResetError(null);
    try {
      await apiClient.post("/users/send-password-reset", { email: user.email });
      setResetSent(true);
      setTimeout(() => setResetSent(false), 2500);
    } catch (err) {
      setResetError(err instanceof Error ? err.message : "Failed to send password reset email.");
    } finally {
      setSendingReset(false);
    }
  }

  // Reset the editable name whenever we switch to viewing a different user.
  const seededUserIdRef = useRef<string | null>(null);
  useEffect(() => {
    if (!user || seededUserIdRef.current === user.id) return;
    seededUserIdRef.current = user.id;
    setFullName(user.full_name ?? "");
  }, [user]);

  function applyUpdatedProfile(updated: UserProfile) {
    qc.setQueryData<SessionUser | undefined>(
      queryKeys.users.detail(userId),
      (old) =>
        old
          ? {
              ...old,
              full_name: updated.full_name,
              profile: old.profile
                ? { ...old.profile, full_name: updated.full_name, picture: updated.picture }
                : { id: updated.id, full_name: updated.full_name, picture: updated.picture },
            }
          : old,
    );
  }

  async function handleSaveProfile() {
    setSavingProfile(true);
    setProfileError(null);
    try {
      const form = new FormData();
      form.append("full_name", fullName.trim());
      const updated = await apiClient.patchForm<UserProfile>(
        `/user_profiles/${userId}/update`,
        form,
      );
      applyUpdatedProfile(updated);
      setSavedProfile(true);
      setTimeout(() => setSavedProfile(false), 2500);
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : "Failed to save profile.");
    } finally {
      setSavingProfile(false);
    }
  }

  async function handleAvatarChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingAvatar(true);
    setProfileError(null);
    try {
      const form = new FormData();
      form.append("picture", file);
      if (fullName.trim()) form.append("full_name", fullName.trim());
      const updated = await apiClient.patchForm<UserProfile>(
        `/user_profiles/${userId}/update`,
        form,
      );
      applyUpdatedProfile(updated);
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : "Failed to upload picture.");
    } finally {
      setUploadingAvatar(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  return (
    <div className="flex h-[calc(100vh-3.5rem)]">
      <aside className="flex flex-col w-60 shrink-0 border-r border-border bg-card h-full overflow-y-auto">
        <Link
          href="/settings/users"
          className={cn(
            "flex items-center gap-2 px-4 py-2.5 border-b border-border shrink-0",
            "text-xs text-muted-foreground hover:text-primary hover:bg-primary/5 dark:hover:bg-primary/10",
            "transition-colors duration-150 group"
          )}
        >
          <ArrowLeft className="size-3 transition-transform duration-150 group-hover:-translate-x-0.5" />
          <Users className="size-3" />
          <span className="font-medium">Back to Users</span>
        </Link>
        <div className="flex items-center gap-2.5 px-4 py-3.5 border-b border-border shrink-0">
          <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
            <UserCircle2 className="size-4 text-primary" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-bold text-foreground leading-tight truncate">User Profile</p>
            <p className="text-[10px] text-muted-foreground leading-tight truncate">Admin view</p>
          </div>
        </div>
        <nav className="flex-1 px-3 py-3 space-y-0.5">
          <div className={cn("flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium", "bg-primary/10 text-primary")}>
            <UserCircle2 className="size-4 shrink-0" />
            <span className="truncate">Profile</span>
          </div>
        </nav>
      </aside>

      <div className="flex flex-col flex-1 min-w-0">
        <div className="flex items-center px-6 py-3 border-b border-border bg-card/50 shrink-0">
          <span className="text-sm font-medium text-foreground">
            {loading ? "Loading…" : (user?.full_name ?? user?.email ?? "User Profile")}
          </span>
        </div>

        <div className="flex-1 overflow-auto p-6">
          {loading ? (
            <div className="space-y-3">
              <Skeleton className="h-32 rounded-xl" />
              <Skeleton className="h-24 rounded-xl" />
              <Skeleton className="h-24 rounded-xl" />
            </div>
          ) : !user ? (
            <div className="flex items-center justify-center py-24">
              <p className="text-sm text-muted-foreground">User not found.</p>
            </div>
          ) : (
            <div className="space-y-4 max-w-2xl">
              {/* Identity card — editable: admins can update name + picture */}
              <div className="rounded-xl border border-border bg-card p-5">
                <div className="flex items-center gap-5">
                  <Avatar
                    picture={user.profile?.picture ?? null}
                    name={fullName || user.full_name}
                    email={user.email}
                    uploading={uploadingAvatar}
                    onClick={() => fileInputRef.current?.click()}
                  />
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={handleAvatarChange}
                  />
                  <div className="flex-1 min-w-0 space-y-1.5">
                    <Input
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="Full name"
                      className="h-9 max-w-sm text-sm font-semibold"
                    />
                    <div className="flex items-center gap-1.5 text-sm text-muted-foreground">
                      <Mail className="size-3.5 shrink-0" />
                      <span className="truncate">{user.email}</span>
                    </div>
                    {user.last_login && (
                      <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                        <Clock className="size-3 shrink-0" />
                        <span>Last login: {new Date(user.last_login).toLocaleString()}</span>
                      </div>
                    )}
                  </div>
                  <div className="flex flex-col items-end gap-1.5 shrink-0">
                    {user.is_admin && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-violet-500/10 text-violet-600 dark:text-violet-400 border border-violet-500/20">
                        <ShieldCheck className="size-2.5" /> Administrator
                      </span>
                    )}
                    {user.is_locked ? (
                      <span className="inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold bg-red-500/10 text-red-600 border border-red-500/20">Locked</span>
                    ) : user.active ? (
                      <span className="inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/10 text-emerald-600 border border-emerald-500/20">Active</span>
                    ) : (
                      <span className="inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold bg-muted text-muted-foreground border border-border">Inactive</span>
                    )}
                    {!user.email_verified && (
                      <span className="inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/10 text-amber-600 border border-amber-500/20">Unverified</span>
                    )}
                  </div>
                </div>

                {profileError && (
                  <p className="mt-3 text-xs text-destructive">{profileError}</p>
                )}
                {resetError && (
                  <p className="mt-3 text-xs text-destructive">{resetError}</p>
                )}

                <div className="mt-4 flex justify-end gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={handleSendPasswordReset}
                    disabled={sendingReset}
                    className="h-8 gap-1.5 text-xs"
                  >
                    {sendingReset ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : resetSent ? (
                      <Check className="size-3.5" />
                    ) : (
                      <KeyRound className="size-3.5" />
                    )}
                    {resetSent ? "Email sent!" : "Reset Password"}
                  </Button>
                  <Button
                    size="sm"
                    onClick={handleSaveProfile}
                    disabled={savingProfile}
                    className="h-8 gap-1.5 text-xs"
                  >
                    {savingProfile ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : savedProfile ? (
                      <Check className="size-3.5" />
                    ) : (
                      <Save className="size-3.5" />
                    )}
                    {savedProfile ? "Saved!" : "Save Changes"}
                  </Button>
                </div>
              </div>

              {/* Groups card */}
              <div className="rounded-xl border border-border bg-card overflow-hidden">
                <div className="flex items-center gap-3 px-5 py-3.5 border-b border-border bg-muted/20">
                  <div className="flex items-center justify-center size-7 rounded-lg bg-primary/10">
                    <ShieldCheck className="size-3.5 text-primary" />
                  </div>
                  <p className="text-sm font-semibold text-foreground">Security Groups</p>
                </div>
                <div className="p-4">
                  {user.groups.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No groups assigned.</p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {user.groups.map((g) => (
                        <div key={g.id} className="flex flex-col gap-0.5 rounded-lg border border-border bg-muted/30 px-3 py-2">
                          <span className="text-xs font-semibold text-foreground">{g.name}</span>
                          <span className="text-[10px] text-muted-foreground">{g.app_name} · {g.permissions.join(", ")}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Linked partner card */}
              <div className="rounded-xl border border-border bg-card overflow-hidden">
                <div className="flex items-center gap-3 px-5 py-3.5 border-b border-border bg-muted/20">
                  <div className="flex items-center justify-center size-7 rounded-lg bg-primary/10">
                    <Building2 className="size-3.5 text-primary" />
                  </div>
                  <p className="text-sm font-semibold text-foreground">Linked Partner</p>
                </div>
                <div className="p-4">
                  {user.partner ? (
                    <div className="flex items-center gap-2.5">
                      <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 shrink-0">
                        <Building2 className="size-3.5 text-primary" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-foreground truncate">{user.partner.name}</p>
                        <p className="text-[11px] text-muted-foreground">Partner account</p>
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground">No partner linked.</p>
                  )}
                </div>
              </div>

              {/* Account activity card */}
              <div className="rounded-xl border border-border bg-card overflow-hidden">
                <div className="flex items-center gap-3 px-5 py-3.5 border-b border-border bg-muted/20">
                  <div className="flex items-center justify-center size-7 rounded-lg bg-primary/10">
                    <Activity className="size-3.5 text-primary" />
                  </div>
                  <p className="text-sm font-semibold text-foreground">Account Activity</p>
                </div>
                <div className="p-4">
                  {loadingEvents ? (
                    <div className="space-y-2">
                      {Array.from({ length: 4 }).map((_, i) => (
                        <Skeleton key={i} className="h-8 rounded-lg" />
                      ))}
                    </div>
                  ) : events.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No activity recorded.</p>
                  ) : (
                    <div className="space-y-1">
                      {events.map((ev) => {
                        const meta = getEventMeta(ev.event_type);
                        const Icon = meta.icon;
                        return (
                          <div key={ev.id} className="flex items-center gap-3 px-3 py-2 rounded-lg hover:bg-muted/30 transition-colors">
                            <Icon className={cn("size-3.5 shrink-0", meta.color)} />
                            <span className="text-xs text-foreground flex-1">{meta.label}</span>
                            <span className="text-[11px] text-muted-foreground whitespace-nowrap">
                              {new Date(ev.created_at).toLocaleString()}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function ProfilePage() {
  const { state, refreshUser } = useAuth();
  const { formatDateTime } = useSettings();
  const searchParams = useSearchParams();
  const viewingUserId = searchParams.get("userId");
  const email = state.status === "authenticated" ? state.user.email : "";
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  const isAdminViewingOther =
    viewingUserId !== null &&
    state.status === "authenticated" &&
    state.user.is_admin &&
    viewingUserId !== state.user.id;

  const { data: viewedUser = null, isLoading: loadingViewedUser } = useQuery({
    queryKey: queryKeys.users.detail(viewingUserId ?? ""),
    queryFn: () => apiClient.get<SessionUser>(`/users/${viewingUserId}`),
    enabled: !!viewingUserId && isAdminViewingOther,
    staleTime: 0,
  });

  // ── Profile state ─────────────────────────────────────────────────────────
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [fullName, setFullName] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);
  const [savedProfile, setSavedProfile] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // ── Password state ────────────────────────────────────────────────────────
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [savedPassword, setSavedPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);

  // ── Signature PIN dialog ──────────────────────────────────────────────────
  const [pinOpen, setPinOpen] = useState(false);

  // ── Events filter state ───────────────────────────────────────────────────
  const [activityFilter, setActivityFilter] = useState<ActivityFilter>("today");

  // ── Own profile query ─────────────────────────────────────────────────────
  const { data: profileData, isLoading: loadingProfile } = useQuery({
    queryKey: queryKeys.profile.me(),
    queryFn: () => apiClient.get<UserProfile>("/user_profiles/me"),
    staleTime: 0,
  });

  // ── Seed form fields from profile data (once) ─────────────────────────────
  const profileSeededRef = useRef(false);
  useEffect(() => {
    if (!profileData || profileSeededRef.current) return;
    profileSeededRef.current = true;
    setProfile(profileData);
    setFullName(profileData.full_name ?? "");
  }, [profileData]);

  // ── Own linked partner query ──────────────────────────────────────────────
  const { data: meData } = useQuery({
    queryKey: queryKeys.profile.partner(),
    queryFn: () => apiClient.get<{ partner: LinkedPartner | null }>("/users/me"),
    staleTime: 0,
  });

  const linkedPartner: LinkedPartner | null | undefined =
    meData === undefined ? undefined : (meData.partner ?? null);

  // ── Own auth events query — admin only ────────────────────────────────────
  const { data: eventsRaw, isLoading: loadingEvents } = useQuery({
    queryKey: queryKeys.profile.events("me"),
    queryFn: () =>
      apiClient.get<AuthEvent[]>("/auth/events/me").then((d) => d.slice(0, 50)),
    enabled: isAdmin,
    staleTime: 0,
  });

  const events = useMemo(() => eventsRaw ?? [], [eventsRaw]);

  // ── Filtered events ───────────────────────────────────────────────────────
  const filteredEvents = useMemo(() => {
    const cutoff = startOf(activityFilter);
    if (!cutoff) return events;
    return events.filter((e) => new Date(e.created_at) >= cutoff);
  }, [events, activityFilter]);

  // ── Save profile ──────────────────────────────────────────────────────────
  async function handleSaveProfile() {
    setSavingProfile(true);
    setProfileError(null);
    try {
      const form = new FormData();
      form.append("full_name", fullName.trim());
      const updated = await apiClient.patchForm<UserProfile>("/user_profiles/update", form);
      setProfile(updated);
      await refreshUser();
      setSavedProfile(true);
      setTimeout(() => setSavedProfile(false), 2500);
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : "Failed to save profile.");
    } finally {
      setSavingProfile(false);
    }
  }

  // ── Avatar upload ─────────────────────────────────────────────────────────
  async function handleAvatarChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingAvatar(true);
    setProfileError(null);
    try {
      const form = new FormData();
      form.append("picture", file);
      if (fullName.trim()) form.append("full_name", fullName.trim());
      const updated = await apiClient.patchForm<UserProfile>("/user_profiles/update", form);
      setProfile(updated);
      await refreshUser();
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : "Failed to upload picture.");
    } finally {
      setUploadingAvatar(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  // ── Change password ───────────────────────────────────────────────────────
  async function handleChangePassword() {
    if (newPassword !== confirmPassword) {
      setPasswordError("New passwords do not match.");
      return;
    }
    setSavingPassword(true);
    setPasswordError(null);
    try {
      await apiClient.post("/users/change-password", {
        current_password: currentPassword,
        new_password: newPassword,
        new_password_confirm: confirmPassword,
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setSavedPassword(true);
      setTimeout(() => setSavedPassword(false), 2500);
    } catch (err) {
      setPasswordError(err instanceof Error ? err.message : "Failed to change password.");
    } finally {
      setSavingPassword(false);
    }
  }

  if (isAdminViewingOther) {
    return <AdminUserView user={viewedUser} loading={loadingViewedUser} />;
  }

  return (
    <div className="flex h-[calc(100vh-3.5rem)]">

      {/* ── Sidebar ─────────────────────────────────────────────────── */}
      <aside className="flex flex-col w-60 shrink-0 border-r border-border bg-card h-full overflow-y-auto">
        <Link
          href="/apps"
          className={cn(
            "flex items-center gap-2 px-4 py-2.5 border-b border-border shrink-0",
            "text-xs text-muted-foreground hover:text-primary hover:bg-primary/5 dark:hover:bg-primary/10",
            "transition-colors duration-150 group"
          )}
        >
          <ArrowLeft className="size-3 transition-transform duration-150 group-hover:-translate-x-0.5" />
          <LayoutGrid className="size-3" />
          <span className="font-medium">My Apps</span>
        </Link>

        <div className="flex items-center gap-2.5 px-4 py-3.5 border-b border-border shrink-0">
          <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
            <UserCircle2 className="size-4 text-primary" />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-bold text-foreground leading-tight truncate">My Profile</p>
            <p className="text-[10px] text-muted-foreground leading-tight truncate">Account &amp; Security</p>
          </div>
        </div>

        <nav className="flex-1 px-3 py-3 space-y-0.5">
          <div className={cn(
            "flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium",
            "bg-primary/10 text-primary"
          )}>
            <UserCircle2 className="size-4 shrink-0" />
            <span className="truncate">Profile</span>
          </div>
        </nav>
      </aside>

      {/* ── Main area ───────────────────────────────────────────────── */}
      <div className="flex flex-col flex-1 min-w-0">

        {/* Header */}
        <div className="flex items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
          <span className="text-sm font-medium text-foreground">My Profile</span>
          <div className="flex items-center gap-2">
            {profileError && (
              <p className="text-xs text-destructive">{profileError}</p>
            )}
            <Button
              size="sm"
              onClick={handleSaveProfile}
              disabled={savingProfile || loadingProfile}
              className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-white"
            >
              {savingProfile ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : savedProfile ? (
                <Check className="size-3.5" />
              ) : (
                <Save className="size-3.5" />
              )}
              {savedProfile ? "Saved!" : "Save Changes"}
            </Button>
          </div>
        </div>

        {/* Two-column content */}
        <div className="flex-1 overflow-auto">
          <div className="flex gap-5 p-6 min-h-full">

            {/* ── Left column: Profile + Password ─────────────────── */}
            <div className="flex flex-col gap-5 flex-1 min-w-0">

              {/* Profile Information */}
              <Section
                icon={UserCircle2}
                title="Profile Information"
                description="Update your display name and profile picture"
              >
                <div className="flex items-center gap-5">
                  {loadingProfile ? (
                    <Skeleton className="size-20 rounded-full shrink-0" />
                  ) : (
                    <>
                      <Avatar
                        picture={profile?.picture ?? null}
                        name={profile?.full_name ?? null}
                        email={email}
                        uploading={uploadingAvatar}
                        onClick={() => fileInputRef.current?.click()}
                      />
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept="image/*"
                        className="hidden"
                        onChange={handleAvatarChange}
                      />
                    </>
                  )}
                  <div className="flex-1 space-y-3">
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                        Full Name
                      </label>
                      {loadingProfile ? (
                        <Skeleton className="h-9 w-full rounded-md" />
                      ) : (
                        <Input
                          value={fullName}
                          onChange={(e) => setFullName(e.target.value)}
                          placeholder="Your full name"
                          className="h-9 text-sm bg-muted/30"
                        />
                      )}
                    </div>
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                        Email Address
                      </label>
                      <Input
                        value={email}
                        readOnly
                        disabled
                        className="h-9 text-sm bg-muted/30 cursor-not-allowed opacity-60"
                      />
                    </div>
                  </div>
                </div>
                <p className="text-xs text-muted-foreground">
                  Click the avatar to upload a new profile picture. Supported formats: JPG, PNG, GIF.
                </p>
              </Section>

              {/* Linked Partner */}
              <Section
                icon={Building2}
                title="Linked Partner"
                description="Partner record associated with your account"
              >
                {linkedPartner === undefined ? (
                  <div className="flex items-center gap-2 text-muted-foreground text-sm">
                    <Loader2 className="size-3.5 animate-spin shrink-0" />
                    Loading…
                  </div>
                ) : linkedPartner ? (
                  <div className="flex items-center gap-3">
                    <div className="flex items-center justify-center size-9 rounded-lg bg-primary/10 shrink-0">
                      <Building2 className="size-4 text-primary" />
                    </div>
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-foreground truncate">{linkedPartner.name}</p>
                      <p className="text-xs text-muted-foreground">Linked partner record</p>
                    </div>
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">No partner record linked to your account.</p>
                )}
              </Section>

              {/* Change Password */}
              <Section
                icon={Lock}
                title="Change Password"
                description="Update your account password"
              >
                <div className="space-y-3">
                  <div className="space-y-1.5">
                    <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                      Current Password
                    </label>
                    <Input
                      type="password"
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                      placeholder="Enter current password"
                      className="h-9 text-sm bg-muted/30"
                      autoComplete="current-password"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                        New Password
                      </label>
                      <Input
                        type="password"
                        value={newPassword}
                        onChange={(e) => setNewPassword(e.target.value)}
                        placeholder="Enter new password"
                        className="h-9 text-sm bg-muted/30"
                        autoComplete="new-password"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                        Confirm New Password
                      </label>
                      <Input
                        type="password"
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        placeholder="Confirm new password"
                        className="h-9 text-sm bg-muted/30"
                        autoComplete="new-password"
                      />
                    </div>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Minimum 12 characters with uppercase, lowercase, number, and special character.
                  </p>
                </div>
                <div className="flex items-center gap-3 pt-1">
                  {passwordError && (
                    <p className="text-xs text-destructive flex-1">{passwordError}</p>
                  )}
                  <Button
                    size="sm"
                    onClick={handleChangePassword}
                    disabled={savingPassword || !currentPassword || !newPassword || !confirmPassword}
                    className={cn(
                      "h-8 gap-1.5 text-xs ml-auto",
                      savedPassword
                        ? "bg-emerald-600 hover:bg-emerald-600 text-white"
                        : "bg-primary hover:bg-primary/85 text-white"
                    )}
                  >
                    {savingPassword ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : savedPassword ? (
                      <Check className="size-3.5" />
                    ) : (
                      <KeyRound className="size-3.5" />
                    )}
                    {savedPassword ? "Password Updated!" : "Change Password"}
                  </Button>
                </div>
              </Section>

              {/* Signature PIN */}
              <Section
                icon={ShieldCheck}
                title="Signature PIN"
                description="Your 4–6 digit PIN for electronically signing submissions and approvals."
              >
                <div className="flex items-center gap-3">
                  <p className="text-xs text-muted-foreground flex-1">
                    Set a PIN, or replace your current one. Your account password is required.
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setPinOpen(true)}
                    className="h-8 gap-1.5 text-xs"
                  >
                    <KeyRound className="size-3.5" />
                    Set / Change PIN
                  </Button>
                </div>
              </Section>
              <SignaturePinDialog open={pinOpen} onClose={() => setPinOpen(false)} />

              <TrustedBrowsersSection />
            </div>

            {/* ── Right column: Recent Activity — admins only ──────── */}
            {isAdmin && (
            <div className="w-80 shrink-0 flex flex-col">
              <div className="rounded-xl border border-border bg-card overflow-hidden flex flex-col h-full">

                {/* Section header */}
                <div className="flex items-center gap-3 px-5 py-4 border-b border-border bg-muted/20 shrink-0">
                  <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
                    <Activity className="size-4 text-primary" />
                  </div>
                  <div>
                    <p className="text-sm font-semibold text-foreground">Account Activity</p>
                    <p className="text-xs text-muted-foreground">Sign-in and security events</p>
                  </div>
                </div>

                {/* Filter tabs */}
                <div className="flex items-center gap-1 px-4 py-2.5 border-b border-border bg-muted/10 shrink-0">
                  {FILTERS.map((f) => (
                    <button
                      key={f.key}
                      onClick={() => setActivityFilter(f.key)}
                      className={cn(
                        "px-2.5 py-1 rounded-md text-xs font-medium transition-colors",
                        activityFilter === f.key
                          ? "bg-primary text-white"
                          : "text-muted-foreground hover:text-foreground hover:bg-muted"
                      )}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>

                {/* Events list */}
                <div className="flex-1 overflow-y-auto p-4">
                  {loadingEvents ? (
                    <div className="space-y-3">
                      {Array.from({ length: 5 }).map((_, i) => (
                        <div key={i} className="flex items-center gap-3">
                          <Skeleton className="size-7 rounded-full shrink-0" />
                          <div className="flex-1 space-y-1.5">
                            <Skeleton className="h-3.5 w-28 rounded" />
                            <Skeleton className="h-3 w-36 rounded" />
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : filteredEvents.length === 0 ? (
                    <div className="flex flex-col items-center justify-center py-10 gap-2">
                      <Activity className="size-8 text-muted-foreground/30" />
                      <p className="text-sm text-muted-foreground text-center">
                        No activity{activityFilter !== "all" ? " for this period" : ""}.
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-1">
                      {filteredEvents.map((event, i) => {
                        const meta = getEventMeta(event.event_type);
                        const Icon = meta.icon;
                        return (
                          <div key={event.id}>
                            <div className="flex items-start gap-3 py-2">
                              <div
                                className={cn(
                                  "flex items-center justify-center size-7 rounded-full bg-muted shrink-0 mt-0.5",
                                  meta.color
                                )}
                              >
                                <Icon className="size-3.5" />
                              </div>
                              <div className="flex-1 min-w-0">
                                <p className="text-sm font-medium text-foreground leading-snug">
                                  {meta.label}
                                </p>
                                <p className="text-xs text-muted-foreground mt-0.5">
                                  {formatDateTime(event.created_at)}
                                </p>
                                {event.ip_address && (
                                  <p className="text-[11px] text-muted-foreground/60 mt-0.5">
                                    {event.ip_address}
                                  </p>
                                )}
                              </div>
                            </div>
                            {i < filteredEvents.length - 1 && (
                              <div className="ml-10 border-t border-border/50" />
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            </div>
            )}

          </div>
        </div>
      </div>
    </div>
  );
}
