"use client";

/**
 * One application: /admissions/applications/[id].
 *
 * Warnings first (documents still needed, a possible duplicate, "this became
 * a student"), then the steps the person may take, the details (read-only
 * until Edit), the documents and the history. Which steps exist comes from the
 * server (`next_steps`, `can_enrol`, `editable`); this page only leaves out
 * the ones the person has no right to.
 */

import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  APPLICATION_RES_MODEL,
  GENDER_LABELS,
  RELATIONSHIP_LABELS,
  SOURCE_LABELS,
  STATUS_LABELS,
  STATUS_TONES,
  deleteApplication,
  fetchApplication,
  stepsFor,
  type Application,
  type ApplicationStatus,
  type EnrolResult,
  type Guardian,
  type NextStep,
} from "@/lib/admissions";

import { ApplicationFee } from "./ApplicationFee";
import { ApplicationForm } from "./ApplicationForm";
import { DocumentsPanel } from "./DocumentsPanel";
import { EnrolDialog, EnrolResultDialog } from "./EnrolDialog";
import { StatusDialog } from "./StatusDialog";

const LIST_HREF = "/admissions/applications";

function StatusBadge({ status }: { status: ApplicationStatus }) {
  return (
    <span
      className={`shrink-0 rounded-md border px-1.5 py-0.5 text-xs font-medium ${STATUS_TONES[status] ?? "border-border bg-muted text-muted-foreground"}`}
    >
      {STATUS_LABELS[status] ?? "Unknown status"}
    </span>
  );
}

// ── Loader ────────────────────────────────────────────────────────────────────

function ApplicationLoader() {
  const { id } = useParams<{ id: string }>();
  const [deleted, setDeleted] = useState(false);

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.admissions.applications.detail(id),
    queryFn: () => fetchApplication(id),
    enabled: Boolean(id) && !deleted,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Applications" what="application" />;
  }
  if (error && !data) {
    return (
      <div role="alert" className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this application.")}
      </div>
    );
  }
  if (isLoading || !data) {
    return (
      <div className="p-6" aria-busy="true">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <ApplicationView key={data.id} application={data} onDeleted={() => setDeleted(true)} />;
}

// ── The page ──────────────────────────────────────────────────────────────────

function ApplicationView({ application, onDeleted }: { application: Application; onDeleted: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const perms = useAppPermissions("admissions");

  const [editing, setEditing] = useState(false);
  const [step, setStep] = useState<NextStep | null>(null);
  const [enrolling, setEnrolling] = useState(false);
  const [enrolResult, setEnrolResult] = useState<EnrolResult | null>(null);
  const [deleting, setDeleting] = useState(false);

  const id = application.id;
  const enrolled = application.status === "enrolled";
  const steps = stepsFor(application, (verb) => perms.has(verb));
  const canEnrol = perms.has("enrol");
  const canChangeDocuments = perms.canUpdate && application.editable;

  /** The server's answer goes in the cache; lists and the history reload. */
  const applied = (next: Application) => {
    queryClient.setQueryData(queryKeys.admissions.applications.detail(id), next);
    queryClient.invalidateQueries({ queryKey: queryKeys.admissions.applications.all() });
    refreshChatter(APPLICATION_RES_MODEL, id);
  };

  const remove = useMutation({
    mutationFn: () => deleteApplication(id),
    onSuccess: () => {
      // Stop reading a record that is gone before the lists reload.
      onDeleted();
      const detailKey = queryKeys.admissions.applications.detail(id);
      queryClient.invalidateQueries({
        queryKey: queryKeys.admissions.applications.all(),
        predicate: (query) => JSON.stringify(query.queryKey) !== JSON.stringify(detailKey),
      });
      toast("Application deleted");
      router.push(LIST_HREF);
    },
  });

  const headerActions = editing ? undefined : (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {application.can_enrol && (
        <PrimaryButton
          onClick={() => setEnrolling(true)}
          disabled={!canEnrol}
          title={canEnrol ? undefined : "Only an admissions manager can enrol."}
        >
          Enrol
        </PrimaryButton>
      )}
      {perms.canUpdate && (
        <GhostButton
          onClick={() => setEditing(true)}
          disabled={!application.editable}
          title={
            application.editable
              ? undefined
              : "This application has become a student, so it can no longer be changed here."
          }
        >
          Edit
        </GhostButton>
      )}
      {perms.canDelete && !enrolled && (
        <GhostButton
          onClick={() => {
            remove.reset();
            setDeleting(true);
          }}
        >
          Delete
        </GhostButton>
      )}
    </div>
  );

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={[{ label: "Applications", href: LIST_HREF }]}
        title={`${application.child_name} · ${application.reference}`}
        status={<StatusBadge status={application.status} />}
        actions={headerActions}
      />

      <div className="flex-1 overflow-y-auto">
        <p className="border-b border-border px-6 py-2 text-[13px] text-muted-foreground">
          {SOURCE_LABELS[application.source] ?? "Application"} · Received {formatDate(application.created_at)}
          {application.intake_label ? ` · ${application.intake_label}` : ""}
        </p>

        <Warnings application={application} />
        <ApplicationFee application={application} onChanged={applied} />

        {!editing && steps.length > 0 && (
          <div
            role="group"
            aria-label="Next step"
            className="flex flex-wrap items-center gap-2 border-b border-border px-6 py-3"
          >
            <span className="mr-1 text-[13px] text-muted-foreground">Next step</span>
            {steps.map((s) => (
              <GhostButton
                key={s.status}
                onClick={() => setStep(s)}
                disabled={Boolean(s.blocked)}
                title={s.blocked ?? undefined}
              >
                {s.label}
              </GhostButton>
            ))}
            {steps.some((s) => s.blocked) && (
              <span className="text-[13px] text-amber-700 dark:text-amber-400">
                {steps.find((s) => s.blocked)?.blocked}
              </span>
            )}
          </div>
        )}

        {editing ? (
          <ApplicationForm
            application={application}
            onClose={() => setEditing(false)}
            onSaved={() => setEditing(false)}
          />
        ) : (
          <Details application={application} />
        )}

        <div className="border-t border-border px-6 py-5">
          <DocumentsPanel application={application} canChange={canChangeDocuments} onChanged={applied} />
        </div>

        <div className="border-t border-border px-6 py-5">
          <Chatter resModel={APPLICATION_RES_MODEL} resId={id} title="History" />
        </div>
      </div>

      {step && (
        <StatusDialog
          application={application}
          step={step}
          onClose={() => setStep(null)}
          onDone={(next) => {
            setStep(null);
            toast("Status changed");
            applied(next);
          }}
        />
      )}

      {enrolling && (
        <EnrolDialog
          application={application}
          onClose={() => setEnrolling(false)}
          onDone={(result) => {
            setEnrolling(false);
            setEnrolResult(result);
            applied(result.application);
            queryClient.invalidateQueries({ queryKey: [...queryKeys.admissions.all(), "classes"] });
            queryClient.invalidateQueries({ queryKey: queryKeys.school.students.all() });
          }}
        />
      )}

      {enrolResult && <EnrolResultDialog result={enrolResult} onClose={() => setEnrolResult(null)} />}

      <ConfirmDialog
        open={deleting}
        title="Delete application"
        message={
          <>
            Delete the application for <strong>{application.child_name}</strong> ({application.reference})? The
            application and its documents are removed for good.
          </>
        }
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => remove.mutate()}
        onCancel={() => setDeleting(false)}
      />
    </div>
  );
}

// ── Warnings ──────────────────────────────────────────────────────────────────

function Warnings({ application }: { application: Application }) {
  const { missing_documents: missing, possible_duplicates: duplicates, student } = application;
  if (missing.length === 0 && duplicates.length === 0 && !student) return null;
  return (
    <div className="space-y-3 px-6 pt-4">
      {student && (
        <div className="rounded-lg border border-teal-200 bg-teal-50 px-4 py-3 text-sm text-teal-900">
          This application became student{" "}
          <Link href={`/school/students/${student.id}`} className="font-medium underline underline-offset-2">
            {student.name}
          </Link>
          . The record is now read-only here.
        </div>
      )}
      {missing.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          Still needed: {missing.join(", ")}
        </div>
      )}
      {duplicates.length > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p className="font-medium">
            {duplicates.length === 1
              ? "Someone with the same name and date of birth is already on record."
              : "Others with the same name and date of birth are already on record."}
          </p>
          <ul className="mt-1 space-y-1">
            {duplicates.map((d) => (
              <li key={`${d.kind}-${d.id}`} className="break-words">
                <Link
                  href={d.kind === "student" ? `/school/students/${d.id}` : `${LIST_HREF}/${d.id}`}
                  className="font-medium underline underline-offset-2"
                >
                  {d.label}
                </Link>
                {d.detail ? `, ${d.detail}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

// ── Details (read-only) ───────────────────────────────────────────────────────

function Section({ heading, children }: { heading: string; children: React.ReactNode }) {
  return (
    <section className="border-b border-border px-6 py-5 last:border-0">
      <h2 className="mb-3 text-sm font-semibold text-foreground">{heading}</h2>
      {children}
    </section>
  );
}

function Item({ label, value, wide }: { label: string; value: string | null | undefined; wide?: boolean }) {
  return (
    <div className={wide ? "min-w-0 md:col-span-2" : "min-w-0"}>
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="whitespace-pre-wrap break-words text-sm text-foreground">
        {value || <span className="text-muted-foreground">Not given</span>}
      </dd>
    </div>
  );
}

const GRID = "grid gap-x-10 gap-y-3 md:grid-cols-2";

function GuardianDetails({ guardian, heading }: { guardian: Guardian; heading: string }) {
  return (
    <div className="rounded-lg border border-border p-4">
      <h3 className="mb-3 text-sm font-medium text-foreground">{heading}</h3>
      <dl className={GRID}>
        <Item label="Name" value={guardian.name} />
        <Item label="Relationship" value={RELATIONSHIP_LABELS[guardian.relationship] ?? "Other"} />
        <Item label="Phone" value={guardian.phone} />
        <Item label="Email" value={guardian.email} />
        <Item label="Address" value={guardian.address} />
        <Item label="Occupation" value={guardian.occupation} />
      </dl>
    </div>
  );
}

function Details({ application: a }: { application: Application }) {
  const { formatDate, formatDateTime } = useSettings();
  const decided = Boolean(a.decided_by || a.decided_at || a.decision_note);
  return (
    <div>
      <Section heading="Child">
        <dl className={GRID}>
          <Item label="First name" value={a.first_name} />
          <Item label="Middle name" value={a.middle_name} />
          <Item label="Last name" value={a.last_name} />
          <Item label="Gender" value={a.gender ? (GENDER_LABELS[a.gender] ?? null) : null} />
          <Item label="Date of birth" value={formatDate(a.date_of_birth)} />
          <Item
            label="Applying for"
            value={a.academic_year ? `${a.grade_level.name} (${a.academic_year.name})` : a.grade_level.name}
          />
          <Item label="Previous school" value={a.previous_school} />
          <Item label="Address" value={a.address} />
          <Item label="Town or city" value={a.city} />
          <Item label="Medical notes" value={a.medical_notes} wide />
        </dl>
      </Section>

      <Section heading="Guardians">
        {a.guardians.length === 0 ? (
          <p className="text-sm text-muted-foreground">No guardian is recorded.</p>
        ) : (
          <div className="space-y-3">
            {a.guardians.map((g, i) => (
              <GuardianDetails key={i} guardian={g} heading={i === 0 ? "First guardian" : "Second guardian"} />
            ))}
          </div>
        )}
      </Section>

      {a.declared_by && (
        <Section heading="Declaration">
          <p className="break-words text-sm text-foreground">
            Declared by {a.declared_by}
            {a.declared_at ? ` on ${formatDateTime(a.declared_at)}` : ""}.
          </p>
        </Section>
      )}

      {decided && (
        <Section heading="Decision">
          <dl className={GRID}>
            <Item label="Decided by" value={a.decided_by?.name} />
            <Item label="Decided on" value={a.decided_at ? formatDateTime(a.decided_at) : null} />
            <Item label="Told to the family" value={a.decision_note} wide />
          </dl>
        </Section>
      )}

      <Section heading="Office notes">
        <p className="whitespace-pre-wrap break-words text-sm text-foreground">
          {a.notes || <span className="text-muted-foreground">No notes. Only staff see these.</span>}
        </p>
      </Section>
    </div>
  );
}

/** /admissions/applications/[id] */
export function ApplicationPage() {
  return (
    <PermissionGate appId="admissions" action="read" fallback={<AccessDenied />}>
      <ApplicationLoader />
    </PermissionGate>
  );
}
