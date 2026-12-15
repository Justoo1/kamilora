import { useAuth } from "@/context/auth-context";

export type PermissionAction =
  | "read"
  | "create"
  | "update"
  | "delete"
  | "seepersonaldata"
  // Synapse: message edit/delete history and channel legal hold (ADR 0001 D1).
  | "audit"
  // SOP authoring: create/edit a version and its procedures, and submit it for
  // approval. Approval itself is owner-based, not a verb.
  | "submit"
  // SOP: archive/unarchive, weaker than delete so the Archivist can retire an
  // old revision without being able to destroy records.
  | "archive"
  // SOP scoped readers. Deliberately NOT `read` — holding `read` is what makes
  // a caller a broad reader in the backend row rule.
  | "read_external"
  | "read_internal_only"
  // SOP: reading groups, other people's readings and grids, and the
  // tenant-wide compliance report.
  | "manage_readings"
  // SOP: decide a version or an unarchive request on a document you do NOT
  // own (the SOP Approver add-on). The owner can always decide without it.
  | "approve"
  // SOP: sign off a version awaiting review (the SOP Reviewer add-on).
  // Only meaningful in a region with FEATURE_SOP_REVIEWER on — see
  // SessionUser.feature_sop_reviewer_enabled.
  | "review"
  // SOP index snapshots — generate/regenerate/delete (sop_tracker app)
  | "manage_index_snapshots"
  // Supply ordering: put approved item requests on an RFQ, add one to an open
  // RFQ, or take it off again (the buyer, not the approver).
  | "order"
  // Products cost visibility (D-13 — gates the margin report, PROD-821)
  | "read_cost"
  // Inventory warehouse configuration: locations + settings (NAP-130).
  // Sits above the operator tier, so an Inventory User can move stock without
  // being able to reshape the warehouse it lives in.
  | "configure"
  // Website: put a page or post on the public site, take it off, switch the
  // site on. Exams and Fees gate the same word through `has("publish")`.
  | "publish"
  // Sales: a manager reopening a lost quotation (CRM rebuild, decision N2) —
  // a Sales User can mark one lost but not undo it.
  | "restore"
  | "read_all"
  // Veterinary Care: bench work (cage-side reports, rounds, recording a dose)
  // and clinical acts (triage, SOAP sign-off, prescribing, completing a case).
  | "record"
  | "treat"
  // Facility: room/floor/room-type/amenity/service admin config, split from
  // ordinary reservation create/update (ERP-503).
  | "manage_config"
  | "delete_config"
  // ── Projects (one app, a verb ladder; see backend permissions.py) ──
  // Lifecycle. Each is named by the transition table, so the UI's "can I move
  // this study" question is answered by the same data the server enforces.
  | "manage_pipeline"
  | "manage_operations"
  | "quality_review"
  | "approve_report"
  | "archive_study"
  // Milestones. `record_milestone_actuals` is the bench verb: set actual start
  // and completion on a study you work on but do not own.
  | "manage_milestones"
  | "record_milestone_actuals"
  | "request_date_change"
  | "approve_date_change"
  | "delete_milestone"
  // Money. `view_financials` gates the Accounting tab, and the server omits the
  // block entirely rather than sending it for the client to hide.
  | "view_financials"
  | "manage_costing"
  | "manage_invoice_schedule"
  | "manage_attachments"
  | "bulk_operations"
  | "run_reports"
  | "manage_report_runs"
  // Projects: dosing groups on a study.
  | "manage_animal_groups"
  // Projects: book/unbook an existing Substance Tracker register row onto
  // a study — not creating one. See substance_bridge.py on the backend.
  | "manage_substances"
  // Substance Tracker (its own app). `manage_controlled` narrows the others to
  // the controlled register rather than replacing them, matching the backend
  // check in substance_tracker/services/substances.py.
  | "record_custody"
  | "manage_controlled"
  // Regulated acts (21 CFR Part 11 / GLP).
  | "export_audit"
  | "sign"
  // Test Management: countersign a physical exam. Deliberately NOT implied by
  // `update` — performing an exam and attesting to it are different duties,
  // and the server refuses it on your own exam whatever role you hold.
  | "review_exam"
  // Test Management: create colony records from a purchase order line. A
  // Purchase user must not gain it by holding purchase rights.
  | "intake"
  // Test Management: the bulk weight spreadsheet import.
  | "import_weights"
  // Test Management: change WHICH ANIMAL a record is — ID number, species,
  // strain, sex, date of birth, arrival, vendor. Odoo's super-user-only
  // `change_id`, as a verb.
  | "amend_identity"
  // Test Management: Odoo's report groups — Vaccination Report Group's Due
  // Dates sheet and Pain Reporting's Pain Category report.
  | "report_due_dates"
  | "report_pain"
  // ── QADM (one app, a verb ladder; see backend permissions.py) ──
  | "create_audit"
  | "update_audit"
  | "delete_audit"
  | "manage_findings"
  | "dispose_finding"
  | "qa_review"
  | "sd_review"
  // Report Production, CAPA, and Deviation/NCR verbs — not yet enforceable
  // (their tables/endpoints land in later phases) but listed here so a role
  // granted once does not need to be re-granted later.
  | "report_dm_action"
  | "report_qa_action"
  | "report_sd_action"
  | "capa_manage"
  | "capa_close"
  | "capa_action_update"
  | "deviation_report"
  | "deviation_investigate"
  | "deviation_disposition"
  // Cost Estimate (pt_costing): edit `adj_percentage` on an estimate. Super
  // User only — kept as its own narrow verb rather than folded into
  // `configure`, same reasoning as the backend permissions.py comment.
  | "adjust"
  // ── Deviation Tracker (standalone module, own ladder; see backend
  // api/v1/deviation_tracker/permissions.py — NOT qadm's own Deviation/NCR
  // system above). Most of its verbs (capa_manage, capa_close,
  // capa_action_update, deviation_report, deviation_investigate, configure,
  // archive) are already declared elsewhere in this flat union and are
  // reused as-is; these three are new to this module. ──
  | "deviation_review"
  | "deviation_final_sign"
  | "deviation_edit_severity"
  // Document Library: who opened a document, and removing a trashed one's
  // files for good once its retention has passed.
  | "view_access_log"
  | "purge"
  | "manage_retention"
  // ── Environmental monitoring (see backend api/v1/environmental/
  // permissions.py). `read`, `create`, `update`, `delete` and `configure` are
  // already declared elsewhere in this flat union and are reused as-is; these
  // four are new. Two of them exist specifically because the legacy Odoo module
  // got them wrong. ──
  // CSV/PDF of the numerical data. Its own verb because Odoo gated "Print
  // Numerical Data" behind a super-user group, not behind plain read.
  | "export"
  // Edit the alarm limits. Separate from `configure` because the Odoo ACL gave
  // `base.group_user` — every internal user — full CRUD on the threshold table,
  // so anyone with a login could silence the facility's alarms.
  | "manage_thresholds"
  | "alarm_acknowledge"
  // A notification-recipient marker, never a route guard: it replaces a group
  // that was looked up by its display name, so renaming it in the UI would
  // have silently disabled every alarm.
  | "alarm_receive"
  // ── Document Management (own app; see backend permissions.py). One verb
  // per document kind, because Odoo's "Formulation Sheet Verifier" was a
  // pharmacy person who must not see the Change Order's money. ──
  | "export_change_order"
  | "export_formulation"
  | "export_deviation"
  // Settings: the delegated "User Access Manager" — assign groups to other
  // users and nothing else (backend users/permissions.py, PROTECTED_GROUPS).
  | "assign_groups"
  // Settings: "User Support" — send a password reset or resend an invitation
  // from Settings → Users and nothing else (backend users/permissions.py).
  | "reset_passwords"
  | "resend_invitations"
  // Maintenance: a notification-recipient marker, never a route guard — same
  // shape as `alarm_receive` above (backend maintenance/permissions.py).
  | "notify"
  // Accounting reconciliation: apply an outstanding credit to an invoice
  // (all three accounting roles), undo a reconciliation (Manager+), and
  // reconcile across a different partner (Admin only) — see
  // backend accounting/permissions.py.
  | "apply_outstanding"
  | "unreconcile"
  | "reconcile_any_partner"
  // Facility study planner (backend facility/permissions.py): plan a
  // reservation's work from its study design; approve the study model.
  | "plan"
  | "approve_plan"
  // Employees: filter the register for inactive employees (the Employee
  // Inactive Viewer group only).
  | "view_inactive";

type AppPermissions = {
  canRead: boolean;
  canCreate: boolean;
  canUpdate: boolean;
  canDelete: boolean;
  /** Special HR right: may view sensitive personal fields (DOB, personal email/phone, gender, nationality) */
  canSeePersonalData: boolean;
  /** Generic check for any action string (future-proof) */
  has: (action: string) => boolean;
};

/** Which inventory right stands in for each products right.
 *
 *  Mirrors `INVENTORY_EQUIVALENT` in `backend/app/api/v1/products/dependencies.py`
 *  — the backend lets an `inventory` grant satisfy the equivalent products
 *  check, so the UI has to agree or it hides buttons the API would have
 *  accepted. The two cost rights borrow from read/update because inventory has
 *  no cost tier of its own; see the backend comment for why. */
const PRODUCTS_FROM_INVENTORY: Record<string, string> = {
  read: "read",
  create: "create",
  update: "update",
  delete: "delete",
  read_cost: "read",
  update_cost: "update",
};

/** Every right, including ones added after this was written.
 *
 *  `is_admin` bypasses permission checks outright on the server
 *  (`auth/dependencies.require_permission`, logged as `admin_bypass`), so the UI
 *  has to mean the same thing or it hides screens the API would serve.
 *
 *  Enumerating the actions is what went wrong before: `AppSidebar` kept its own
 *  list of four — read, create, update, delete — and `configure` arrived later
 *  without it. The result was an administrator seeing *less* of the app than a
 *  plain Inventory Admin: Warehouse Management opened fine by URL, while the nav
 *  entry pointing at it stayed hidden. Answering `true` to anything is the only
 *  version of this that cannot rot. */
class EveryPermission extends Set<string> {
  has(): boolean {
    return true;
  }
}

/** The permission set an `is_admin` user holds. Shared by the pages and the
 *  sidebar so the two can never again disagree about what an admin may see. */
export function adminPermissions(): Set<string> {
  // Seeded with the everyday actions so `size` is non-zero and iterating gives
  // something sensible; `has` is what every caller actually gates on.
  return new EveryPermission([
    "read",
    "create",
    "update",
    "delete",
    "configure",
  ]);
}

type UserGroup = { app_name: string; permissions: string[] };

/** The permissions a user effectively holds on `appId`, including any granted
 *  by an equivalent right on another app. Shared with `AppSidebar` so a nav
 *  entry and the screen it links to never disagree about who may see it. */
export function resolvePermissions(
  groups: UserGroup[],
  appId: string,
): Set<string> {
  const perms = new Set(
    groups.filter((g) => g.app_name === appId).flatMap((g) => g.permissions),
  );

  if (appId === "products") {
    const inventory = new Set(
      groups
        .filter((g) => g.app_name === "inventory")
        .flatMap((g) => g.permissions),
    );
    for (const [right, equivalent] of Object.entries(PRODUCTS_FROM_INVENTORY)) {
      if (inventory.has(equivalent)) perms.add(right);
    }
  }

  return perms;
}

export function useAppPermissions(appId: string): AppPermissions {
  const { state } = useAuth();

  if (state.status !== "authenticated") {
    return {
      canRead: false,
      canCreate: false,
      canUpdate: false,
      canDelete: false,
      canSeePersonalData: false,
      has: () => false,
    };
  }

  const { user } = state;

  if (user.is_admin) {
    const all = adminPermissions();
    return {
      canRead: true,
      canCreate: true,
      canUpdate: true,
      canDelete: true,
      canSeePersonalData: true,
      has: (action: string) => all.has(action),
    };
  }

  const perms = resolvePermissions(user.groups, appId);

  return {
    canRead: perms.has("read"),
    canCreate: perms.has("create"),
    canUpdate: perms.has("update"),
    canDelete: perms.has("delete"),
    canSeePersonalData: perms.has("seepersonaldata"),
    has: (action: string) => perms.has(action),
  };
}
