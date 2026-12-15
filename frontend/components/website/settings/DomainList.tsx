"use client";

/**
 * The addresses the site answers on: free addresses under the installation's
 * own domain and domains the company owns. One is the primary address, the
 * one links and search engines are given. "Check now" asks the address who
 * answers on it; it passes once the address reaches this site.
 *
 * The API returns the list whole, so search and sort happen here (both kept
 * in the URL).
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import {
  ErpInput,
  Field,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  DOMAIN_KIND_LABELS,
  WEB_LIMITS,
  addDomain,
  checkDomain,
  deleteDomain,
  listDomains,
  makeDomainPrimary,
  type Domain,
  type DomainKind,
  type SiteState,
} from "@/lib/website";

import { CRUMBS, FieldError, invalidateSite } from "./shared";

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

/** One part of a hostname: letters, digits and hyphens, no hyphen at either end. */
const LABEL = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/;

/** A typed domain as the server reads it: no scheme, no path, lower case. */
export function cleanHost(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/\.$/, "")
    .replace(/^https?:\/\//, "")
    .split("/")[0];
}

/** Why an address can't be added, or null. The server's `DomainCreate` rules. */
export function domainProblem(kind: DomainKind, raw: string, baseDomain: string | null): string | null {
  if (!raw.trim()) return kind === "subdomain" ? "Name is required." : "Domain is required.";
  if (kind === "subdomain") {
    const label = raw.trim().toLowerCase().replace(/\.$/, "");
    return LABEL.test(label)
      ? null
      : "Name can only have letters, digits and hyphens, and can't start or end with a hyphen.";
  }
  const host = cleanHost(raw);
  const labels = host.split(".");
  if (
    host.length > WEB_LIMITS.host ||
    labels.length < 2 ||
    !labels.every((part) => LABEL.test(part)) ||
    /^\d+$/.test(labels[labels.length - 1])
  ) {
    return "Domain must look like www.example.org.";
  }
  if (baseDomain && (host === baseDomain || host.endsWith(`.${baseDomain}`))) {
    return `Addresses under ${baseDomain} are free addresses: add one as a free address instead.`;
  }
  return null;
}

function AddDomainDialog({
  baseDomain,
  onClose,
  onAdded,
}: {
  baseDomain: string | null;
  onClose: () => void;
  onAdded: () => void;
}) {
  const [kind, setKind] = useState<DomainKind>(baseDomain ? "subdomain" : "custom");
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      addDomain({ kind, value: kind === "subdomain" ? value.trim().toLowerCase().replace(/\.$/, "") : cleanHost(value) }),
    onSuccess: () => {
      toast("Address added");
      onAdded();
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setError(fields.value ?? fields.kind ?? null);
      setFormError(formErrorFrom(err, "Couldn't add the address."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(Boolean(value.trim()) && !mutation.isPending && !mutation.isSuccess);
  const close = () => guard(onClose);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problem = domainProblem(kind, value, baseDomain);
    setError(problem);
    setFormError(null);
    if (!problem) mutation.mutate();
  };

  const choose = (next: DomainKind) => {
    setKind(next);
    setError(null);
    setFormError(null);
  };

  const choiceClass = (on: boolean, disabled = false) =>
    `flex items-start gap-2.5 rounded-lg border p-3 text-[13px] ${
      disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"
    } ${on ? "border-primary bg-primary/5" : "border-border"}`;

  return (
    <>
      <Modal open onClose={close} title="Add an address" maxWidth="max-w-lg">
        <form onSubmit={submit} noValidate className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="sr-only">Kind of address</legend>
            <label className={choiceClass(kind === "subdomain", !baseDomain)}>
              <input
                type="radio"
                name="domain-kind"
                className="mt-0.5 size-4 shrink-0"
                checked={kind === "subdomain"}
                disabled={!baseDomain}
                onChange={() => choose("subdomain")}
              />
              <span>
                <span className="block font-medium">{DOMAIN_KIND_LABELS.subdomain}</span>
                <span className="block text-muted-foreground">
                  {baseDomain
                    ? `A name of your choice in front of .${baseDomain}.`
                    : "Free addresses are not set up on this installation. Use your own domain."}
                </span>
              </span>
            </label>
            <label className={choiceClass(kind === "custom")}>
              <input
                type="radio"
                name="domain-kind"
                className="mt-0.5 size-4 shrink-0"
                checked={kind === "custom"}
                onChange={() => choose("custom")}
              />
              <span>
                <span className="block font-medium">{DOMAIN_KIND_LABELS.custom}</span>
                <span className="block text-muted-foreground">A domain you have bought, such as www.example.org.</span>
              </span>
            </label>
          </fieldset>

          {kind === "subdomain" ? (
            <Field label="Name" required>
              <div className="flex items-center gap-2">
                <ErpInput
                  autoFocus
                  value={value}
                  maxLength={63}
                  spellCheck={false}
                  autoComplete="off"
                  placeholder="yourname"
                  aria-invalid={error ? true : undefined}
                  onChange={(e) => {
                    setValue(e.target.value);
                    setError(null);
                    setFormError(null);
                  }}
                />
                <span className="max-w-[50%] shrink-0 truncate text-sm text-muted-foreground" title={`.${baseDomain}`}>
                  .{baseDomain}
                </span>
              </div>
              <FieldError message={error} />
            </Field>
          ) : (
            <>
              <Field label="Domain" required>
                <ErpInput
                  autoFocus
                  value={value}
                  maxLength={WEB_LIMITS.host}
                  spellCheck={false}
                  autoComplete="off"
                  placeholder="www.example.org"
                  aria-invalid={error ? true : undefined}
                  onChange={(e) => {
                    setValue(e.target.value);
                    setError(null);
                    setFormError(null);
                  }}
                />
                <FieldError message={error} />
              </Field>
              <div className="rounded-md border border-border bg-muted/40 px-3 py-2.5 text-[13px]">
                <p className="font-medium">Setting up your own domain</p>
                <ol className="mt-1 list-decimal space-y-0.5 pl-5 text-muted-foreground">
                  <li>Add the domain here.</li>
                  <li>Point the domain at this installation, as your administrator instructs.</li>
                  <li>Come back and press Check now. The check passes once the domain reaches this site.</li>
                </ol>
              </div>
            </>
          )}

          {formError && (
            <p role="alert" className="text-sm text-destructive">
              {formError}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <GhostButton onClick={close} disabled={mutation.isPending}>
              Cancel
            </GhostButton>
            <PrimaryButton type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Adding…" : "Add address"}
            </PrimaryButton>
          </div>
        </form>
      </Modal>
      {dialog}
    </>
  );
}

function DomainListInner({ state }: { state: SiteState }) {
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [adding, setAdding] = useState(false);
  const [toRemove, setToRemove] = useState<Domain | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const { data, error } = useQuery({ queryKey: queryKeys.website.domains(), queryFn: listDomains });

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.website.domains() });
    invalidateSite(queryClient);
  };

  const check = useMutation({
    mutationFn: (domain: Domain) => checkDomain(domain.id),
    onMutate: () => setActionError(null),
    onSuccess: (result) => {
      refresh();
      if (result.last_check_error) toast(`${result.hostname}: ${result.last_check_error}`, "error");
      else toast(`${result.hostname} reaches this site`);
    },
    onError: (err) => setActionError(formErrorFrom(err, "Couldn't check the address.")),
  });

  const primary = useMutation({
    mutationFn: (domain: Domain) => makeDomainPrimary(domain.id),
    onMutate: () => setActionError(null),
    onSuccess: (_, domain) => {
      refresh();
      toast(`${domain.hostname} is now the primary address`);
    },
    onError: (err) => setActionError(formErrorFrom(err, "Couldn't change the primary address.")),
  });

  const remove = useMutation({
    mutationFn: (domain: Domain) => deleteDomain(domain.id),
    onSuccess: () => {
      setToRemove(null);
      refresh();
      toast("Address removed");
    },
  });

  const all = data ?? [];
  const sortState = { sort: filters.sort, dir: filters.dir };
  const q = filters.q.trim().toLowerCase();
  const matching = q ? all.filter((d) => d.hostname.toLowerCase().includes(q)) : all;
  const rows = sortRows(matching, sortState, {
    hostname: (d) => d.hostname,
    kind: (d) => DOMAIN_KIND_LABELS[d.kind],
    is_primary: (d) => (d.is_primary ? 0 : 1),
    last_checked_at: (d) => (d.last_checked_at ? new Date(d.last_checked_at) : null),
  });
  const onSort = (field: string) => setFilters(nextSort(sortState, field));
  const busy = check.isPending || primary.isPending;

  return (
    <>
      <ListPage
        title="Addresses"
        crumbs={CRUMBS}
        actions={
          <PrimaryButton onClick={() => setAdding(true)}>
            <Plus className="size-3.5" aria-hidden="true" />
            Add an address
          </PrimaryButton>
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search addresses…"
            aria-label="Search addresses"
            maxLength={WEB_LIMITS.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
          />
        }
        footer={
          <span className="text-[13px] tabular-nums text-muted-foreground">
            {q ? `${rows.length} of ${all.length} addresses match` : `${all.length} ${all.length === 1 ? "address" : "addresses"}`}
          </span>
        }
      >
        {(error || actionError) && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {actionError ?? formErrorFrom(error, "Couldn't load the addresses.")}
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          The addresses visitors can type to reach the site. Links and search engines are given the primary one.
          {!state.base_domain && " Free addresses are not set up on this installation, so use a domain of your own."}
        </p>
        <ListTable
          minWidth="min-w-[860px]"
          head={
            <>
              <SortableTh field="hostname" state={sortState} onSort={onSort}>Address</SortableTh>
              <SortableTh field="kind" state={sortState} onSort={onSort}>Kind</SortableTh>
              <SortableTh field="is_primary" state={sortState} onSort={onSort}>Primary</SortableTh>
              <SortableTh field="last_checked_at" state={sortState} onSort={onSort}>Checked</SortableTh>
              <Th className="w-0"><span className="sr-only">Actions</span></Th>
            </>
          }
        >
          {rows.map((d) => {
            const checking = check.isPending && check.variables?.id === d.id;
            return (
              <Tr key={d.id}>
                <Td className="max-w-[20rem]">
                  <a
                    href={d.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="block truncate font-medium text-primary hover:underline"
                    title={d.hostname}
                  >
                    {d.hostname}
                  </a>
                </Td>
                <Td className="whitespace-nowrap">{DOMAIN_KIND_LABELS[d.kind]}</Td>
                <Td>{d.is_primary ? <StatusPill tone="info">Primary</StatusPill> : null}</Td>
                <Td className="max-w-[22rem]">
                  {d.last_checked_at === null ? (
                    <StatusPill tone="neutral">Not checked yet</StatusPill>
                  ) : d.last_check_error ? (
                    <>
                      <StatusPill tone="warn">Not working</StatusPill>
                      <span className="mt-1 block text-[13px] text-amber-800 dark:text-amber-300">{d.last_check_error}</span>
                      <span className="block text-xs text-muted-foreground">Checked {formatDateTime(d.last_checked_at)}</span>
                    </>
                  ) : (
                    <>
                      <StatusPill tone="good">Working</StatusPill>
                      <span className="mt-1 block text-xs text-muted-foreground">Checked {formatDateTime(d.last_checked_at)}</span>
                    </>
                  )}
                </Td>
                <Td>
                  <div className="flex items-center justify-end gap-1.5 whitespace-nowrap">
                    <GhostButton
                      onClick={() => check.mutate(d)}
                      disabled={busy}
                      title={busy && !checking ? "Wait for the other action to finish" : `Check ${d.hostname} now`}
                    >
                      {checking ? "Checking…" : "Check now"}
                    </GhostButton>
                    <GhostButton
                      onClick={() => primary.mutate(d)}
                      disabled={d.is_primary || busy}
                      title={d.is_primary ? "This is already the primary address" : `Make ${d.hostname} the primary address`}
                    >
                      Make primary
                    </GhostButton>
                    <GhostButton
                      onClick={() => {
                        remove.reset();
                        setToRemove(d);
                      }}
                      title={`Remove ${d.hostname}`}
                    >
                      Remove
                    </GhostButton>
                  </div>
                </Td>
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={5} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading addresses…"
                    : q
                      ? "No address matches this search."
                      : "No addresses yet. The site needs one before it can be switched on."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      {/* Mounted only while open, so it starts empty each time (CB-20). */}
      {adding && (
        <AddDomainDialog
          baseDomain={state.base_domain}
          onClose={() => setAdding(false)}
          onAdded={() => {
            setAdding(false);
            refresh();
          }}
        />
      )}

      <ConfirmDialog
        open={toRemove !== null}
        title={`Remove ${toRemove?.hostname ?? "this address"}?`}
        message={
          toRemove?.is_primary && all.length > 1
            ? "The site stops answering on this address, and another of its addresses becomes the primary one."
            : "The site stops answering on this address. Links that use it will no longer work."
        }
        confirmLabel="Remove"
        destructive
        pending={remove.isPending}
        error={remove.error ?? undefined}
        onConfirm={() => toRemove && remove.mutate(toRemove)}
        onCancel={() => setToRemove(null)}
      />
    </>
  );
}

export function DomainList() {
  return <WebsiteGate action="configure">{(_site, state) => <DomainListInner state={state} />}</WebsiteGate>;
}
