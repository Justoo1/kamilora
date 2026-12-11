"use client";

/**
 * The study detail tabs.
 *
 * Tab state is local, not routed — the pattern the rest of this repo uses
 * (`sop-tracker/documents/[id]`). Names and order follow the legacy Odoo
 * screen this page was redrawn to match; tabs whose backing phase has not
 * shipped say so plainly rather than rendering an empty shell, so a reader can
 * tell "not built yet" from "nothing to show". Two tabs — PPS and Activity &
 * Audit — have no counterpart on the legacy screen and are appended after the
 * matched set rather than dropped, since both are real, already-shipped
 * capabilities (dosing-group scheduling, and the GLP audit trail).
 */

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Clock, PenLine, Plus, Search, ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { AccountingPanel } from "@/components/study-radar/AccountingPanel";
import { AdminPanel } from "@/components/study-radar/AdminPanel";
import { ChangeOrdersPanel } from "@/components/study-radar/ChangeOrdersPanel";
import { AnimalOrderPanel } from "@/components/study-radar/AnimalOrderPanel";
import { AttachmentsPanel } from "@/components/study-radar/AttachmentsPanel";
import { FacilityReservationsPanel } from "@/components/study-radar/FacilityReservationsPanel";
import { MilestonesPanel } from "@/components/study-radar/MilestonesPanel";
import {
  FieldRow,
  NumberField,
  SelectField,
  TextField,
} from "@/components/study-radar/OdooFormFields";
import { PpsPanel } from "@/components/study-radar/PpsPanel";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { fetchUoMs } from "@/lib/products";
import { queryKeys } from "@/lib/query-keys";
import { getSaleOrder } from "@/lib/sales";
import { SUBSTANCE_KIND_LABELS, type SubstanceListItem } from "@/lib/substance-tracker";
import {
  addStudyContributor,
  fetchReferenceValues,
  fetchSpeciesStrains,
  fetchStudySignatures,
  fetchStudySubstances,
  formatMoney,
  linkStudySubstance,
  removeStudyContributor,
  searchLinkableSubstances,
  unlinkStudySubstance,
  type Study,
  type StudyContributor,
  type StudyEditDraft as Draft,
  type StudySubstanceItem,
} from "@/lib/study-radar";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

const TABS = [
  "Study Details",
  "Test Substances",
  "Documents",
  "Sales Info",
  "Milestones",
  "Change Orders",
  "Dates",
  "Animal Order",
  "Rooms",
  "Accounting",
  "On-Time Reporting",
  "Admin",
  "Test Systems",
  "PPS",
  "Activity & Audit",
] as const;

type Tab = (typeof TABS)[number];

//: Held back for a future version at the user's request (2026-11-01) — not
//: removed, so bringing one back is deleting its name from this set rather
//: than rebuilding the tab. Their content components and the `Tab` union
//: are untouched.
const HIDDEN_TABS = new Set<Tab>(["Dates", "On-Time Reporting", "PPS"]);

type Option = { id: string; label: string };

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="text-sm text-foreground">
        {value === null || value === undefined || value === "" ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          value
        )}
      </span>
    </div>
  );
}

function Section({
  heading,
  children,
}: {
  heading: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <h3 className="text-sm font-semibold text-foreground mb-1">{heading}</h3>
      <div className="border-b border-border mb-4" />
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-x-8 gap-y-4">
        {children}
      </div>
    </div>
  );
}

/** "Not built yet" said out loud, rather than an empty panel. */
function ComingInPhase({ name, phase }: { name: string; phase: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-center gap-1">
      <p className="text-sm text-foreground">{name}</p>
      <p className="text-xs text-muted-foreground">Arrives in {phase}.</p>
    </div>
  );
}

function ContributorForm({
  peopleOptions,
  contributorTypeOptions,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  peopleOptions: Option[];
  contributorTypeOptions: Option[];
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    user_id: string;
    contribution: string | null;
    contributor_type_id: string | null;
    show_on_mss: boolean;
  }) => void;
}) {
  const [userId, setUserId] = useState("");
  const [contribution, setContribution] = useState("");
  const [typeId, setTypeId] = useState("");
  const [showOnMss, setShowOnMss] = useState(false);

  return (
    <Modal open onClose={onCancel} title="Add a contributor" maxWidth="max-w-md">
      <form
        className="space-y-1"
        onSubmit={(e) => {
          e.preventDefault();
          if (!userId || pending) return;
          onSubmit({
            user_id: userId,
            contribution: contribution.trim() || null,
            contributor_type_id: typeId || null,
            show_on_mss: showOnMss,
          });
        }}
      >
        <FieldRow label="Person" htmlFor="sr-contrib-user">
          <SelectField
            id="sr-contrib-user"
            value={userId}
            options={peopleOptions}
            onChange={setUserId}
          />
        </FieldRow>
        <FieldRow label="Contribution" htmlFor="sr-contrib-text">
          <TextField
            id="sr-contrib-text"
            value={contribution}
            onChange={setContribution}
            placeholder="e.g. In-life observations"
          />
        </FieldRow>
        <FieldRow label="Type" htmlFor="sr-contrib-type">
          <SelectField
            id="sr-contrib-type"
            value={typeId}
            options={contributorTypeOptions}
            onChange={setTypeId}
          />
        </FieldRow>
        <FieldRow label="Show on MSS">
          <label className="flex items-center gap-2 py-1.5 text-sm text-foreground">
            <input
              type="checkbox"
              checked={showOnMss}
              onChange={(e) => setShowOnMss(e.target.checked)}
            />
            Print on the Master Study Schedule
          </label>
        </FieldRow>

        {error != null && (
          <p className="pt-2 text-xs text-destructive">{messageFor(error)}</p>
        )}

        <div className="flex justify-end gap-2 pt-3">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!userId || pending}>
            {pending ? "Adding…" : "Add"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** Technicians, formulators, anyone beyond the four named roles above (Sponsor,
 *  Study Director, Study Coordinator, Lead Technician) — the people the Master
 *  Study Schedule needs to print. Its own `useMutation`/`useQueryClient`
 *  rather than the page's draft/Save flow: a contributor is a related row,
 *  not a column on the study, so add/remove happen immediately, the same way
 *  `AttachmentsPanel`/`AdvancesSection` post their own changes right away. */
function StudyContributorsSection({
  study,
  peopleOptions,
  contributorTypeOptions,
}: {
  study: Study;
  peopleOptions: Option[];
  contributorTypeOptions: Option[];
}) {
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<StudyContributor | null>(null);

  function invalidate() {
    queryClient.invalidateQueries({
      queryKey: queryKeys.studyRadar.studies.detail(study.id),
    });
  }

  const add = useMutation({
    mutationFn: (data: Parameters<typeof addStudyContributor>[1]) =>
      addStudyContributor(study.id, data),
    onSuccess: () => {
      setAdding(false);
      invalidate();
    },
  });

  const remove = useMutation({
    mutationFn: (contributorId: string) =>
      removeStudyContributor(study.id, contributorId),
    onSuccess: () => {
      setRemoveTarget(null);
      invalidate();
    },
  });

  return (
    <div>
      <h4 className="text-xs font-semibold text-muted-foreground mt-6 mb-2">
        Study Contributors
      </h4>
      {study.contributors.length === 0 ? (
        <p className="text-sm text-foreground">No contributors yet.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="py-1 font-medium">User</th>
              <th className="py-1 font-medium">Contribution</th>
              <th className="py-1 font-medium">Type</th>
              <th className="py-1 font-medium">MSS?</th>
              <th className="py-1" />
            </tr>
          </thead>
          <tbody>
            {study.contributors.map((c) => (
              <tr key={c.id} className="border-b border-border/50">
                <td className="py-1">
                  {peopleOptions.find((p) => p.id === c.user_id)?.label ?? "—"}
                </td>
                <td className="py-1">{c.contribution ?? "—"}</td>
                <td className="py-1">
                  {contributorTypeOptions.find((t) => t.id === c.contributor_type_id)
                    ?.label ?? "—"}
                </td>
                <td className="py-1">{c.show_on_mss ? "Yes" : "No"}</td>
                <td className="py-1 text-right">
                  <PermissionGate appId="study_radar" action="update">
                    <button
                      type="button"
                      onClick={() => setRemoveTarget(c)}
                      className="text-xs text-destructive hover:underline"
                    >
                      Remove
                    </button>
                  </PermissionGate>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <PermissionGate appId="study_radar" action="update">
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="mt-2"
          onClick={() => {
            add.reset();
            setAdding(true);
          }}
        >
          <Plus className="mr-1.5 h-3.5 w-3.5" />
          Add a line
        </Button>
      </PermissionGate>

      {adding && (
        <ContributorForm
          peopleOptions={peopleOptions}
          contributorTypeOptions={contributorTypeOptions}
          pending={add.isPending}
          error={add.error}
          onCancel={() => {
            add.reset();
            setAdding(false);
          }}
          onSubmit={(data) => add.mutate(data)}
        />
      )}

      <ConfirmDialog
        open={removeTarget != null}
        title="Remove contributor"
        message={
          <>
            Remove{" "}
            {peopleOptions.find((p) => p.id === removeTarget?.user_id)?.label ??
              "this person"}{" "}
            from the study&apos;s contributors?
          </>
        }
        confirmLabel="Remove"
        pending={remove.isPending}
        error={remove.error}
        onCancel={() => setRemoveTarget(null)}
        onConfirm={() => removeTarget && remove.mutate(removeTarget.id)}
      />
    </div>
  );
}

/**
 * Study Details: the legacy screen's own default tab, and this page's.
 *
 * "Details" mirrors what that screen calls its left column — the same
 * classification fields this page used to split across "Overview" and
 * "Design" — and "Client / Personnel" is the study's own staffing, moved out
 * of the header to match where the legacy screen puts it. The people fields
 * here stay editable: they always have been, and moving where they render is
 * not a reason to stop being able to change them.
 */
function StudyDetailsTab({
  study,
  draft,
  setDraft,
  peopleOptions,
  partnerOptions,
  agencyOptions,
}: {
  study: Study;
  draft: Draft | null;
  setDraft: (update: (current: Draft | null) => Draft | null) => void;
  peopleOptions: Option[];
  partnerOptions: Option[];
  agencyOptions: Option[];
}) {
  const { data: references } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues(),
    queryFn: () => fetchReferenceValues(),
    // Reference data barely changes and every tab reads it.
    staleTime: 5 * 60 * 1000,
  });
  // Scoped to the draft's species, not the saved one: changing Species should
  // refetch strains for the newly-picked species before the user reaches
  // Strain, not the one the study was saved with.
  const draftSpeciesId = draft?.species_id || undefined;
  const { data: strains } = useQuery({
    queryKey: queryKeys.studyRadar.config.speciesStrains({ species_id: draftSpeciesId }),
    queryFn: () => fetchSpeciesStrains({ species_id: draftSpeciesId }),
    enabled: Boolean(draftSpeciesId),
    staleTime: 5 * 60 * 1000,
  });
  const strainOptions: Option[] = (strains ?? []).map((s) => ({ id: s.id, label: s.label }));

  function domainOptions(domain: string): Option[] {
    return (references ?? [])
      .filter((v) => v.domain === domain && v.is_active)
      .map((v) => ({ id: v.id, label: v.label }));
  }

  function setField<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((d) => (d ? { ...d, [key]: value } : d));
  }

  return (
    <div className="p-6 grid grid-cols-1 lg:grid-cols-2 gap-x-12 gap-y-8">
      <div>
        <h3 className="text-sm font-semibold text-foreground mb-1">Details</h3>
        <div className="border-b border-border mb-3" />
        <FieldRow label="Study Number Code" htmlFor="sr-study_code_id">
          <SelectField
            id="sr-study_code_id"
            value={draft?.study_code_id ?? ""}
            options={domainOptions("study_code")}
            onChange={(value) => setField("study_code_id", value)}
            highlight
          />
        </FieldRow>
        <FieldRow label="Study Site" htmlFor="sr-site_id">
          <SelectField
            id="sr-site_id"
            value={draft?.site_id ?? ""}
            options={domainOptions("site")}
            onChange={(value) => setField("site_id", value)}
            highlight
          />
        </FieldRow>
        <FieldRow label="Category" htmlFor="sr-category_id">
          <SelectField
            id="sr-category_id"
            value={draft?.category_id ?? ""}
            options={domainOptions("category")}
            onChange={(value) => setField("category_id", value)}
          />
        </FieldRow>
        <FieldRow label="Study Type" htmlFor="sr-type_id">
          <SelectField
            id="sr-type_id"
            value={draft?.type_id ?? ""}
            options={domainOptions("study_type")}
            onChange={(value) => setField("type_id", value)}
          />
        </FieldRow>
        <FieldRow label="Study Subtype" htmlFor="sr-subtype_id">
          <SelectField
            id="sr-subtype_id"
            value={draft?.subtype_id ?? ""}
            options={domainOptions("study_subtype")}
            onChange={(value) => setField("subtype_id", value)}
          />
        </FieldRow>
        <FieldRow label="Functional Endpoint" htmlFor="sr-functional_endpoint_id">
          <SelectField
            id="sr-functional_endpoint_id"
            value={draft?.functional_endpoint_id ?? ""}
            options={domainOptions("functional_endpoint")}
            onChange={(value) => setField("functional_endpoint_id", value)}
          />
        </FieldRow>
        <FieldRow label="Dose Route" htmlFor="sr-dose_route_id">
          <SelectField
            id="sr-dose_route_id"
            value={draft?.dose_route_id ?? ""}
            options={domainOptions("dose_route")}
            onChange={(value) => setField("dose_route_id", value)}
          />
        </FieldRow>
        <FieldRow label="Species" htmlFor="sr-species_id">
          <SelectField
            id="sr-species_id"
            value={draft?.species_id ?? ""}
            options={domainOptions("species")}
            onChange={(value) => {
              // The strain list is scoped by species — a strain chosen under
              // the old species is not necessarily valid under the new one.
              setDraft((d) => (d ? { ...d, species_id: value, species_strain_id: "" } : d));
            }}
            highlight
          />
        </FieldRow>
        <FieldRow label="Strain" htmlFor="sr-species_strain_id">
          <SelectField
            id="sr-species_strain_id"
            value={draft?.species_strain_id ?? ""}
            options={strainOptions}
            onChange={(value) => setField("species_strain_id", value)}
          />
        </FieldRow>
        <FieldRow label="Species Count" htmlFor="sr-species_count">
          <NumberField
            id="sr-species_count"
            value={draft?.species_count ?? ""}
            onChange={(value) => setField("species_count", value)}
          />
        </FieldRow>
      </div>

      <div>
        <h3 className="text-sm font-semibold text-foreground mb-1">Client / Personnel</h3>
        <div className="border-b border-border mb-3" />
        <FieldRow label="Sponsor" htmlFor="sr-sponsor">
          <SelectField
            id="sr-sponsor"
            value={draft?.sponsor_id ?? ""}
            options={partnerOptions}
            onChange={(value) => setDraft((d) => (d ? { ...d, sponsor_id: value } : d))}
          />
        </FieldRow>
        <FieldRow label="Study Director" htmlFor="sr-study_director_id">
          <SelectField
            id="sr-study_director_id"
            value={draft?.study_director_id ?? ""}
            options={peopleOptions}
            onChange={(value) => setDraft((d) => (d ? { ...d, study_director_id: value } : d))}
          />
        </FieldRow>
        <FieldRow label="External Study Director" htmlFor="sr-external_study_director">
          <TextField
            id="sr-external_study_director"
            value={draft?.external_study_director ?? ""}
            onChange={(value) => setField("external_study_director", value)}
          />
        </FieldRow>
        <FieldRow label="Study Coordinator" htmlFor="sr-study_coordinator_id">
          <SelectField
            id="sr-study_coordinator_id"
            value={draft?.study_coordinator_id ?? ""}
            options={peopleOptions}
            onChange={(value) => setDraft((d) => (d ? { ...d, study_coordinator_id: value } : d))}
          />
        </FieldRow>
        <FieldRow label="Lead Technician" htmlFor="sr-lead_technician_id">
          <SelectField
            id="sr-lead_technician_id"
            value={draft?.lead_technician_id ?? ""}
            options={peopleOptions}
            onChange={(value) => setDraft((d) => (d ? { ...d, lead_technician_id: value } : d))}
          />
        </FieldRow>
        <FieldRow label="Agency" htmlFor="sr-agency">
          <SelectField
            id="sr-agency"
            value={draft?.agency_id ?? ""}
            options={agencyOptions}
            onChange={(value) => setDraft((d) => (d ? { ...d, agency_id: value } : d))}
          />
        </FieldRow>

        <StudyContributorsSection
          study={study}
          peopleOptions={peopleOptions}
          contributorTypeOptions={domainOptions("contributor_type")}
        />
      </div>
    </div>
  );
}

/**
 * Sales Info: the linked order's own line items, read-only.
 *
 * The legacy screen's "sales_info" page mirrored these into a computed,
 * always-readonly Many2many — real editing happened on the Sale Order form
 * itself, never here. This does the same: it reads the order this study is
 * quoted from and shows what is already on it, with a link to the order for
 * anyone who needs to change something. The invoice schedule the legacy page
 * also carried lives on the Accounting tab here, not duplicated on this one.
 */
function SalesInfoTab({ study }: { study: Study }) {
  const orderId = study.sale_order_id;
  const { data: order, isLoading } = useQuery({
    queryKey: queryKeys.sales.order(orderId ?? "none"),
    queryFn: () => getSaleOrder(orderId as string),
    enabled: Boolean(orderId),
  });

  if (!orderId) {
    return (
      <div className="p-6">
        <p className="text-sm text-muted-foreground">
          This study has no sale order attached — set one in the header to see its line
          items here.
        </p>
      </div>
    );
  }

  if (isLoading || !order) {
    return <div className="p-6 text-sm text-muted-foreground">Loading…</div>;
  }

  return (
    <div className="p-6">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">
          Order Lines — {order.name ?? "Unnamed"}
        </h3>
        <Link
          href={`/sales/${order.id}`}
          className="text-xs text-primary hover:underline"
        >
          Open order →
        </Link>
      </div>
      {order.lines.length === 0 ? (
        <p className="text-sm text-muted-foreground">No line items on this order.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="py-2 font-medium">Description</th>
              <th className="py-2 font-medium">Qty</th>
              <th className="py-2 font-medium">Unit Price</th>
              <th className="py-2 font-medium">Discount</th>
              <th className="py-2 font-medium">Total</th>
            </tr>
          </thead>
          <tbody>
            {order.lines.map((line) => (
              <tr key={line.id} className="border-b border-border/50">
                <td className="py-2">{line.description}</td>
                <td className="py-2 tabular-nums">{line.qty}</td>
                <td className="py-2 tabular-nums">
                  {formatMoney(line.price_unit, order.currency)}
                </td>
                <td className="py-2 tabular-nums">{line.discount}%</td>
                <td className="py-2 tabular-nums">
                  {formatMoney(line.price_total, order.currency)}
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={4} className="py-2 text-right text-xs text-muted-foreground">
                Total
              </td>
              <td className="py-2 tabular-nums font-medium text-foreground">
                {formatMoney(order.amount_total, order.currency)}
              </td>
            </tr>
          </tfoot>
        </table>
      )}
      <p className="mt-4 text-xs text-muted-foreground">
        Read-only here — edit line items on the order itself.
      </p>
    </div>
  );
}

/**
 * Test Substances: what this study draws against — test articles, reagents,
 * controlled substances and veterinary medicines alike.
 *
 * The legacy screen split these into three near-identical models with their
 * own dashboards, reachable only outside the study form; this app already
 * collapsed them into one `Substance` register (Substance Tracker, its own
 * app, gated by its own permissions). A substance is one-to-many to study —
 * the same physical test article several studies can draw against — so this
 * tab books an EXISTING register row onto the study rather than creating one.
 * That is Projects' own `manage_substances` verb, gated separately from
 * baseline `read`: a plain study role can book/unbook a substance here with no
 * Substance Tracker group of its own (see `services/substance_bridge.py` on
 * the backend). Everything else about a substance — receiving it, weighing
 * it, its chain of custody — stays Substance Tracker's own page and its own
 * permissions; this tab only ever adds or removes one row in the study↔
 * substance link table.
 */
function TestSubstancesTab({ study }: { study: Study }) {
  const queryClient = useQueryClient();
  const [linking, setLinking] = useState(false);
  const [unlinkTarget, setUnlinkTarget] = useState<StudySubstanceItem | null>(null);

  const listKey = queryKeys.studyRadar.substances(study.id);

  const { data: substances = [], isLoading } = useQuery({
    queryKey: listKey,
    queryFn: () => fetchStudySubstances(study.id),
  });

  // Real, convertible units of mass/volume from `products`' UoM table —
  // `amount_received_unit_id` points there, same as the substance detail
  // page's own Details/Storage panel (CLAUDE.md's substance_tracker/products
  // dependency note).
  const { data: uomPage } = useQuery({
    queryKey: queryKeys.products.uoms(),
    queryFn: () => fetchUoMs(),
    staleTime: 5 * 60 * 1000,
  });
  const unitLabel = (unitId: string | null) =>
    uomPage?.items.find((u) => u.id === unitId)?.name ?? "";

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: listKey });
  }

  const unlink = useMutation({
    mutationFn: (substanceId: string) => unlinkStudySubstance(study.id, substanceId),
    onSuccess: () => {
      setUnlinkTarget(null);
      invalidate();
    },
  });

  return (
    <div className="p-6">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Test Substances</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Test articles, reagents, controlled substances and veterinary medicines
            booked onto this study.
          </p>
        </div>
        <PermissionGate appId="study_radar" action="manage_substances">
          <Button type="button" size="sm" variant="outline" onClick={() => setLinking(true)}>
            <Plus className="mr-1.5 h-3.5 w-3.5" />
            Link a substance
          </Button>
        </PermissionGate>
      </div>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : substances.length === 0 ? (
        <div className="rounded-xl border border-dashed border-border py-12 text-center">
          <p className="text-sm text-muted-foreground">
            Nothing booked onto this study yet. Link an existing substance from
            Pharmacy&apos;s register here.
          </p>
        </div>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="py-2 font-medium">Number</th>
              <th className="py-2 font-medium">Kind</th>
              <th className="py-2 font-medium">Name</th>
              <th className="py-2 font-medium">Expiration</th>
              <th className="py-2 font-medium">Used for this study</th>
              <th className="w-28 py-2 font-medium" />
            </tr>
          </thead>
          <tbody>
            {substances.map((substance) => (
              <tr key={substance.id} className="border-b border-border/50">
                <td className="py-2 font-mono text-xs text-foreground">
                  {substance.number}
                </td>
                <td className="py-2">{SUBSTANCE_KIND_LABELS[substance.kind]}</td>
                <td className="py-2">{substance.name ?? "—"}</td>
                <td className="py-2">{substance.expiration_date ?? "—"}</td>
                <td className="py-2 tabular-nums">
                  {Number(substance.amount_used) > 0
                    ? `${substance.amount_used} ${unitLabel(substance.amount_received_unit_id)}`.trim()
                    : "—"}
                </td>
                <td className="py-2 text-right">
                  <Link
                    href={`/substance-tracker/substances/${substance.id}`}
                    className="text-xs text-primary hover:underline"
                  >
                    Open →
                  </Link>
                  <PermissionGate appId="study_radar" action="manage_substances">
                    <button
                      type="button"
                      onClick={() => setUnlinkTarget(substance)}
                      className="ml-3 text-xs text-destructive hover:underline"
                    >
                      Unbook
                    </button>
                  </PermissionGate>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {linking && (
        <LinkSubstanceDialog
          study={study}
          onClose={() => setLinking(false)}
          onLinked={() => {
            setLinking(false);
            invalidate();
          }}
        />
      )}

      <ConfirmDialog
        open={unlinkTarget != null}
        title="Unbook substance"
        message={
          <>
            Remove{" "}
            <span className="font-medium text-foreground">
              {unlinkTarget?.name ?? unlinkTarget?.number}
            </span>{" "}
            from this study? The substance itself, and any other study it&apos;s
            still booked onto, is untouched.
          </>
        }
        confirmLabel="Unbook"
        pending={unlink.isPending}
        error={unlink.error}
        onCancel={() => setUnlinkTarget(null)}
        onConfirm={() => unlinkTarget && unlink.mutate(unlinkTarget.id)}
      />
    </div>
  );
}

/** Search-and-pick dialog for booking an existing Substance Tracker register
 *  row onto this study. Mirrors `StudyCombobox`'s debounced-typeahead shape,
 *  but as a standalone `Modal` rather than an inline field — picking here is
 *  an action (link now), not a form value being composed. */
function LinkSubstanceDialog({
  study,
  onClose,
  onLinked,
}: {
  study: Study;
  onClose: () => void;
  onLinked: () => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SubstanceListItem[]>([]);
  const [loading, setLoading] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const link = useMutation({
    mutationFn: (substanceId: string) => linkStudySubstance(study.id, substanceId),
    onSuccess: onLinked,
  });

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    if (!query.trim()) {
      setResults([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    debounceRef.current = setTimeout(async () => {
      try {
        setResults(await searchLinkableSubstances(study.id, query.trim()));
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 300);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, study.id]);

  return (
    <Modal open title="Link a substance" onClose={onClose}>
      <div className="relative mb-3">
        <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <input
          autoFocus
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by number, name, lot or barcode…"
          className="h-9 w-full rounded-md border border-input bg-background pl-8 pr-3 text-sm outline-none placeholder:text-muted-foreground"
        />
      </div>

      {link.error && (
        <p className="mb-2 text-xs text-destructive">{messageFor(link.error)}</p>
      )}

      {loading ? (
        <p className="py-6 text-center text-sm text-muted-foreground">Searching…</p>
      ) : !query.trim() ? (
        <p className="py-6 text-center text-sm text-muted-foreground">
          Start typing to search the Pharmacy register.
        </p>
      ) : results.length === 0 ? (
        <p className="py-6 text-center text-sm text-muted-foreground">
          No unlinked substances match.
        </p>
      ) : (
        <ul className="max-h-72 space-y-1 overflow-auto">
          {results.map((substance) => (
            <li key={substance.id}>
              <button
                type="button"
                disabled={link.isPending}
                onClick={() => link.mutate(substance.id)}
                className="flex w-full items-center justify-between rounded-md border border-border px-3 py-2 text-left text-sm transition-colors hover:bg-muted/50 disabled:opacity-50"
              >
                <span className="min-w-0">
                  <span className="block truncate font-medium text-foreground">
                    {substance.name ?? substance.number}
                  </span>
                  <span className="block text-xs text-muted-foreground">
                    {substance.number} · {SUBSTANCE_KIND_LABELS[substance.kind]}
                  </span>
                </span>
                <Plus className="size-3.5 text-muted-foreground shrink-0" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}

function DatesTab({ study }: { study: Study }) {
  return (
    <div className="p-6">
      <Section heading="Schedule">
        <Field
          label="Estimated Initiation"
          value={study.schedule?.date_estimated_initiated}
        />
        <Field label="Initiated" value={study.schedule?.date_initiated} />
        <Field label="In-life End" value={study.schedule?.date_in_life_end} />
        <Field label="Completed" value={study.schedule?.date_completed} />
        <Field
          label="Draft Report Due"
          value={study.schedule?.draft_report_due_date}
        />
        <Field
          label="Costing Provided"
          value={study.schedule?.date_costing_provided}
        />
      </Section>
    </div>
  );
}

/**
 * On-Time Reporting: whether the draft report is tracking to its due date.
 *
 * The legacy compute (`is_draft_report_on_schedule`) hard-raised a UserError
 * whenever the estimated send date was missing — every study before Report
 * Typing has no estimate yet, so replicating that would fail constantly here.
 * This shows "not yet estimated" instead of failing, and otherwise compares
 * the same two dates the legacy field did.
 */
function OnTimeReportingTab({ study }: { study: Study }) {
  const schedule = study.schedule;
  const due = schedule?.draft_report_due_date ?? null;
  const estimated = schedule?.draft_report_send_date_estimated ?? null;
  const actual = schedule?.draft_report_send_date_actual ?? null;

  const onSchedule = estimated && due ? estimated <= due : null;

  return (
    <div className="p-6 space-y-8">
      <Section heading="Draft Report">
        <Field label="Due Date" value={due} />
        <Field label="Estimated Send Date" value={estimated} />
        <Field label="Actual Send Date" value={actual} />
      </Section>

      <div>
        <h3 className="text-sm font-semibold text-foreground mb-1">Status</h3>
        <div className="border-b border-border mb-4" />
        {actual ? (
          <p className="flex items-center gap-1.5 text-sm text-foreground">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
            Sent {actual}
          </p>
        ) : onSchedule === true ? (
          <p className="flex items-center gap-1.5 text-sm text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="h-4 w-4" />
            On schedule
          </p>
        ) : onSchedule === false ? (
          <p className="flex items-center gap-1.5 text-sm text-amber-600 dark:text-amber-400">
            <AlertTriangle className="h-4 w-4" />
            At risk — estimated after the due date
          </p>
        ) : (
          <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <Clock className="h-4 w-4" />
            {due ? "Not yet estimated" : "No due date set"}
          </p>
        )}
      </div>
    </div>
  );
}

/**
 * Activity: the study's Chatter thread, plus its electronic signatures.
 *
 * The thread is the platform's own widget and the platform's own endpoints --
 * `register_chatter_model(Study, app_name="study_radar")` makes reading it
 * follow the same permission as reading the study. Field changes appear as
 * tracking entries, the rest as notes the services posted, and people can talk
 * on the same timeline rather than in a separate system.
 *
 * Signatures are listed above it rather than inside it. A signature is a
 * different kind of fact from a message -- it re-authenticated somebody, it
 * fixes a content hash, and it can go stale when the record beneath it moves --
 * and flattening it into a note would lose exactly the part that matters.
 */
function ActivityTab({ study }: { study: Study }) {
  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.studyRadar.signatures(study.id),
    queryFn: () => fetchStudySignatures(study.id),
  });

  return (
    <div className="p-6 space-y-8">
      {signatures.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold text-foreground mb-1">
            Electronic signatures
          </h3>
          <div className="border-b border-border mb-4" />
          <div className="space-y-2">
            {signatures.map((signature) => (
              <div
                key={signature.id}
                className="flex items-start gap-3 rounded-md border border-border p-3"
              >
                <PenLine className="h-4 w-4 text-primary mt-0.5 shrink-0" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm text-foreground">{signature.signed_meaning}</p>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    {new Date(signature.signed_at).toLocaleString()} · re-authenticated
                    by {signature.reauth_method}
                  </p>
                </div>
                {/* A stale signature is not a forgery — the record beneath it
                    moved — but it has to be visible either way. */}
                {signature.is_still_valid === false ? (
                  <span className="flex items-center gap-1 text-xs text-amber-600 dark:text-amber-400 shrink-0">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    Record changed since signing
                  </span>
                ) : (
                  <span className="flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400 shrink-0">
                    <ShieldCheck className="h-3.5 w-3.5" />
                    Valid
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <Chatter resModel="sr_study" resId={study.id} />
    </div>
  );
}

export function StudyDetailTabs({
  study,
  draft,
  setDraft,
  peopleOptions,
  partnerOptions,
  agencyOptions,
}: {
  study: Study;
  draft: Draft | null;
  setDraft: (update: (current: Draft | null) => Draft | null) => void;
  peopleOptions: Option[];
  partnerOptions: Option[];
  agencyOptions: Option[];
}) {
  const [activeTab, setActiveTab] = useState<Tab>("Study Details");

  /* The panel is in normal flow and the page scrolls around it.
   *
   *  It used to be `flex-1 min-h-0` inside a viewport-height page whose every
   *  other section was `shrink-0`. That arithmetic only worked while the header
   *  above happened to be short enough: once the header grew, `flex-1` resolved
   *  to zero and every tab rendered an invisible panel — the tab bar was there,
   *  the content had nowhere to go, and the page could not be scrolled to find
   *  it because it was exactly viewport-height. Growing content should make a
   *  page longer, never make a region disappear.
   *
   *  The tab bar is sticky instead, so it stays reachable in a long panel. That
   *  needs the nearest scrolling ancestor to be the app content area, so
   *  nothing between here and it may set `overflow`. */
  return (
    <div className="flex flex-col">
      <div
        role="tablist"
        className="sticky top-0 z-20 flex items-end overflow-x-auto border-b border-border bg-card px-4"
      >
        {TABS.filter((tab) => !HIDDEN_TABS.has(tab)).map((tab) => (
          <button
            key={tab}
            role="tab"
            aria-selected={activeTab === tab}
            onClick={() => setActiveTab(tab)}
            className={cn(
              "flex items-center px-3 py-2.5 text-sm font-medium whitespace-nowrap border-b-2 transition-colors",
              activeTab === tab
                ? "text-primary border-primary"
                : "text-foreground/60 border-transparent hover:text-foreground hover:border-border",
            )}
          >
            {tab}
          </button>
        ))}
      </div>

      <div>
        {activeTab === "Study Details" && (
          <StudyDetailsTab
            study={study}
            draft={draft}
            setDraft={setDraft}
            peopleOptions={peopleOptions}
            partnerOptions={partnerOptions}
            agencyOptions={agencyOptions}
          />
        )}
        {activeTab === "Test Substances" && <TestSubstancesTab study={study} />}
        {activeTab === "Documents" && <AttachmentsPanel study={study} />}
        {activeTab === "Sales Info" && <SalesInfoTab study={study} />}
        {activeTab === "Milestones" && <MilestonesPanel study={study} />}
        {activeTab === "Change Orders" && (
          <PermissionGate
            appId="study_radar"
            action="view_financials"
            fallback={
              <div className="py-16 text-center text-sm text-muted-foreground">
                Financial details are restricted.
              </div>
            }
          >
            <ChangeOrdersPanel study={study} />
          </PermissionGate>
        )}
        {activeTab === "Dates" && <DatesTab study={study} />}
        {activeTab === "Animal Order" && <AnimalOrderPanel study={study} />}
        {activeTab === "Rooms" && <FacilityReservationsPanel study={study} />}
        {activeTab === "Accounting" && (
          <PermissionGate
            appId="study_radar"
            action="view_financials"
            fallback={
              <div className="py-16 text-center text-sm text-muted-foreground">
                Financial details are restricted.
              </div>
            }
          >
            <AccountingPanel study={study} />
          </PermissionGate>
        )}
        {activeTab === "On-Time Reporting" && <OnTimeReportingTab study={study} />}
        {activeTab === "Admin" && <AdminPanel study={study} />}
        {activeTab === "Test Systems" && (
          <ComingInPhase name="Test system (animal) assignment" phase="a later phase" />
        )}
        {activeTab === "PPS" && <PpsPanel study={study} />}
        {activeTab === "Activity & Audit" && <ActivityTab study={study} />}
      </div>
    </div>
  );
}
