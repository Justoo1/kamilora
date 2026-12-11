"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ChevronLeft,
  Mail,
  Phone,
  Briefcase,
  DollarSign,
  CalendarDays,
  AlertCircle,
  Loader2,
  Building2,
  Link2,
  Unlink,
  User,
  IdCard,
} from "lucide-react";

import {
  CONSULTANT_LIMITS,
  CONSULTANT_PAGER_SCOPE,
  fetchConsultantPagerPage,
  getConsultant,
  deleteConsultant,
  linkConsultantPartner,
  unlinkConsultantPartner,
  addExperience,
  updateExperience,
  deleteExperience,
  addEducation,
  updateEducation,
  deleteEducation,
  addSimpleCvItem,
  updateSimpleCvItem,
  deleteSimpleCvItem,
} from "@/lib/consultant-management";
import { getPartners } from "@/lib/partners";
import { fetchAllPages } from "@/lib/hr";
import { isNotFound, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useSettings } from "@/context/settings-context";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { formatCurrency } from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Modal } from "@/components/shared/Modal";
import { ConsultantAvatar } from "./ConsultantAvatar";
import { ConsultantPhotoControls } from "./ConsultantPhotoControls";
import { ConsultantStatusBadge } from "./ConsultantStatusBadge";
import { ConsultantFormContent } from "./ConsultantFormContent";
import { CvSectionEditor } from "./CvSectionEditor";

function InfoRow({
  icon: Icon,
  label,
  value,
}: {
  icon: React.ElementType;
  label: string;
  value: string | null | undefined;
}) {
  if (!value) return null;
  return (
    <div className="flex items-start gap-3 py-2.5 border-b border-border/60 last:border-0">
      <div className="flex items-center justify-center size-7 rounded-md bg-muted/50 shrink-0 mt-0.5">
        <Icon className="size-3.5 text-muted-foreground" />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-[10px] text-muted-foreground uppercase tracking-wide">{label}</p>
        <p className="text-sm text-foreground break-all">{value}</p>
      </div>
    </div>
  );
}

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

export function ConsultantDetailContent({ consultantId }: { consultantId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { canUpdate } = useAppPermissions("consultant_management");

  const [editMode, setEditMode] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [showPartnerPicker, setShowPartnerPicker] = useState(false);
  const [partnerPick, setPartnerPick] = useState("");
  // Bumped after every change so the audit trail remounts and shows the new
  // entry without a reload (CB-25).
  const [auditVersion, setAuditVersion] = useState(0);
  const { formatDate } = useSettings();

  const detailKey = queryKeys.consultantManagement.consultants.detail(consultantId);

  const { data: consultant, isLoading: loading, error } = useQuery({
    queryKey: detailKey,
    queryFn: () => getConsultant(consultantId),
    staleTime: 0,
    // A deleted/unknown consultant shows the not-found state at once (CB-23).
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { data: partners = [] } = useQuery({
    queryKey: ["consultant-management", "partner-picker"],
    queryFn: () => fetchAllPages((p) => getPartners({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
    enabled: showPartnerPicker,
  });

  const {
    mutate: remove,
    isPending: deleting,
    error: deleteError,
  } = useMutation({
    mutationFn: () => deleteConsultant(consultantId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.consultants.all() });
      router.push("/consultant-management");
    },
  });

  const { mutate: linkPartner, isPending: linking } = useMutation({
    mutationFn: (partnerId: string) => linkConsultantPartner(consultantId, partnerId),
    onSuccess: (updated) => {
      qc.setQueryData(detailKey, updated);
      setShowPartnerPicker(false);
      setPartnerPick("");
      setAuditVersion((v) => v + 1);
      toast("Saved");
    },
  });

  const { mutate: unlinkPartner, isPending: unlinking } = useMutation({
    mutationFn: () => unlinkConsultantPartner(consultantId),
    onSuccess: (updated) => {
      qc.setQueryData(detailKey, updated);
      setAuditVersion((v) => v + 1);
      toast("Saved");
    },
  });

  /** CV dates are free text; ISO ones render in the company date format. */
  function cvDate(value: string | null): string | null {
    return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? formatDate(value) : value;
  }

  function refetchDetail() {
    qc.invalidateQueries({ queryKey: detailKey });
    setAuditVersion((v) => v + 1);
  }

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
      </div>
    );
  }

  if (isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/consultant-management"
        listLabel="Consultants"
        what="consultant"
      />
    );
  }

  if (error || !consultant) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-10 text-destructive/50" />
        <p className="text-sm text-muted-foreground">{error?.message ?? "Consultant not found"}</p>
        <button
          onClick={() => router.push("/consultant-management")}
          className="text-xs text-primary hover:underline"
        >
          Back to Consultants
        </button>
      </div>
    );
  }

  if (editMode) {
    return (
      <ConsultantFormContent
        mode="edit"
        initial={consultant}
        onSaved={(updated) => {
          qc.setQueryData(detailKey, updated);
          setAuditVersion((v) => v + 1);
          setEditMode(false);
        }}
        onCancel={() => setEditMode(false)}
      />
    );
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => router.push("/consultant-management")}
            aria-label="Back to consultants"
            title="Back to consultants"
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 transition-colors shrink-0"
          >
            <ChevronLeft className="size-4" />
          </button>
          <ConsultantAvatar name={consultant.name} photo={consultant.photo} size="sm" />
          <div className="min-w-0">
            <h1
              className="text-base font-semibold text-foreground leading-tight truncate"
              title={consultant.name}
            >
              {consultant.name}
            </h1>
            <div className="flex items-center gap-2 mt-0.5">
              <ConsultantStatusBadge status={consultant.status} />
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <PermissionGate appId="consultant_management" action="update">
            <button
              onClick={() => setEditMode(true)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Edit
            </button>
          </PermissionGate>
          <PermissionGate appId="consultant_management" action="delete">
            <button
              onClick={() => setShowDeleteModal(true)}
              className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
            >
              Delete
            </button>
          </PermissionGate>
          <RecordPager
            scope={CONSULTANT_PAGER_SCOPE}
            id={consultantId}
            fetchPage={fetchConsultantPagerPage}
            hrefFor={(rid) => `/consultant-management/${rid}`}
          />
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5">
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-start max-w-6xl">
          {/* Left column */}
          <div className="lg:col-span-1 flex flex-col gap-4">
            <div className="rounded-xl border border-border bg-card p-5 flex flex-col items-center text-center gap-3">
              <ConsultantAvatar name={consultant.name} photo={consultant.photo} size="xl" />
              <ConsultantPhotoControls
                consultant={consultant}
                canUpdate={canUpdate}
                onUpdated={(updated) => {
                  qc.setQueryData(detailKey, updated);
                  qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.consultants.all() });
                  setAuditVersion((v) => v + 1);
                }}
              />
              <div>
                <h2 className="font-bold text-lg text-foreground">{consultant.name}</h2>
                {consultant.job_title && (
                  <p className="text-sm text-muted-foreground mt-0.5">{consultant.job_title}</p>
                )}
                {(consultant.manager || consultant.consultant_manager) && (
                  <p className="text-sm text-muted-foreground mt-0.5">
                    Reports to{" "}
                    <span className="text-foreground">
                      {(consultant.manager ?? consultant.consultant_manager)!.name}
                    </span>
                    {consultant.consultant_manager && (
                      <span className="text-xs text-muted-foreground"> (Consultant)</span>
                    )}
                  </p>
                )}
              </div>
              <ConsultantStatusBadge status={consultant.status} />
            </div>

            {consultant.tags.length > 0 && (
              <SectionCard title="Tags">
                <div className="py-3 flex flex-wrap gap-1.5">
                  {consultant.tags.map((tag) => (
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

            <SectionCard title="Linked Person">
              <div className="py-1">
                <InfoRow icon={User} label="Linked User" value={consultant.linked_user ? `${consultant.linked_user.name} (${consultant.linked_user.email})` : null} />
                <InfoRow icon={IdCard} label="Linked Employee" value={consultant.linked_employee?.name ?? null} />
                {!consultant.linked_user && !consultant.linked_employee && (
                  <p className="py-2 text-sm text-muted-foreground">
                    Not linked to a user or employee.{canUpdate && " Use Edit to link one."}
                  </p>
                )}
              </div>
            </SectionCard>

            <SectionCard title="Vendor / Partner">
              <div className="py-3">
                {consultant.partner ? (
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <Building2 className="size-3.5 text-muted-foreground shrink-0" />
                      <span className="text-sm text-foreground truncate">{consultant.partner.name}</span>
                    </div>
                    {canUpdate && (
                      <button
                        onClick={() => unlinkPartner()}
                        disabled={unlinking}
                        className="flex items-center gap-1 text-xs text-destructive hover:underline shrink-0"
                      >
                        {unlinking ? <Loader2 className="size-3 animate-spin" /> : <Unlink className="size-3" />}
                        Unlink
                      </button>
                    )}
                  </div>
                ) : canUpdate ? (
                  showPartnerPicker ? (
                    <div className="flex items-center gap-2">
                      <SearchableSelect
                        value={partnerPick}
                        onChange={setPartnerPick}
                        placeholder="Select a partner…"
                        options={partners.map((p) => ({ value: p.id, label: p.name }))}
                        className="flex-1 min-w-0"
                      />
                      <button
                        onClick={() => partnerPick && linkPartner(partnerPick)}
                        disabled={!partnerPick || linking}
                        aria-label="Link selected partner"
                        title={partnerPick ? "Link selected partner" : "Select a partner first"}
                        className="flex items-center gap-1 rounded-lg bg-primary px-2.5 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
                      >
                        {linking ? <Loader2 className="size-3 animate-spin" /> : <Link2 className="size-3" />}
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setShowPartnerPicker(true)}
                      className="flex items-center gap-1.5 text-xs text-primary hover:underline"
                    >
                      <Link2 className="size-3.5" />
                      Link a vendor/partner
                    </button>
                  )
                ) : (
                  <p className="text-sm text-muted-foreground">Not linked.</p>
                )}
              </div>
            </SectionCard>

            <SectionCard title="Billing">
              <InfoRow icon={DollarSign} label="Hourly Rate" value={consultant.hourly_rate != null ? `${formatCurrency(consultant.hourly_rate, consultant.currency)}/hr` : null} />
              <InfoRow icon={DollarSign} label="Daily Rate" value={consultant.daily_rate != null ? `${formatCurrency(consultant.daily_rate, consultant.currency)}/day` : null} />
              <InfoRow
                icon={CalendarDays}
                label="Contract Start Date"
                value={consultant.start_date ? formatDate(consultant.start_date) : null}
              />
              <InfoRow
                icon={CalendarDays}
                label="Contract End Date"
                value={consultant.end_date ? formatDate(consultant.end_date) : null}
              />
            </SectionCard>
          </div>

          {/* Right column */}
          <div className="lg:col-span-2 flex flex-col gap-4">
            <SectionCard title="Contact Details">
              <InfoRow icon={Mail} label="Work Email" value={consultant.work_email} />
              <InfoRow icon={Phone} label="Work Phone" value={consultant.work_phone} />
              <InfoRow icon={Briefcase} label="Job Title" value={consultant.job_title} />
            </SectionCard>

            {consultant.notes && (
              <SectionCard title="Notes">
                <p className="py-3 text-sm text-foreground whitespace-pre-wrap">{consultant.notes}</p>
              </SectionCard>
            )}

            <CvSectionEditor
              title="Experience"
              items={consultant.experience}
              canEdit={canUpdate}
              fields={[
                { key: "company_name", label: "Company", maxLength: CONSULTANT_LIMITS.cvText },
                { key: "job_position", label: "Role", maxLength: CONSULTANT_LIMITS.cvText },
                { key: "location", label: "Location", maxLength: CONSULTANT_LIMITS.cvText },
                { key: "date_from", label: "From", type: "date" },
                { key: "date_to", label: "To", type: "date" },
                { key: "description", label: "Description", type: "textarea" },
              ]}
              validate={(v): FieldErrors =>
                v.date_from && v.date_to && v.date_to < v.date_from
                  ? { date_to: "To date must be on or after From date." }
                  : {}
              }
              summary={(item) => ({
                primary: `${item.job_position ?? ""}${item.company_name ? ` @ ${item.company_name}` : ""}`,
                secondary: [
                  item.location,
                  [cvDate(item.date_from), cvDate(item.date_to)].filter(Boolean).join(" – "),
                  item.description,
                ]
                  .filter(Boolean)
                  .join("\n"),
              })}
              onAdd={(data) => addExperience(consultantId, data)}
              onUpdate={(id, data) => updateExperience(consultantId, id, data)}
              onDelete={(id) => deleteExperience(consultantId, id)}
              onChanged={refetchDetail}
            />

            <CvSectionEditor
              title="Education"
              items={consultant.education}
              canEdit={canUpdate}
              fields={[
                { key: "certificate", label: "Degree / Certificate", maxLength: CONSULTANT_LIMITS.cvText },
                { key: "institution", label: "Institution", maxLength: CONSULTANT_LIMITS.cvText },
                {
                  key: "year",
                  label: "Year",
                  type: "number",
                  min: 1950,
                  max: new Date().getFullYear() + 1,
                },
              ]}
              validate={(v): FieldErrors => {
                const year = v.year?.trim();
                const max = new Date().getFullYear() + 1;
                if (!year) return {};
                return /^\d{4}$/.test(year) && Number(year) >= 1950 && Number(year) <= max
                  ? {}
                  : { year: `Year must be a 4-digit year between 1950 and ${max}.` };
              }}
              summary={(item) => ({
                primary: item.certificate ?? "",
                secondary: [item.institution, item.year].filter(Boolean).join(" · "),
              })}
              onAdd={(data) => addEducation(consultantId, data)}
              onUpdate={(id, data) => updateEducation(consultantId, id, data)}
              onDelete={(id) => deleteEducation(consultantId, id)}
              onChanged={refetchDetail}
            />

            <CvSectionEditor
              title="Professional Organisations"
              items={consultant.professional_orgs}
              canEdit={canUpdate}
              fields={[
                { key: "name", label: "Name", required: true, maxLength: CONSULTANT_LIMITS.cvText },
              ]}
              summary={(item) => ({ primary: item.name ?? "" })}
              onAdd={(data) => addSimpleCvItem(consultantId, "professional-orgs", data)}
              onUpdate={(id, data) => updateSimpleCvItem(consultantId, "professional-orgs", id, data)}
              onDelete={(id) => deleteSimpleCvItem(consultantId, "professional-orgs", id)}
              onChanged={refetchDetail}
            />

            <CvSectionEditor
              title="Publications / Presentations"
              items={consultant.publications}
              canEdit={canUpdate}
              fields={[
                { key: "name", label: "Publication / Presentation", type: "textarea", required: true },
              ]}
              summary={(item) => ({ primary: item.name ?? "" })}
              onAdd={(data) => addSimpleCvItem(consultantId, "publications", data)}
              onUpdate={(id, data) => updateSimpleCvItem(consultantId, "publications", id, data)}
              onDelete={(id) => deleteSimpleCvItem(consultantId, "publications", id)}
              onChanged={refetchDetail}
            />

            <CvSectionEditor
              title="External Courses / Meetings"
              items={consultant.courses}
              canEdit={canUpdate}
              fields={[{ key: "name", label: "Course / Meeting", type: "textarea", required: true }]}
              summary={(item) => ({ primary: item.name ?? "" })}
              onAdd={(data) => addSimpleCvItem(consultantId, "courses", data)}
              onUpdate={(id, data) => updateSimpleCvItem(consultantId, "courses", id, data)}
              onDelete={(id) => deleteSimpleCvItem(consultantId, "courses", id)}
              onChanged={refetchDetail}
            />

            <Chatter
              key={`${consultant.updated_at}-${auditVersion}`}
              resModel="consultants"
              resId={consultant.id}
            />
          </div>
        </div>
      </div>

      <Modal open={showDeleteModal} onClose={() => setShowDeleteModal(false)} title="Delete Consultant">
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete <strong>{consultant.name}</strong>? This action cannot be undone.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {deleteError.message}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setShowDeleteModal(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => remove()}
            disabled={deleting}
            className={cn(
              "flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors",
            )}
          >
            {deleting && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}
