"use client";

import { useDeferredValue, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, Loader2, Star, User } from "lucide-react";

import { PartnerCombobox } from "@/components/shared/PartnerCombobox";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { getPartner, type PartnerResponse, type PartnerSummary } from "@/lib/partners";
import { listUserDirectory } from "@/lib/user-directory";
import { fetchSaleTags } from "@/lib/sales";
import {
  PRIORITY_LABELS,
  createOpportunity,
  fetchDuplicates,
  fetchTeams,
  updateOpportunity,
  type CrmOpportunity,
  type CrmOpportunityCreatePayload,
  type CrmOpportunityUpdatePayload,
} from "@/lib/crm";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

const input =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60";
const label = "text-xs font-medium text-muted-foreground";

type Props =
  | { mode: "create" }
  | { mode: "edit"; opportunity: CrmOpportunity; onSaved: (o: CrmOpportunity) => void; onCancel: () => void };

/**
 * One form for a new opportunity and for editing an open one. Odoo's form
 * minus what the export never used (UTM fields, recurring revenue, the
 * address block); the contact fields are a snapshot, so a prospect needs no
 * contact record yet. Picking a customer fills them from the contact record
 * all the same (QA round 1, Q1): a company offers its individuals as the
 * contact pick, an individual is the contact. Saving warns about an open
 * duplicate (same customer and name, or same email) but never blocks —
 * decision 24.
 *
 * Creating asks for neither a stage nor a probability (QA round 3): a new
 * opportunity starts in the first open stage, and the stage sets the
 * probability. Probability % is on the edit form only, as the override of
 * the stage's figure that lasts until the next move (decision 33).
 */
export function OpportunityForm(props: Props) {
  const router = useRouter();
  const qc = useQueryClient();
  const { defaultCurrency } = useSettings();
  const { state: auth } = useAuth();
  const me = auth.status === "authenticated" ? auth.user : null;
  const existing = props.mode === "edit" ? props.opportunity : null;

  const [name, setName] = useState(existing?.name ?? "");
  const [partner, setPartner] = useState<{ id: string; name: string } | null>(existing?.partner ?? null);
  const [contactName, setContactName] = useState(existing?.contact_name ?? "");
  const [email, setEmail] = useState(existing?.email ?? "");
  const [phone, setPhone] = useState(existing?.phone ?? "");
  const [jobTitle, setJobTitle] = useState(existing?.job_title ?? "");
  const [expectedRevenue, setExpectedRevenue] = useState(existing?.expected_revenue ?? "");
  // Edit only: a new opportunity takes its stage's probability.
  const [probability, setProbability] = useState(existing ? String(Math.round(Number(existing.probability))) : "");
  const [priority, setPriority] = useState(existing?.priority ?? 0);
  // A new opportunity is the creator's unless they say otherwise — shown by
  // name, not as "Me" (Q2). Editing keeps whatever it has, unassigned included.
  const [salespersonId, setSalespersonId] = useState(existing ? (existing.salesperson?.id ?? "") : (me?.id ?? ""));
  const [teamId, setTeamId] = useState(existing?.team?.id ?? "");
  const [expectedCloseOn, setExpectedCloseOn] = useState(existing?.expected_close_on ?? "");
  const [tagIds, setTagIds] = useState<string[]>(existing?.tags.map((t) => t.id) ?? []);
  const [source, setSource] = useState(existing?.source ?? "");
  const [referredBy, setReferredBy] = useState(existing?.referred_by ?? "");
  const [description, setDescription] = useState(existing?.description ?? "");
  const [validation, setValidation] = useState<string | null>(null);
  const [contactOpen, setContactOpen] = useState(false);
  // Bumped on every customer or contact pick so a slow answer to an earlier
  // pick cannot fill the fields after a later one.
  const pickSeq = useRef(0);

  const { data: teams = [] } = useQuery({ queryKey: queryKeys.crm.teams(), queryFn: () => fetchTeams() });
  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
  });
  const { data: tags = [] } = useQuery({ queryKey: queryKeys.sales.tags(), queryFn: fetchSaleTags });
  // The customer's record: a company's individuals are the contact pick.
  const { data: customer } = useQuery({
    queryKey: queryKeys.partners.detail(partner?.id ?? ""),
    queryFn: () => getPartner(partner?.id ?? ""),
    enabled: Boolean(partner),
  });
  const contacts: PartnerSummary[] =
    customer?.partner_type === "company" ? customer.children.filter((c) => c.partner_type === "individual") : [];
  const contactQuery = contactName.trim().toLowerCase();
  const contactMatches = contactQuery ? contacts.filter((c) => c.name.toLowerCase().includes(contactQuery)) : contacts;

  // The pickers are searchable (a company's whole directory is a long list).
  // The signed-in user is offered even before the directory answers, so a new
  // opportunity never shows an empty salesperson.
  const peopleOptions = [
    ...(existing ? [{ value: "", label: "Unassigned" }] : []),
    ...(me && !users.some((u) => u.id === me.id) ? [{ value: me.id, label: me.full_name ?? me.email }] : []),
    ...users.map((u) => ({ value: u.id, label: u.full_name ?? u.email })),
  ];
  const teamOptions = [{ value: "", label: "No team" }, ...teams.map((t) => ({ value: t.id, label: t.name }))];

  const loadPartner = (id: string) =>
    qc.fetchQuery({ queryKey: queryKeys.partners.detail(id), queryFn: () => getPartner(id) });
  /** Copy a contact record into the snapshot fields — only where the record
   *  has a value, so a blank on the record never wipes something typed. */
  const fillFrom = (p: PartnerResponse, withName: boolean) => {
    if (withName) setContactName(p.name);
    if (p.email) setEmail(p.email);
    if (p.phone) setPhone(p.phone);
    if (p.job_position) setJobTitle(p.job_position);
  };
  const onCustomerChange = (p: { id: string; name: string } | null) => {
    setPartner(p);
    setContactOpen(false);
    const seq = ++pickSeq.current;
    if (!p) return;
    loadPartner(p.id)
      .then((full) => {
        // An individual customer is the contact; a company's people are offered
        // in the Contact name pick instead.
        if (seq === pickSeq.current && full.partner_type === "individual") fillFrom(full, true);
      })
      .catch(() => undefined);
  };
  const pickContact = (c: PartnerSummary) => {
    setContactName(c.name);
    setContactOpen(false);
    const seq = ++pickSeq.current;
    loadPartner(c.id)
      .then((full) => {
        if (seq === pickSeq.current) fillFrom(full, false);
      })
      .catch(() => undefined);
  };

  const save = useMutation({
    mutationFn: (payload: CrmOpportunityCreatePayload | CrmOpportunityUpdatePayload) =>
      existing ? updateOpportunity(existing.id, payload) : createOpportunity(payload as CrmOpportunityCreatePayload),
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
      if (props.mode === "edit") props.onSaved(saved);
      else router.push(`/crm/opportunities/${saved.id}`);
    },
  });

  // Duplicate warning, a beat behind the typing so it does not fire per key.
  // It is for while the form is being filled in: once the save is under way
  // the check stops, or the refresh that follows a create would find the
  // record just saved and flash it as a duplicate of itself on the way to
  // its page (QA round 3, Q13).
  const dupName = useDeferredValue(name.trim());
  const dupEmail = useDeferredValue(email.trim());
  const dupParams = {
    name: partner ? dupName : undefined,
    partner_id: partner?.id,
    email: dupEmail || undefined,
    exclude_id: existing?.id,
  };
  const dupEnabled = Boolean((partner && dupName) || dupEmail) && !save.isPending && !save.isSuccess;
  const { data: duplicates = [] } = useQuery({
    queryKey: queryKeys.crm.duplicates(dupParams),
    queryFn: () => fetchDuplicates(dupParams),
    enabled: dupEnabled,
  });

  const submit = () => {
    if (!name.trim()) {
      setValidation("Give the opportunity a name.");
      return;
    }
    const revenue = expectedRevenue.trim() === "" ? "0" : expectedRevenue.trim();
    if (Number.isNaN(Number(revenue)) || Number(revenue) < 0) {
      setValidation("Expected revenue must be a number, 0 or more.");
      return;
    }
    const prob = probability.trim();
    if (prob !== "" && (Number.isNaN(Number(prob)) || Number(prob) < 0 || Number(prob) > 100)) {
      setValidation("Probability is a percentage between 0 and 100.");
      return;
    }
    setValidation(null);
    const payload: CrmOpportunityCreatePayload = {
      name: name.trim(),
      partner_id: partner?.id ?? null,
      contact_name: contactName.trim() || null,
      email: email.trim() || null,
      phone: phone.trim() || null,
      job_title: jobTitle.trim() || null,
      expected_revenue: revenue,
      priority,
      salesperson_id: salespersonId || null,
      team_id: teamId || null,
      expected_close_on: expectedCloseOn || null,
      source: source.trim() || null,
      referred_by: referredBy.trim() || null,
      description: description.trim() || null,
      tag_ids: tagIds,
    };
    // Edit only; on create the stage sets it. No stage on create either: the
    // backend starts a new opportunity in the first open stage, and a move
    // afterwards is a board drag or the stage bar, so the move rules apply.
    if (prob !== "") payload.probability = prob;
    if (existing && existing.state !== "open") {
      // A closed opportunity only takes notes, tags and priority; send just those.
      save.mutate({ description: payload.description, tag_ids: payload.tag_ids, priority, source: payload.source, referred_by: payload.referred_by });
      return;
    }
    save.mutate(payload);
  };

  const closed = existing !== null && existing.state !== "open";
  const toggleTag = (id: string) =>
    setTagIds((prev) => (prev.includes(id) ? prev.filter((t) => t !== id) : [...prev, id]));

  return (
    <div className="flex h-full flex-col">
      {props.mode === "create" && (
        <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
          <div>
            <p className="text-[11px] text-muted-foreground">CRM · Opportunities</p>
            <h1 className="text-base font-semibold leading-tight text-foreground">New Opportunity</h1>
          </div>
        </div>
      )}

      <div className="flex-1 overflow-auto px-5 py-4">
        <div className="mx-auto flex max-w-3xl flex-col gap-5">
          {duplicates.length > 0 && (
            <div className="flex items-start gap-2 rounded-lg border border-amber-300/60 bg-amber-50 px-4 py-3 text-xs text-amber-900 dark:border-amber-700/50 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle className="mt-px size-3.5 shrink-0" />
              <div>
                <p className="font-medium">
                  {duplicates.length === 1 ? "An open opportunity like this already exists." : `${duplicates.length} open opportunities like this already exist.`}
                </p>
                <ul className="mt-1 flex flex-col gap-0.5">
                  {duplicates.map((d) => (
                    <li key={d.id}>
                      <Link href={`/crm/opportunities/${d.id}`} className="underline hover:no-underline">
                        {d.name}
                      </Link>
                      {d.partner_name ? ` · ${d.partner_name}` : ""} · {d.stage_name}
                      {d.salesperson_name ? ` · ${d.salesperson_name}` : ""}
                      {d.match === "email" ? " · same email" : ""}
                    </li>
                  ))}
                </ul>
                <p className="mt-1 text-[11px] opacity-80">You can still save — this is a warning, not a block.</p>
              </div>
            </div>
          )}

          <section className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1 sm:col-span-2">
              <label htmlFor="opp-name" className={label}>
                Opportunity <span className="text-destructive">*</span>
              </label>
              <input id="opp-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={255} disabled={closed} placeholder="e.g. 90-day tox in mice" className={input} />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-partner" className={label}>Customer</label>
              <PartnerCombobox inputId="opp-partner" value={partner} onChange={onCustomerChange} disabled={closed} anyPartner />
            </div>
            <div className="relative flex flex-col gap-1">
              <label htmlFor="opp-contact" className={label}>Contact name</label>
              <input
                id="opp-contact"
                value={contactName}
                onChange={(e) => {
                  setContactName(e.target.value);
                  setContactOpen(true);
                }}
                onFocus={() => setContactOpen(true)}
                onBlur={() => setContactOpen(false)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setContactOpen(false);
                }}
                maxLength={128}
                disabled={closed}
                role={contacts.length > 0 ? "combobox" : undefined}
                aria-expanded={contacts.length > 0 ? contactOpen : undefined}
                aria-controls={contacts.length > 0 ? "opp-contact-options" : undefined}
                aria-autocomplete={contacts.length > 0 ? "list" : undefined}
                placeholder={contacts.length > 0 && customer ? `Pick one of ${customer.name}'s contacts` : undefined}
                className={input}
              />
              {contactOpen && contacts.length > 0 && (
                <ul
                  id="opp-contact-options"
                  role="listbox"
                  aria-label="Contacts"
                  className="absolute left-0 top-full z-20 mt-1 max-h-56 w-full overflow-auto rounded-lg border border-border bg-popover py-1 shadow-md"
                >
                  {contactMatches.length === 0 ? (
                    <li className="px-3 py-1.5 text-xs text-muted-foreground">No contact matches — the name stays as typed.</li>
                  ) : (
                    contactMatches.map((c) => (
                      <li
                        key={c.id}
                        role="option"
                        aria-selected={c.name === contactName}
                        onMouseDown={(e) => {
                          e.preventDefault();
                          pickContact(c);
                        }}
                        className="flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm hover:bg-accent/50"
                      >
                        <User className="size-3.5 shrink-0 text-muted-foreground" />
                        <span className="truncate">{c.name}</span>
                      </li>
                    ))
                  )}
                </ul>
              )}
              {customer?.partner_type === "company" && contacts.length === 0 && (
                <p className="text-[11px] text-muted-foreground">{customer.name} has no contacts on record yet — type the name.</p>
              )}
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-email" className={label}>Email</label>
              <input id="opp-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} disabled={closed} className={input} />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-phone" className={label}>Phone</label>
              <input id="opp-phone" value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={32} disabled={closed} className={input} />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-job" className={label}>Job title</label>
              <input id="opp-job" value={jobTitle} onChange={(e) => setJobTitle(e.target.value)} maxLength={128} disabled={closed} className={input} />
            </div>
          </section>

          <section className={cn("grid grid-cols-1 gap-4", existing ? "sm:grid-cols-3" : "sm:grid-cols-2")}>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-revenue" className={label}>Expected revenue ({defaultCurrency || "USD"})</label>
              <input id="opp-revenue" type="number" min="0" step="0.01" value={expectedRevenue} onChange={(e) => setExpectedRevenue(e.target.value)} disabled={closed} placeholder="0.00" className={input} />
            </div>
            {existing && (
              <div className="flex flex-col gap-1">
                <label htmlFor="opp-probability" className={label}>Probability %</label>
                <input id="opp-probability" type="number" min="0" max="100" step="1" value={probability} onChange={(e) => setProbability(e.target.value)} disabled={closed} placeholder="from the stage" className={input} />
              </div>
            )}
            <div className="flex flex-col gap-1">
              <span className={label}>Priority</span>
              <div className="flex h-9 items-center gap-1" role="radiogroup" aria-label="Priority">
                {[0, 1, 2, 3].map((p) => (
                  <button
                    key={p}
                    type="button"
                    role="radio"
                    aria-checked={priority === p}
                    aria-label={PRIORITY_LABELS[p]}
                    title={PRIORITY_LABELS[p]}
                    disabled={closed}
                    onClick={() => setPriority(p)}
                    className="rounded p-0.5 hover:bg-muted"
                  >
                    <Star className={cn("size-4", p > 0 && p <= priority ? "fill-amber-400 text-amber-400" : "text-muted-foreground/40", p === 0 && "opacity-0")} />
                    {p === 0 && <span className="sr-only">Low</span>}
                  </button>
                ))}
                <span className="ml-1 text-xs text-muted-foreground">{PRIORITY_LABELS[priority]}</span>
              </div>
            </div>
          </section>

          <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-salesperson" className={label}>Salesperson</label>
              <SearchableSelect
                id="opp-salesperson"
                value={salespersonId}
                onChange={setSalespersonId}
                options={peopleOptions}
                placeholder="Unassigned"
                searchPlaceholder="Search people…"
                disabled={closed}
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-team" className={label}>Sales team</label>
              <SearchableSelect
                id="opp-team"
                value={teamId}
                onChange={setTeamId}
                options={teamOptions}
                placeholder="No team"
                searchPlaceholder="Search teams…"
                disabled={closed}
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-closing" className={label}>Expected closing</label>
              <input id="opp-closing" type="date" value={expectedCloseOn} onChange={(e) => setExpectedCloseOn(e.target.value)} disabled={closed} className={input} />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-source" className={label}>Source</label>
              <input id="opp-source" value={source} onChange={(e) => setSource(e.target.value)} maxLength={64} placeholder="e.g. Conference, referral" className={input} />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="opp-referred" className={label}>Referred by</label>
              <input id="opp-referred" value={referredBy} onChange={(e) => setReferredBy(e.target.value)} maxLength={128} className={input} />
            </div>
          </section>

          {tags.length > 0 && (
            <section className="flex flex-col gap-2">
              <span className={label}>Tags</span>
              <div className="flex flex-wrap gap-1.5">
                {tags.map((t) => {
                  const on = tagIds.includes(t.id);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      aria-pressed={on}
                      onClick={() => toggleTag(t.id)}
                      className={cn(
                        "rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors",
                        on ? "border-primary bg-primary/10 text-primary" : "border-border text-muted-foreground hover:text-foreground",
                      )}
                      style={on && t.color ? { borderColor: t.color, color: t.color } : undefined}
                    >
                      {t.name}
                    </button>
                  );
                })}
              </div>
            </section>
          )}

          <section className="flex flex-col gap-1">
            <label htmlFor="opp-notes" className={label}>Internal notes</label>
            <textarea id="opp-notes" rows={4} value={description} onChange={(e) => setDescription(e.target.value)} className={cn(input, "resize-y")} />
          </section>

          {(validation || save.error) && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              <AlertCircle className="size-3.5 shrink-0" />
              {validation ?? messageFor(save.error)}
            </div>
          )}

          <div className="flex justify-end gap-2 pb-6">
            <button
              type="button"
              onClick={() => (props.mode === "edit" ? props.onCancel() : router.push("/crm/opportunities"))}
              className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={save.isPending}
              onClick={submit}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
            >
              {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
              {save.isPending ? "Saving…" : existing ? "Save changes" : "Create opportunity"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
