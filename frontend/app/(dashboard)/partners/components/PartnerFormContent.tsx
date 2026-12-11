"use client";

import { useState, useEffect, useRef } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Building2, User, AlertCircle, Loader2, Plus, X, Tag } from "lucide-react";
import { cn } from "@/lib/utils";
import { fetchPricelists, pricelistDisplayName } from "@/lib/products";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useDismiss } from "@/lib/use-dismiss";
import { listUserDirectory } from "@/lib/user-directory";
import {
  createPartner,
  updatePartner,
  getPartner,
  getPartners,
  getTags,
  createTag,
  setPartnerTags,
  linkPartnerUser,
  unlinkPartnerUser,
  type PartnerCreate,
  type PartnerUpdate,
  type PartnerResponse,
  type PartnerType,
  type TagSummary,
} from "@/lib/partners";

// The details an individual takes from its parent company (the backend's
// INHERITED_FIELDS). Copied, not linked: each stays the contact's own to edit.
const INHERITED = [
  "address_line1",
  "address_line2",
  "city",
  "state",
  "postal_code",
  "country",
  "phone",
  "website",
  "tax_id",
  "currency",
  "payment_terms",
] as const;
type Inherited = (typeof INHERITED)[number];
type InheritedValues = Record<Inherited, string>;

function inheritedValues(p: Partial<Pick<PartnerResponse, Inherited>> | null): InheritedValues {
  return Object.fromEntries(
    INHERITED.map((f) => [f, p?.[f] == null ? "" : String(p[f])]),
  ) as InheritedValues;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function Field({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

function TextInput({
  value,
  onChange,
  placeholder,
  type = "text",
  className,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  type?: string;
  className?: string;
}) {
  return (
    <input
      type={type}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      className={cn(
        "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary",
        className,
      )}
    />
  );
}

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
      </div>
      <div className="p-4 grid grid-cols-1 sm:grid-cols-2 gap-4">{children}</div>
    </div>
  );
}

// ── Tag selector ──────────────────────────────────────────────────────────────

const TAG_COLORS = [
  "#ef4444", "#f97316", "#f59e0b", "#22c55e",
  "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899",
];

function TagSelector({
  selectedTags,
  onChange,
}: {
  selectedTags: TagSummary[];
  onChange: (tags: TagSummary[]) => void;
}) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [newColor, setNewColor] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Creating a tag is governed by `partner_tags`, attaching one by `partners:
  // update` — so a Contact Admin with only Partner Tag User may pick from the
  // list but not add to it. Search and select therefore stay live below; only
  // the create affordance is withdrawn (NAP-197).
  const tagPerms = useAppPermissions("partner_tags");

  const qc = useQueryClient();
  const { data: allTags = [] } = useQuery({
    queryKey: queryKeys.partners.tags(),
    queryFn: () => getTags(),
    staleTime: 5 * 60 * 1000,
  });

  const { mutate: doCreateTag, isPending: creating } = useMutation({
    mutationFn: (params: { name: string; color?: string }) => createTag(params),
    onSuccess: (tag) => {
      qc.invalidateQueries({ queryKey: queryKeys.partners.tags() });
      onChange([...selectedTags, tag]);
      setSearch("");
      setNewColor(null);
      setCreateError(null);
      setOpen(false);
    },
    // The recovery path handles one specific failure: someone else created the
    // same name first, so the right answer is to attach theirs. It used to run
    // for *every* error and return silently, which turned a 403 into a dead
    // button (NAP-197) — so anything it cannot resolve is now surfaced.
    onError: async (err) => {
      const fresh = await getTags().catch(() => allTags);
      const existing = fresh.find(
        (t) => t.name.toLowerCase() === search.trim().toLowerCase(),
      );
      if (existing && !selectedTags.some((s) => s.id === existing.id)) {
        onChange([...selectedTags, existing]);
        setSearch("");
        setCreateError(null);
        setOpen(false);
        return;
      }
      setCreateError(
        err instanceof Error ? err.message : "Failed to create the tag.",
      );
    },
  });

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, []);

  const filtered = allTags.filter(
    (t) =>
      t.name.toLowerCase().includes(search.toLowerCase()) &&
      !selectedTags.some((s) => s.id === t.id),
  );

  const exactMatch = allTags.some(
    (t) => t.name.toLowerCase() === search.trim().toLowerCase(),
  );

  function select(tag: TagSummary) {
    onChange([...selectedTags, tag]);
    setSearch("");
    setOpen(false);
  }

  function remove(id: string) {
    onChange(selectedTags.filter((s) => s.id !== id));
  }

  function handleCreate() {
    const trimmed = search.trim();
    if (!trimmed || creating) return;
    doCreateTag({ name: trimmed, color: newColor ?? undefined });
  }

  return (
    <div className="sm:col-span-2" ref={containerRef}>
      {/* Selected tag chips */}
      {selectedTags.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-2">
          {selectedTags.map((tag) => (
            <span
              key={tag.id}
              style={tag.color ? { borderColor: tag.color + "40", color: tag.color } : undefined}
              className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-0.5 text-xs font-medium text-muted-foreground"
            >
              {tag.name}
              <button
                type="button"
                onClick={() => remove(tag.id)}
                className="hover:opacity-70 leading-none"
                aria-label={`Remove ${tag.name}`}
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
        </div>
      )}

      {/* Search input */}
      <div className="relative">
        <div className="flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 focus-within:ring-1 focus-within:ring-primary">
          <Tag className="size-3.5 text-muted-foreground shrink-0" />
          <input
            value={search}
            onChange={(e) => { setSearch(e.target.value); setCreateError(null); setOpen(true); }}
            onFocus={() => setOpen(true)}
            placeholder="Search or create a tag…"
            className="flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground focus:outline-none"
          />
        </div>

        {open && (search || filtered.length > 0) && (
          <div className="absolute z-20 mt-1 w-full rounded-lg border border-border bg-card shadow-lg">
            {/* Existing tags list */}
            {filtered.length > 0 && (
              <div className="max-h-40 overflow-y-auto py-1">
                {filtered.map((tag) => (
                  <button
                    key={tag.id}
                    type="button"
                    onMouseDown={(e) => { e.preventDefault(); select(tag); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted/50 text-left"
                  >
                    <span
                      className="size-2.5 rounded-full shrink-0 border border-border/50"
                      style={{ background: tag.color ?? "var(--muted)" }}
                    />
                    {tag.name}
                  </button>
                ))}
              </div>
            )}

            {/* No permission to create — say so rather than offering a button
                that 403s, or (as before) one that silently does nothing. */}
            {search.trim() && !exactMatch && !tagPerms.canCreate && (
              <div className={cn("p-2", filtered.length > 0 && "border-t border-border")}>
                <div className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                  <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                  <span>
                    You do not have permission to create tags. You can attach an
                    existing tag, or ask an administrator to add
                    &ldquo;{search.trim()}&rdquo;.
                  </span>
                </div>
              </div>
            )}

            {/* Create new tag */}
            {search.trim() && !exactMatch && tagPerms.canCreate && (
              <div className={cn("p-2", filtered.length > 0 && "border-t border-border")}>
                <div className="flex items-center gap-2 px-1 mb-2">
                  <span className="text-[11px] text-muted-foreground">Color:</span>
                  {TAG_COLORS.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onMouseDown={(e) => { e.preventDefault(); setNewColor(newColor === c ? null : c); }}
                      className="size-4 rounded-full border-2 transition-transform hover:scale-110"
                      style={{
                        background: c,
                        borderColor: newColor === c ? "var(--foreground)" : "transparent",
                      }}
                      aria-label={c}
                    />
                  ))}
                </div>
                <button
                  type="button"
                  onMouseDown={(e) => { e.preventDefault(); handleCreate(); }}
                  disabled={creating}
                  className="w-full flex items-center gap-2 rounded-md px-3 py-2 text-sm text-primary hover:bg-muted/50 disabled:opacity-60 text-left"
                >
                  {creating
                    ? <Loader2 className="size-3.5 animate-spin" />
                    : <Plus className="size-3.5" />}
                  Create &ldquo;{search.trim()}&rdquo;
                  {newColor && (
                    <span className="size-2.5 rounded-full ml-1" style={{ background: newColor }} />
                  )}
                </button>
                {createError && (
                  <div className="mt-2 flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                    <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                    <span>{createError}</span>
                  </div>
                )}
              </div>
            )}

            {filtered.length === 0 && !search.trim() && (
              <p className="px-3 py-3 text-sm text-muted-foreground">
                Type to search or create a tag.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ── Props ─────────────────────────────────────────────────────────────────────

interface PartnerFormContentProps {
  mode: "create";
  partner?: undefined;
  onSaved?: (partner: PartnerResponse) => void;
  initialParentId?: string;
  initialType?: PartnerType;
}

interface PartnerFormEditProps {
  mode: "edit";
  partner: PartnerResponse;
  onSaved?: (partner: PartnerResponse) => void;
  onCancel?: () => void;
}

type Props = PartnerFormContentProps | PartnerFormEditProps;

// ── Component ─────────────────────────────────────────────────────────────────

export function PartnerFormContent(props: Props) {
  const router = useRouter();
  const isEdit = props.mode === "edit";
  const existing = isEdit ? props.partner : null;
  const initialParentId = !isEdit ? props.initialParentId : undefined;
  const initialType = !isEdit ? props.initialType : undefined;

  // ── Form state ────────────────────────────────────────────────────────────

  const [partnerType, setPartnerType] = useState<PartnerType>(
    existing?.partner_type ?? initialType ?? "company",
  );
  const [name, setName] = useState(existing?.name ?? "");
  const [ref, setRef] = useState(existing?.ref ?? "");
  const [isCustomer, setIsCustomer] = useState(existing?.is_customer ?? false);
  const [isVendor, setIsVendor] = useState(existing?.is_vendor ?? false);
  const [parentId, setParentId] = useState(existing?.parent_id ?? initialParentId ?? "");
  const [jobPosition, setJobPosition] = useState(existing?.job_position ?? "");
  const [email, setEmail] = useState(existing?.email ?? "");
  const [phone, setPhone] = useState(existing?.phone ?? "");
  const [mobile, setMobile] = useState(existing?.mobile ?? "");
  const [website, setWebsite] = useState(existing?.website ?? "");
  const [addressLine1, setAddressLine1] = useState(existing?.address_line1 ?? "");
  const [addressLine2, setAddressLine2] = useState(existing?.address_line2 ?? "");
  const [city, setCity] = useState(existing?.city ?? "");
  const [state, setState] = useState(existing?.state ?? "");
  const [postalCode, setPostalCode] = useState(existing?.postal_code ?? "");
  const [country, setCountry] = useState(existing?.country ?? "");
  const [currency, setCurrency] = useState(existing?.currency ?? "USD");
  const [taxId, setTaxId] = useState(existing?.tax_id ?? "");
  const [paymentTerms, setPaymentTerms] = useState(
    existing?.payment_terms != null ? String(existing.payment_terms) : "",
  );
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [pricelistId, setPricelistId] = useState(existing?.pricelist_id ?? "");
  const [selectedTags, setSelectedTags] = useState<TagSummary[]>(existing?.tags ?? []);

  const pricelistPerms = useAppPermissions("products");
  const { data: pricelistsPage } = useQuery({
    queryKey: queryKeys.products.pricelists({ forPartnerForm: true }),
    queryFn: () => fetchPricelists({ size: 100 }),
    enabled: pricelistPerms.canRead,
  });

  // Company search for parent selector
  const [companySearch, setCompanySearch] = useState(existing?.parent?.name ?? "");
  const [showCompanyDropdown, setShowCompanyDropdown] = useState(false);
  /* The name of the company actually picked, as opposed to what is being
     typed: leaving the picker without choosing puts this back, so the box
     never shows a company that is not the one saved. */
  const pickedCompany = useRef(existing?.parent?.name ?? "");
  const showPickedCompany = (name: string) => {
    pickedCompany.current = name;
    setCompanySearch(name);
  };
  const companyPicker = useRef<HTMLDivElement>(null);
  useDismiss(companyPicker, showCompanyDropdown, () => {
    setShowCompanyDropdown(false);
    setCompanySearch(pickedCompany.current);
  });

  // User picker
  const [userId, setUserId] = useState(existing?.user_id ?? "");
  const [userSearch, setUserSearch] = useState(existing?.user?.email ?? "");
  const [showUserDropdown, setShowUserDropdown] = useState(false);
  const pickedUser = useRef(existing?.user?.email ?? "");
  const userPicker = useRef<HTMLDivElement>(null);
  useDismiss(userPicker, showUserDropdown, () => {
    setShowUserDropdown(false);
    setUserSearch(pickedUser.current);
  });

  const [formError, setFormError] = useState<string | null>(null);

  const qc = useQueryClient();

  const setInherited: Record<Inherited, React.Dispatch<React.SetStateAction<string>>> = {
    address_line1: setAddressLine1,
    address_line2: setAddressLine2,
    city: setCity,
    state: setState,
    postal_code: setPostalCode,
    country: setCountry,
    phone: setPhone,
    website: setWebsite,
    tax_id: setTaxId,
    currency: setCurrency,
    payment_terms: setPaymentTerms,
  };
  // What the current company put in those fields (on a new partner, the
  // form's defaults). A field still holding it is the company's to replace
  // when another is picked; anything else was typed and stays. Unknown until
  // fetched when editing a contact that already has a company.
  const baseline = useRef<InheritedValues | null>(
    isEdit ? null : inheritedValues({ currency: "USD" }),
  );
  const pickSeq = useRef(0);
  const [filledFrom, setFilledFrom] = useState<string | null>(null);

  async function adoptParent(id: string) {
    const seq = ++pickSeq.current;
    const fetchPartner = (pid: string) =>
      qc.fetchQuery({ queryKey: queryKeys.partners.detail(pid), queryFn: () => getPartner(pid) });
    try {
      const [company, previous] = await Promise.all([
        fetchPartner(id),
        baseline.current === null && existing?.parent_id
          ? fetchPartner(existing.parent_id).then(inheritedValues)
          : Promise.resolve(baseline.current),
      ]);
      if (seq !== pickSeq.current) return; // a later pick, or a clear, won
      const next = inheritedValues(company);
      const before = previous ?? inheritedValues(null);
      for (const f of INHERITED) {
        setInherited[f]((mine) => (mine === "" || mine === before[f] ? next[f] : mine));
      }
      baseline.current = next;
      showPickedCompany(company.name);
      setFilledFrom(company.name);
    } catch {
      // The pick stands; the details are simply not copied.
    }
  }

  // Arriving from a company's "Add contact": the contact starts with the
  // company's details, as when the company is picked in the form.
  useEffect(() => {
    if (!initialParentId) return;
    if (initialType === "individual") {
      void adoptParent(initialParentId);
    } else {
      getPartner(initialParentId)
        .then((p) => showPickedCompany(p.name))
        .catch(() => {});
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const { data: companiesData } = useQuery({
    queryKey: ["partners", "company-search", companySearch],
    queryFn: () => getPartners({ q: companySearch || undefined, size: 20 }),
    enabled: partnerType === "individual",
    select: (data) => data.items.filter((p) => p.partner_type === "company"),
    staleTime: 30_000,
  });
  const companies = companiesData ?? [];

  // The shared directory, not /users/all: the latter is gated on the `users` app
  // right, which a Contact Admin does not hold — so this picker used to 403 and
  // render empty with no error (NAP-201). Unfiltered on purpose: an existing link
  // to a since-deactivated user must keep resolving in the field.
  const { data: allUsers = [] } = useQuery({
    queryKey: queryKeys.users.directory(),
    queryFn: () => listUserDirectory(),
    staleTime: 5 * 60 * 1000,
  });

  const filteredUsers = allUsers.filter((u) => {
    const q = userSearch.toLowerCase();
    return (
      u.email.toLowerCase().includes(q) ||
      (u.full_name ?? "").toLowerCase().includes(q)
    );
  });

  // ── Submit ────────────────────────────────────────────────────────────────

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: async () => {
      const payload: PartnerCreate & PartnerUpdate = {
        partner_type: partnerType,
        name: name.trim(),
        ref: ref.trim() || null,
        is_customer: isCustomer,
        is_vendor: isVendor,
        parent_id: partnerType === "individual" && parentId ? parentId : null,
        job_position: partnerType === "individual" && jobPosition.trim() ? jobPosition.trim() : null,
        email: email.trim() || null,
        phone: phone.trim() || null,
        mobile: mobile.trim() || null,
        website: website.trim() || null,
        address_line1: addressLine1.trim() || null,
        address_line2: addressLine2.trim() || null,
        city: city.trim() || null,
        state: state.trim() || null,
        postal_code: postalCode.trim() || null,
        country: country.trim() || null,
        currency: currency.trim().toUpperCase(),
        tax_id: taxId.trim() || null,
        payment_terms: paymentTerms ? parseInt(paymentTerms, 10) : null,
        notes: notes.trim() || null,
        // §8.12: pricelist is a commercial field — only sent for companies
        // (children inherit via propagation, PROD-304b).
        ...(partnerType === "company"
          ? { pricelist_id: pricelistId || null }
          : {}),
      };

      let saved: PartnerResponse;
      if (isEdit) {
        // user_id is intentionally NOT sent via PUT — linking/unlinking is a
        // delete-gated operation handled by the dedicated endpoints below.
        saved = await updatePartner(existing!.id, payload);
        const original = existing!.user_id ?? "";
        const next = userId || "";
        if (next !== original) {
          if (original) saved = await unlinkPartnerUser(saved.id);
          if (next) saved = await linkPartnerUser(saved.id, next);
        }
      } else {
        // On create the user link rides along in the body (validated server-side
        // for tenant membership + uniqueness).
        saved = await createPartner({ ...payload, user_id: userId || null });
      }
      // Persist the tag assignment via the dedicated endpoint (set semantics);
      // the partner create/update payload does not handle tags.
      saved = await setPartnerTags(saved.id, selectedTags.map((t) => t.id));
      return saved;
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: queryKeys.partners.all() });
      props.onSaved?.(saved);
      if (!isEdit) {
        router.push(`/partners/${saved.id}`);
      }
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) { setFormError("Name is required."); return; }
    if (currency.trim().length !== 3) { setFormError("Currency must be a 3-letter ISO code (e.g. USD)."); return; }
    setFormError(null);
    save();
  }

  function handleCancel() {
    if (isEdit) {
      props.onCancel?.();
    } else {
      router.back();
    }
  }

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">
            Partners <span className="mx-1 opacity-40">/</span>
            {isEdit ? "Edit" : "New Partner"}
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            {isEdit ? `Edit ${existing!.name}` : "New Partner"}
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleCancel}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            {isEdit ? "Save Changes" : "Save Partner"}
          </button>
        </div>
      </div>

      {/* Scrollable body */}
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {(formError ?? saveError) && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError ?? saveError?.message}
          </div>
        )}

        {/* Type selector */}
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium text-muted-foreground">Partner Type</p>
          <div className="grid grid-cols-2 gap-3">
            {([
              { value: "company" as const,    label: "Company",    Icon: Building2, desc: "An organization or business" },
              { value: "individual" as const, label: "Individual", Icon: User,      desc: "A person or contact" },
            ] as const).map(({ value, label, Icon, desc }) => (
              <button
                key={value}
                type="button"
                onClick={() => setPartnerType(value)}
                className={cn(
                  "flex items-center gap-3 rounded-xl border-2 p-4 text-left transition-all",
                  partnerType === value
                    ? "border-primary bg-primary/5 text-foreground"
                    : "border-border bg-card text-muted-foreground hover:border-border/80 hover:bg-muted/20",
                )}
              >
                <div
                  className={cn(
                    "flex items-center justify-center size-9 rounded-lg shrink-0",
                    partnerType === value ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground",
                  )}
                >
                  <Icon className="size-5" />
                </div>
                <div>
                  <p className="font-semibold text-sm text-foreground">{label}</p>
                  <p className="text-[11px] text-muted-foreground">{desc}</p>
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* General Information */}
        <SectionCard title="General Information">
          <Field label="Name" required>
            <TextInput value={name} onChange={setName} placeholder="Partner name" />
          </Field>
          <Field label="Reference">
            <TextInput value={ref} onChange={setRef} placeholder="Custom reference ID" />
          </Field>
          {partnerType === "individual" && (
            <>
              <Field label="Job Position">
                <TextInput value={jobPosition} onChange={setJobPosition} placeholder="e.g. Director of Sales" />
              </Field>
              <Field label="Parent Company">
                <div ref={companyPicker} className="relative">
                  <TextInput
                    value={companySearch}
                    onChange={(v) => { setCompanySearch(v); setShowCompanyDropdown(true); }}
                    placeholder="Search company…"
                    className="w-full"
                  />
                  {showCompanyDropdown && companies.length > 0 && (
                    <div className="absolute z-10 mt-1 w-full rounded-lg border border-border bg-card shadow-lg max-h-48 overflow-y-auto">
                      {companies.map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => {
                            setParentId(c.id);
                            showPickedCompany(c.name);
                            setShowCompanyDropdown(false);
                            if (c.id !== parentId) void adoptParent(c.id);
                          }}
                          className="w-full text-left px-3 py-2 text-sm hover:bg-muted/50 transition-colors"
                        >
                          {c.name}
                        </button>
                      ))}
                    </div>
                  )}
                  {parentId && (
                    <button
                      type="button"
                      aria-label="Clear parent company"
                      onClick={() => {
                        pickSeq.current++;
                        setParentId("");
                        showPickedCompany("");
                        setFilledFrom(null);
                      }}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs text-muted-foreground hover:text-foreground"
                    >
                      ✕
                    </button>
                  )}
                </div>
                {filledFrom && parentId && (
                  <p className="text-[11px] text-muted-foreground">
                    Address, phone, website and financial details filled from {filledFrom}.
                    Change anything you need.
                  </p>
                )}
              </Field>
            </>
          )}
          <Field label="Tags">
            <TagSelector selectedTags={selectedTags} onChange={setSelectedTags} />
          </Field>
          <Field label="Linked User">
            <div ref={userPicker} className="relative">
              <TextInput
                value={userSearch}
                onChange={(v) => { setUserSearch(v); setShowUserDropdown(true); }}
                placeholder="Search by email or name…"
                className="w-full"
              />
              {showUserDropdown && filteredUsers.length > 0 && (
                <div className="absolute z-10 mt-1 w-full rounded-lg border border-border bg-card shadow-lg max-h-48 overflow-y-auto">
                  {filteredUsers.map((u) => (
                    <button
                      key={u.id}
                      type="button"
                      onClick={() => {
                        setUserId(u.id);
                        pickedUser.current = u.email;
                        setUserSearch(u.email);
                        setShowUserDropdown(false);
                      }}
                      className="w-full text-left px-3 py-2 text-sm hover:bg-muted/50 transition-colors"
                    >
                      <span className="text-foreground">{u.email}</span>
                      {u.full_name && (
                        <span className="ml-2 text-xs text-muted-foreground">{u.full_name}</span>
                      )}
                    </button>
                  ))}
                </div>
              )}
              {userId && (
                <button
                  type="button"
                  onClick={() => { setUserId(""); pickedUser.current = ""; setUserSearch(""); }}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs text-muted-foreground hover:text-foreground"
                >
                  ✕
                </button>
              )}
            </div>
          </Field>
          <div className="sm:col-span-2">
            <p className="text-xs font-medium text-muted-foreground mb-2">Role</p>
            <div className="flex items-center gap-4">
              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={isCustomer}
                  onChange={(e) => setIsCustomer(e.target.checked)}
                  className="size-4 rounded border-border accent-primary"
                />
                <span className="text-sm text-foreground">Customer</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={isVendor}
                  onChange={(e) => setIsVendor(e.target.checked)}
                  className="size-4 rounded border-border accent-primary"
                />
                <span className="text-sm text-foreground">Vendor</span>
              </label>
            </div>
          </div>
        </SectionCard>

        {/* Contact Details */}
        <SectionCard title="Contact Details">
          <Field label="Email">
            <TextInput value={email} onChange={setEmail} placeholder="contact@example.com" type="email" />
          </Field>
          <Field label="Phone">
            <TextInput value={phone} onChange={setPhone} placeholder="+1 (555) 000-0000" type="tel" />
          </Field>
          <Field label="Mobile">
            <TextInput value={mobile} onChange={setMobile} placeholder="+1 (555) 000-0000" type="tel" />
          </Field>
          <Field label="Website">
            <TextInput value={website} onChange={setWebsite} placeholder="https://example.com" type="url" />
          </Field>
        </SectionCard>

        {/* Address */}
        <SectionCard title="Address">
          <div className="sm:col-span-2">
            <Field label="Address Line 1">
              <TextInput value={addressLine1} onChange={setAddressLine1} placeholder="Street address" />
            </Field>
          </div>
          <div className="sm:col-span-2">
            <Field label="Address Line 2">
              <TextInput value={addressLine2} onChange={setAddressLine2} placeholder="Apt, suite, unit, etc." />
            </Field>
          </div>
          <Field label="City">
            <TextInput value={city} onChange={setCity} placeholder="City" />
          </Field>
          <Field label="State / Province">
            <TextInput value={state} onChange={setState} placeholder="State or province" />
          </Field>
          <Field label="Postal Code">
            <TextInput value={postalCode} onChange={setPostalCode} placeholder="00000" />
          </Field>
          <Field label="Country">
            <TextInput value={country} onChange={setCountry} placeholder="United States" />
          </Field>
        </SectionCard>

        {/* Financial */}
        <SectionCard title="Financial">
          <Field label="Currency">
            <TextInput
              value={currency}
              onChange={(v) => setCurrency(v.toUpperCase().slice(0, 3))}
              placeholder="USD"
              className="uppercase"
            />
          </Field>
          <Field label="Tax ID">
            <TextInput value={taxId} onChange={setTaxId} placeholder="e.g. 12-3456789" />
          </Field>
          <Field label="Payment Terms">
            <div className="relative">
              {/* `w-full` is load-bearing: every other field stretches because
                  it is a flex item of `Field`, but this one sits inside the
                  relative wrapper the suffix is positioned against, where a bare
                  input falls back to its intrinsic width and leaves "days"
                  stranded at the cell edge (NAP-198). */}
              <TextInput
                value={paymentTerms}
                onChange={(v) => setPaymentTerms(v.replace(/\D/g, ""))}
                placeholder="30"
                type="text"
                className="w-full pr-10"
              />
              <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-muted-foreground">
                days
              </span>
            </div>
          </Field>
        </SectionCard>

        {/* Pricelist (§8.12) — feature-gated on products read */}
        {pricelistPerms.canRead && (
          <SectionCard title="Pricelist">
            {partnerType === "individual" ? (
              <Field label="Customer Pricelist">
                <div className="text-sm text-muted-foreground">
                  {parentId ? (
                    <>
                      Managed on the{" "}
                      <Link
                        href={`/partners/${parentId}`}
                        className="text-blue-600 hover:underline"
                      >
                        parent company
                      </Link>
                      {existing?.parent_id === parentId && existing?.resolved_pricelist_name
                        ? ` — currently ${existing.resolved_pricelist_name}.`
                        : "."}
                    </>
                  ) : (
                    "Assign a parent company to inherit its pricelist."
                  )}
                </div>
              </Field>
            ) : (
              <Field label="Customer Pricelist">
                <select
                  className="w-full rounded-lg border border-gray-200 px-3 py-2 text-sm"
                  value={pricelistId}
                  onChange={(e) => setPricelistId(e.target.value)}
                >
                  <option value="">
                    {existing?.resolved_pricelist_name
                      ? `(auto: ${existing.resolved_pricelist_name})`
                      : "(auto-resolved)"}
                  </option>
                  {(pricelistsPage?.items ?? []).map((pl) => (
                    <option key={pl.id} value={pl.id}>
                      {pricelistDisplayName(pl)}
                    </option>
                  ))}
                </select>
              </Field>
            )}
          </SectionCard>
        )}

        {/* Notes */}
        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="px-4 py-3 border-b border-border bg-muted/20">
            <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Notes</h2>
          </div>
          <div className="p-4">
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Internal notes about this partner…"
              rows={4}
              className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary resize-none"
            />
          </div>
        </div>
      </div>
    </form>
  );
}
