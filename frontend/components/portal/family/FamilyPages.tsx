"use client";

/**
 * The family portal's other pages: announcements (list and one), term
 * dates, and the account page (change password).
 */

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Pin } from "lucide-react";

import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RichTextView } from "@/components/shared/RichTextView";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { apiClient } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { fetchMyAnnouncement, fetchMyAnnouncements, fetchTermDates } from "@/lib/portal";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";

import { usePortalMe } from "./PortalShell";

const PAGE_SIZE = 10;

// ── Announcements ─────────────────────────────────────────────────────────────

export function FamilyAnnouncements() {
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters({ page: 1 });
  const params = { page: filters.page, size: PAGE_SIZE };
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.announcements(params),
    queryFn: () => fetchMyAnnouncements(params),
    placeholderData: (prev) => prev,
  });

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-foreground">Announcements</h1>
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : error || !data ? (
        <p role="alert" className="text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the announcements.")}
        </p>
      ) : data.items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No announcements from the school yet.</p>
      ) : (
        <ul className="space-y-2">
          {data.items.map((a) => (
            <li key={a.id}>
              <Link
                href={`/portal/announcements/${a.id}`}
                className="block rounded-xl border border-border bg-card p-4 hover:border-primary/40"
              >
                <span className="flex items-center gap-1.5">
                  {a.pinned && <Pin className="size-3.5 shrink-0 text-primary" aria-label="Pinned" />}
                  <span className="truncate font-medium text-foreground">{a.title}</span>
                </span>
                <span className="mt-0.5 block text-xs text-muted-foreground">
                  {[a.published_at && formatDate(a.published_at), a.audience_text].filter(Boolean).join(" · ")}
                </span>
                <RichTextView html={a.body} className="mt-2 line-clamp-3 text-[13px] text-muted-foreground" />
              </Link>
            </li>
          ))}
        </ul>
      )}
      {data && data.pages > 1 && (
        <div className="flex items-center justify-between text-[13px]">
          <button
            type="button"
            disabled={data.page <= 1}
            onClick={() => setFilters({ page: data.page - 1 })}
            className="rounded-md border border-border px-3 py-1.5 disabled:opacity-50"
          >
            Newer
          </button>
          <span className="text-muted-foreground">
            Page {data.page} of {data.pages}
          </span>
          <button
            type="button"
            disabled={data.page >= data.pages}
            onClick={() => setFilters({ page: data.page + 1 })}
            className="rounded-md border border-border px-3 py-1.5 disabled:opacity-50"
          >
            Older
          </button>
        </div>
      )}
    </div>
  );
}

export function FamilyAnnouncement() {
  const { id } = useParams<{ id: string }>();
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.announcement(id),
    queryFn: () => fetchMyAnnouncement(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error))
    return <RecordNotFound listHref="/portal/announcements" listLabel="Announcements" what="announcement" />;
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (error || !data)
    return (
      <p role="alert" className="text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this announcement.")}
      </p>
    );

  return (
    <article className="space-y-4">
      <Link href="/portal/announcements" className="inline-flex items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-3.5" aria-hidden="true" />
        Announcements
      </Link>
      <header>
        <h1 className="text-xl font-semibold text-foreground">{data.title}</h1>
        <p className="text-xs text-muted-foreground">
          {[data.published_at && formatDate(data.published_at), data.audience_text].filter(Boolean).join(" · ")}
        </p>
      </header>
      <div className="rounded-xl border border-border bg-card p-4">
        <RichTextView html={data.body} className="prose prose-sm max-w-none dark:prose-invert" />
      </div>
    </article>
  );
}

// ── Term dates ────────────────────────────────────────────────────────────────

export function FamilyTermDates() {
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.termDates(),
    queryFn: fetchTermDates,
  });
  const span = (a: string, b: string) => (a === b ? formatDate(a) : `${formatDate(a)} to ${formatDate(b)}`);

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-foreground">
        Term dates{data?.academic_year ? `, ${data.academic_year}` : ""}
      </h1>
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : error || !data ? (
        <p role="alert" className="text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the term dates.")}
        </p>
      ) : !data.academic_year ? (
        <p className="text-sm text-muted-foreground">The school hasn&apos;t set up this year&apos;s terms yet.</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          <section className="rounded-xl border border-border bg-card p-4">
            <h2 className="mb-2 text-[13px] font-medium text-muted-foreground">Terms</h2>
            <ul className="divide-y divide-border text-sm">
              {data.terms.map((t) => (
                <li key={t.name} className="py-1.5">
                  <span className="font-medium">{t.name}</span>
                  <span className="block text-xs text-muted-foreground">{span(t.start_date, t.end_date)}</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="rounded-xl border border-border bg-card p-4">
            <h2 className="mb-2 text-[13px] font-medium text-muted-foreground">Holidays and breaks</h2>
            {data.closures.length === 0 ? (
              <p className="text-sm text-muted-foreground">None listed.</p>
            ) : (
              <ul className="divide-y divide-border text-sm">
                {data.closures.map((c) => (
                  <li key={`${c.name}:${c.start_date}`} className="py-1.5">
                    <span className="font-medium">{c.name}</span>
                    <span className="block text-xs text-muted-foreground">{span(c.start_date, c.end_date)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

// ── My account ────────────────────────────────────────────────────────────────

type PasswordErrors = Record<string, string>;

export function FamilyAccount() {
  const { state } = useAuth();
  const { data: me } = usePortalMe();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<PasswordErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () =>
      apiClient.post("/users/change-password", {
        current_password: current,
        new_password: next,
        new_password_confirm: confirm,
      }),
    onSuccess: () => {
      setCurrent("");
      setNext("");
      setConfirm("");
      setErrors({});
      setFormError(null);
      toast("Password changed");
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(Object.keys(fields).length > 0 ? null : formErrorFrom(err, "The password couldn't be changed."));
    },
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problems: PasswordErrors = {};
    if (!current) problems.current_password = "Current password is required.";
    if (!next) problems.new_password = "New password is required.";
    if (!confirm) problems.new_password_confirm = "Type the new password again.";
    else if (next && next !== confirm) problems.new_password_confirm = "The two passwords don't match.";
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) save.mutate();
  };

  const user = state.status === "authenticated" ? state.user : null;
  const input = (
    key: string,
    label: string,
    value: string,
    onChange: (v: string) => void,
    autoComplete: string,
  ) => (
    <div className="space-y-1">
      <label className="block space-y-1">
      <span className="text-[13px] text-foreground">{label}</span>
      <input
        type="password"
        value={value}
        maxLength={128}
        autoComplete={autoComplete}
        aria-invalid={errors[key] ? true : undefined}
        aria-describedby={errors[key] ? `${key}-error` : undefined}
        onChange={(e) => {
          onChange(e.target.value);
          setErrors((prev) => clearField(prev, key));
        }}
        className="h-10 w-full rounded-md border border-border bg-card px-3 text-sm"
      />
      </label>
      {errors[key] && (
        <span id={`${key}-error`} role="alert" className="block text-xs text-destructive">
          {errors[key]}
        </span>
      )}
    </div>
  );

  return (
    <div className="max-w-md space-y-5">
      <h1 className="text-xl font-semibold text-foreground">My account</h1>
      <dl className="space-y-1 rounded-xl border border-border bg-card p-4 text-sm">
        <div>
          <dt className="text-xs text-muted-foreground">Name</dt>
          <dd>{me?.name ?? "—"}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">Signs in as</dt>
          <dd className="break-all">{user?.email ?? "—"}</dd>
        </div>
        <p className="pt-1 text-xs text-muted-foreground">To change your name or email address, please contact the school office.</p>
      </dl>

      {me?.kind === "staff" ? (
        <p className="text-sm text-muted-foreground">
          You sign in with your staff account. Change your password from your profile in the app.
        </p>
      ) : (
        <form onSubmit={submit} className="space-y-3 rounded-xl border border-border bg-card p-4">
          <h2 className="text-[15px] font-semibold">Change password</h2>
          {formError && (
            <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
              {formError}
            </p>
          )}
          {input("current_password", "Current password", current, setCurrent, "current-password")}
          {input("new_password", "New password", next, setNext, "new-password")}
          {input("new_password_confirm", "New password again", confirm, setConfirm, "new-password")}
          <button
            type="submit"
            disabled={save.isPending}
            className="h-10 w-full rounded-md bg-primary text-sm font-medium text-primary-foreground disabled:opacity-60"
          >
            {save.isPending ? "Saving…" : "Change password"}
          </button>
        </form>
      )}
    </div>
  );
}
