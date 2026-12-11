"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import {
  ChevronLeft,
  Mail,
  Phone,
  Smartphone,
  Globe,
  MapPin,
  DollarSign,
  FileText,
  AlertCircle,
  Loader2,
  ExternalLink,
  User,
  Building2,
  Plus,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  getPartner,
  deactivatePartner,
  activatePartner,
} from "@/lib/partners";
import { PartnerAvatar } from "./PartnerAvatar";
import { PartnerTypeBadge } from "./PartnerTypeBadge";
import { PartnerRoleBadge } from "./PartnerRoleBadge";
import { PartnerFormContent } from "./PartnerFormContent";
import { PartnerStatButtons } from "./PartnerStatButtons";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Modal } from "@/components/shared/Modal";
import { Chatter } from "@/components/shared/Chatter/Chatter";

// ── Helpers ───────────────────────────────────────────────────────────────────

function InfoRow({
  icon: Icon,
  label,
  value,
  href,
}: {
  icon: React.ElementType;
  label: string;
  value: string | null | undefined;
  href?: string;
}) {
  if (!value) return null;
  return (
    <div className="flex items-start gap-3 py-2.5 border-b border-border/60 last:border-0">
      <div className="flex items-center justify-center size-7 rounded-md bg-muted/50 shrink-0 mt-0.5">
        <Icon className="size-3.5 text-muted-foreground" />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-[10px] text-muted-foreground uppercase tracking-wide">{label}</p>
        {href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sm text-primary hover:underline inline-flex items-center gap-1 break-all"
          >
            {value}
            <ExternalLink className="size-3 shrink-0" />
          </a>
        ) : (
          <p className="text-sm text-foreground break-all">{value}</p>
        )}
      </div>
    </div>
  );
}

function SectionCard({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={cn("rounded-xl border border-border bg-card", className)}>
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

// ── Component ─────────────────────────────────────────────────────────────────

export function PartnerDetailContent({ partnerId }: { partnerId: string }) {
  const router = useRouter();

  const qc = useQueryClient();
  const [editMode, setEditMode] = useState(false);
  const [showDeactivateModal, setShowDeactivateModal] = useState(false);
  const [showActivateModal, setShowActivateModal] = useState(false);

  const { data: partner, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.partners.detail(partnerId),
    queryFn: () => getPartner(partnerId),
    staleTime: 0,
  });

  const {
    mutate: deactivate,
    isPending: deactivating,
    error: deactivateError,
  } = useMutation({
    mutationFn: () => deactivatePartner(partner!.id),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.partners.detail(partnerId), updated);
      qc.invalidateQueries({ queryKey: queryKeys.partners.all() });
    },
  });

  // Reactivation used to be impossible: nothing in the UI or the API could set
  // `is_active` back to true, so a deactivated partner was a dead end (NAP-199).
  const {
    mutate: activate,
    isPending: activating,
    error: activateError,
  } = useMutation({
    mutationFn: () => activatePartner(partner!.id),
    onSuccess: (updated) => {
      qc.setQueryData(queryKeys.partners.detail(partnerId), updated);
      qc.invalidateQueries({ queryKey: queryKeys.partners.all() });
    },
  });

  function handleDeactivateClick() {
    if (!partner?.is_active) return;
    setShowDeactivateModal(true);
  }

  function handleActivateClick() {
    if (partner?.is_active) return;
    setShowActivateModal(true);
  }

  function handleActivateConfirm() {
    activate(undefined, {
      onSuccess: () => setShowActivateModal(false),
    });
  }

  function handleDeactivateConfirm() {
    deactivate(undefined, {
      onSuccess: () => setShowDeactivateModal(false),
    });
  }

  // ── Loading state ─────────────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="flex flex-col h-full">
        <div className="flex items-center gap-3 px-5 py-3.5 border-b border-border bg-card/50 shrink-0 animate-pulse">
          <div className="size-8 rounded-full bg-muted" />
          <div className="flex-1 space-y-1.5">
            <div className="h-3 bg-muted rounded w-40" />
            <div className="h-2.5 bg-muted rounded w-24" />
          </div>
        </div>
        <div className="flex-1 overflow-auto px-4 py-5 grid grid-cols-1 lg:grid-cols-3 gap-4 items-start">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="rounded-xl border border-border bg-card p-4 animate-pulse space-y-3">
              <div className="h-3 bg-muted rounded w-24" />
              <div className="h-3 bg-muted rounded w-full" />
              <div className="h-3 bg-muted rounded w-3/4" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (error || !partner) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-10 text-destructive/50" />
        <p className="text-sm text-muted-foreground">{error?.message ?? "Partner not found"}</p>
        <button
          onClick={() => router.push("/partners")}
          className="text-xs text-primary hover:underline"
        >
          Back to Partners
        </button>
      </div>
    );
  }

  // ── Edit mode ─────────────────────────────────────────────────────────────

  if (editMode) {
    return (
      <PartnerFormContent
        mode="edit"
        partner={partner}
        onSaved={(updated) => { qc.setQueryData(queryKeys.partners.detail(partnerId), updated); setEditMode(false); }}
        onCancel={() => setEditMode(false)}
      />
    );
  }

  // ── View mode ─────────────────────────────────────────────────────────────

  const address = [
    partner.address_line1,
    partner.address_line2,
    [partner.city, partner.state, partner.postal_code].filter(Boolean).join(", "),
    partner.country,
  ]
    .filter(Boolean)
    .join("\n");

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => router.push("/partners")}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 transition-colors shrink-0"
          >
            <ChevronLeft className="size-4" />
          </button>
          <PartnerAvatar name={partner.name} partnerType={partner.partner_type} size="sm" />
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h1 className="text-base font-semibold text-foreground leading-tight truncate">
                {partner.name}
              </h1>
              {!partner.is_active && (
                <span className="inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium bg-muted text-muted-foreground">
                  Inactive
                </span>
              )}
            </div>
            <div className="flex items-center gap-2 mt-0.5">
              <PartnerTypeBadge type={partner.partner_type} />
              <PartnerRoleBadge isCustomer={partner.is_customer} isVendor={partner.is_vendor} />
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <PermissionGate appId="partners" action="update">
            <button
              onClick={() => setEditMode(true)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Edit
            </button>
          </PermissionGate>
          {partner.is_active ? (
            <PermissionGate appId="partners" action="delete">
              <button
                onClick={handleDeactivateClick}
                disabled={deactivating}
                className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
              >
                {deactivating && <Loader2 className="size-3.5 animate-spin" />}
                Deactivate
              </button>
            </PermissionGate>
          ) : (
            <PermissionGate appId="partners" action="delete">
              <button
                onClick={handleActivateClick}
                disabled={activating}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {activating && <Loader2 className="size-3.5 animate-spin" />}
                Activate
              </button>
            </PermissionGate>
          )}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-auto px-4 py-5">
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start max-w-6xl">

          {/* Left column — identity */}
          <div className="lg:col-span-1 flex flex-col gap-4">
            {/* Identity card */}
            <div className="rounded-xl border border-border bg-card p-5 flex flex-col items-center text-center gap-3">
              <PartnerAvatar name={partner.name} partnerType={partner.partner_type} size="xl" />
              <div>
                <h2 className="font-bold text-lg text-foreground">{partner.name}</h2>
                {partner.job_position && (
                  <p className="text-sm text-muted-foreground mt-0.5">{partner.job_position}</p>
                )}
                {partner.parent && (
                  <button
                    onClick={() => router.push(`/partners/${partner.parent!.id}`)}
                    className="text-sm text-primary hover:underline mt-0.5"
                  >
                    {partner.parent.name}
                  </button>
                )}
              </div>
              <div className="flex items-center gap-1.5 flex-wrap justify-center">
                <PartnerTypeBadge type={partner.partner_type} />
                <PartnerRoleBadge isCustomer={partner.is_customer} isVendor={partner.is_vendor} />
              </div>
              {partner.ref && (
                <p className="text-[11px] text-muted-foreground bg-muted/50 rounded-md px-2.5 py-1">
                  Ref: {partner.ref}
                </p>
              )}
            </div>

            {/* Tags */}
            {partner.tags.length > 0 && (
              <SectionCard title="Tags">
                <div className="py-3 flex flex-wrap gap-1.5">
                  {partner.tags.map((tag) => (
                    <span
                      key={tag.id}
                      style={tag.color ? { borderColor: tag.color + "40", color: tag.color } : undefined}
                      className="inline-flex items-center rounded-full border border-border px-2.5 py-0.5 text-xs font-medium text-muted-foreground"
                    >
                      {tag.name}
                    </span>
                  ))}
                </div>
              </SectionCard>
            )}

            {/* Financial */}
            <SectionCard title="Financial">
              <InfoRow icon={DollarSign} label="Currency" value={partner.currency} />
              <InfoRow icon={FileText} label="Tax ID" value={partner.tax_id} />
              {partner.payment_terms != null && (
                <InfoRow icon={FileText} label="Payment Terms" value={`${partner.payment_terms} days`} />
              )}
            </SectionCard>
          </div>

          {/* Right column — details */}
          <div className="lg:col-span-2 flex flex-col gap-4">
            {/* Contact */}
            <SectionCard title="Contact Details">
              <InfoRow icon={Mail} label="Email" value={partner.email} href={partner.email ? `mailto:${partner.email}` : undefined} />
              <InfoRow icon={Phone} label="Phone" value={partner.phone} href={partner.phone ? `tel:${partner.phone}` : undefined} />
              <InfoRow icon={Smartphone} label="Mobile" value={partner.mobile} href={partner.mobile ? `tel:${partner.mobile}` : undefined} />
              <InfoRow icon={Globe} label="Website" value={partner.website} href={partner.website ?? undefined} />
            </SectionCard>

            {/* Address */}
            {address && (
              <SectionCard title="Address">
                <InfoRow icon={MapPin} label="Location" value={address} />
              </SectionCard>
            )}

            {/* Linked Account */}
            {partner.user && (
              <SectionCard title="Linked Account">
                <InfoRow icon={User} label="User" value={partner.user.email} />
              </SectionCard>
            )}

            {/* Notes */}
            {partner.notes && (
              <SectionCard title="Notes">
                <p className="py-3 text-sm text-foreground whitespace-pre-wrap">{partner.notes}</p>
              </SectionCard>
            )}

            {/* Child contacts (if company) */}
            {partner.partner_type === "company" && (
              <div className="rounded-xl border border-border bg-card overflow-hidden">
                <div className="px-4 py-3 border-b border-border bg-muted/20 flex items-center justify-between">
                  <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                    Contacts{partner.children.length > 0 ? ` (${partner.children.length})` : ""}
                  </h2>
                  <PermissionGate appId="partners" action="create">
                    <button
                      onClick={() => router.push(`/partners/new?parent_id=${partner.id}&type=individual`)}
                      className="flex items-center gap-1 text-xs text-primary hover:underline"
                    >
                      <Plus className="size-3.5" />
                      Add contact
                    </button>
                  </PermissionGate>
                </div>
                {partner.children.length === 0 ? (
                  <p className="px-4 py-4 text-sm text-muted-foreground">No contacts yet.</p>
                ) : (
                  <div className="divide-y divide-border">
                    {partner.children.map((child) => (
                      <button
                        key={child.id}
                        onClick={() => router.push(`/partners/${child.id}`)}
                        className="w-full flex items-center gap-3 px-4 py-3 hover:bg-muted/20 transition-colors text-left"
                      >
                        <PartnerAvatar name={child.name} partnerType={child.partner_type} size="sm" />
                        <div className="flex items-center gap-1.5">
                          {child.partner_type === "company"
                            ? <Building2 className="size-3 text-muted-foreground" />
                            : <User className="size-3 text-muted-foreground" />}
                          <span className="text-sm text-foreground">{child.name}</span>
                        </div>
                        <ChevronLeft className="size-3.5 text-muted-foreground rotate-180 ml-auto" />
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* The contact's history and scheduled activities: Chatter, opted in for
            contacts (CRM rebuild, decision N6). */}
        <div className="mt-6 max-w-6xl rounded-xl border border-border bg-card p-5">
          <Chatter resModel="partners" resId={partner.id} activities startFolded />
        </div>

        {/* Stat buttons */}
        {(partner.is_customer || partner.is_vendor) && (
          <div className="mt-6 max-w-6xl">
            <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-3">
              Related Records
            </p>
            <PartnerStatButtons
              partnerId={partner.id}
              isCustomer={partner.is_customer}
              isVendor={partner.is_vendor}
            />
          </div>
        )}
      </div>

      {/* Activate Confirmation Modal */}
      <Modal
        open={showActivateModal}
        onClose={() => setShowActivateModal(false)}
        title="Activate Partner"
      >
        <p className="text-sm text-muted-foreground">
          Restore <strong>{partner.name}</strong>? They will appear in lists and
          be selectable again.
        </p>
        {activateError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {activateError.message}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setShowActivateModal(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleActivateConfirm}
            disabled={activating}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {activating && <Loader2 className="size-3.5 animate-spin" />}
            Activate
          </button>
        </div>
      </Modal>

      {/* Deactivate Confirmation Modal */}
      <Modal
        open={showDeactivateModal}
        onClose={() => setShowDeactivateModal(false)}
        title="Deactivate Partner"
      >
        <p className="text-sm text-muted-foreground">
          Are you sure you want to deactivate <strong>{partner.name}</strong>?
          They will no longer appear in lists.
        </p>
        {deactivateError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {deactivateError.message}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setShowDeactivateModal(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleDeactivateConfirm}
            disabled={deactivating}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deactivating && <Loader2 className="size-3.5 animate-spin" />}
            Deactivate
          </button>
        </div>
      </Modal>
    </div>
  );
}
