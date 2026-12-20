import {
  Upload,
  Smartphone,
  Users,
  ShieldAlert,
  BarChart4,
  Building2,
  LayoutGrid,
  BarChart2,
  Settings,
  UserCheck,
  Activity,
  ClipboardList,
  Gauge,
  SprayCan,
  ShoppingBasket,
  Microscope,
  Rabbit,
  CalendarDays,
  Beaker,
  TestTube,
  Stethoscope,
  ShieldCheck,
  FileText,
  AlertTriangle,
  UserCog,
  Globe,
  Wrench,
  Radar,
  Archive,
  FlaskConical,
  BarChart3,
  Receipt,
  ReceiptText,
  LayoutDashboard,
  Pill,
  ClipboardCheck,
  HeartPulse,
  TrendingUp,
  TrendingDown,
  CreditCard,
  BookOpen,
  FileMinus,
  Users2,
  MessageSquare,
  Inbox,
  Hash,
  MessageCircle,
  PencilLine,
  SlidersHorizontal,
  TextSearch,
  ScanSearch,
  Landmark,
  BookMarked,
  Package,
  Boxes,
  ShoppingCart,
  XCircle,
  CalendarClock,
  Clock,
  Truck,
  LifeBuoy,
  Briefcase,
  Network,
  HelpCircle,
  Thermometer,
  Radio,
  BellRing,
  Sparkles,
  Calculator,
  FileOutput,
  Target,
  Handshake,
  Rows3,
  FolderOpen,
  Trash2,
  PawPrint,
  GraduationCap,
  School,
  UsersRound,
  FileSpreadsheet,
  Table2,
  Banknote,
  Wallet,
  Megaphone,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import {
  SHOW_STOCK_COUNTS,
  SHOW_VALUATION_ACCOUNTS,
} from "./inventory-ui-flags";

// ── Nav types ────────────────────────────────────────────────────────────────

export type NavLeaf = {
  type: "leaf";
  label: string;
  href: string;
  adminOnly?: boolean;
  /** Override the parent sidebar's appId for this leaf's permission check */
  appId?: string;
  /** Hide this leaf unless the user has at least one of these permissions in the resolved app */
  requiredPermissions?: string[];
  /**
   * Hide this leaf when the named tenant feature flag is off (§13 — UI gate
   * ONLY). Never access control: the endpoints behind a hidden leaf keep their
   * own permission gate, so someone with the URL is still refused by the API
   * on rights, and still allowed by it when the flag is merely off.
   */
  featureFlag?: string;
  /**
   * Which tenant settings row `featureFlag` is read from. Defaults to
   * "products" — the only source when this mechanism was introduced. Inventory
   * flags (`storage_locations`) live on a different row and a different app's
   * endpoint, hence the choice (NAP-155).
   */
  featureFlagApp?: "products" | "inventory" | "attendance";
};

/**
 * A group's child: either a leaf, or another group.
 *
 * Nesting is supported and no inventory group uses it any more — Configuration
 * was the only one, and its single child group was removed in NAP-217 once it
 * held nothing but one list. Kept because the capability is what lets a
 * sidebar express a real hierarchy rather than flattening it into sibling
 * groups, which is what this one had to do before it existed.
 *
 * `appId` inheritance runs down the whole chain: a child without its own
 * `appId` resolves to its nearest ancestor's, and the sidebar's `appId` at the
 * root. A group is dropped when every descendant resolves hidden.
 */
export type NavGroupChild = NavLeaf | NavGroup;

export type NavGroup = {
  type: "group";
  label: string;
  /** Optional on a nested group. An icon on a child group reads as a peer of
   *  the top-level tabs rather than something inside one, so a nested group
   *  goes without. Top-level groups still carry one. */
  icon?: LucideIcon;
  children: NavGroupChild[];
  adminOnly?: boolean;
  /** Override the parent sidebar's appId for this group's permission check */
  appId?: string;
  /** Hide this group unless the user has at least one of these permissions in the resolved app */
  requiredPermissions?: string[];
};

export type NavLink = {
  type: "link";
  label: string;
  href: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  /** Override the parent sidebar's appId for this link's permission check */
  appId?: string;
  /** Hide this link unless the user has at least one of these permissions in the resolved app */
  requiredPermissions?: string[];
  /**
   * More apps whose permissions also show this link, for a screen more than one
   * app's role may open (its API guard accepts either). Checked together with
   * `appId`: the link shows when any of them holds one of `requiredPermissions`.
   */
  alsoAppIds?: string[];
  /** Optional live unread-count key resolved by `useNavBadges` (e.g. "synapse:inbox"). */
  badgeKey?: string;
};

export type NavEntry = NavGroup | NavLink;

export type AppSidebarConfig = {
  appId: string;
  appName: string;
  appSubtitle: string;
  appIcon: LucideIcon;
  nav: NavEntry[];
  cta?: {
    label: string;
    href: string;
    /** Override the sidebar's appId when checking `create` permission for the CTA */
    appId?: string;
  };
  /** Groups that should be open by default (by label) */
  defaultOpen?: string[];
};

// ── HR / Employees ───────────────────────────────────────────────────────────

export const HR_NAV: AppSidebarConfig = {
  appId: "hr",
  appName: "Employees",
  appSubtitle: "HR Management",
  appIcon: UserCheck,
  cta: { label: "New Employee", href: "/hr/employees/new", appId: "hr_employees" },
  defaultOpen: ["Employees"],
  nav: [
    {
      type: "group",
      label: "Employees",
      icon: Users,
      appId: "hr_employees",
      children: [
        { type: "leaf", label: "All Employees", href: "/hr/employees" },
        { type: "leaf", label: "My Team", href: "/hr/employees/my-team" },
        // "New Hire Onboarding" leaf hidden for now — re-enable when onboarding is picked back up.
      ],
    },
    // "Employee Directory" link hidden for now (2026-11-02) — the page and its
    // route are untouched; re-add the link here to bring it back.
    {
      type: "link",
      label: "Departments",
      icon: Building2,
      href: "/hr/departments",
      appId: "hr_departments",
    },
    {
      type: "link",
      label: "Competency Search",
      icon: ScanSearch,
      href: "/hr/competency-search",
      // Every Employee User, plus training-record readers — the API's
      // COMPETENCY_SEARCH_GRANTS (hr/dependencies.py).
      appId: "hr_employees",
      alsoAppIds: ["hr_training"],
      requiredPermissions: ["read"],
    },
    {
      type: "group",
      label: "Advanced Tools",
      icon: BarChart2,
      children: [
        { type: "leaf", label: "Org Chart", href: "/hr/advanced-tools/org-chart", appId: "hr_employees" },
        { type: "leaf", label: "Time Off", href: "/hr/advanced-tools/time-off", appId: "hr_time_off" },
        // "Payroll Summary" leaf hidden for now (2026-11-02) — page and route untouched.
      ],
    },
    // Payroll (api/v1/payroll, permission app hr_payroll): pay runs, pay
    // profiles, and for whoever configures, settings and PAYE tax bands.
    {
      type: "group",
      label: "Payroll",
      icon: Banknote,
      appId: "hr_payroll",
      children: [
        { type: "leaf", label: "Pay Runs", href: "/payroll/runs" },
        { type: "leaf", label: "Pay Profiles", href: "/payroll/profiles" },
        { type: "leaf", label: "Tax Bands", href: "/payroll/tax-bands" },
        { type: "leaf", label: "Settings", href: "/payroll/settings" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "hr_configuration",
      requiredPermissions: ["create", "update"],
      children: [
        { type: "leaf", label: "Job Positions", href: "/hr/config/job-positions" },
        { type: "leaf", label: "Job Titles", href: "/hr/config/job-titles" },
        { type: "leaf", label: "Work Locations", href: "/hr/config/work-locations" },
        { type: "leaf", label: "Activity Types", href: "/hr/config/activity-types" },
        // "Onboarding Templates" leaf hidden for now — re-enable when onboarding is picked back up.
      ],
    },
    {
      type: "group",
      label: "Training Setup",
      icon: Microscope,
      appId: "hr_training_config",
      requiredPermissions: ["create", "update"],
      children: [
        { type: "leaf", label: "Training Skills", href: "/hr/config/training-skills" },
        { type: "leaf", label: "Curriculum Skills", href: "/hr/config/curriculum-skills" },
        { type: "leaf", label: "Species", href: "/hr/config/species" },
        { type: "leaf", label: "Trainings", href: "/hr/config/trainings" },
      ],
    },
    // The app's PDF guide (the platform's one-guide-per-app pattern, as
    // /supply/user-guide). Anyone in the app can read it, whichever HR
    // sub-app they're in, so the link isn't gated on one.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/hr/user-guide" },
  ],
};

// ── Projects ──────────────────────────────────────────────────────────────

export const SR_NAV: AppSidebarConfig = {
  // The backend app name (underscore), which is what group permissions are
  // checked against. With the route slug here a non-admin never had `create`
  // and lost the New Study button (found 2026-10-11).
  appId: "study_radar",
  appName: "Projects",
  appSubtitle: "Study Management",
  appIcon: Radar,
  cta: { label: "New Study", href: "/study-radar/studies/new" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Studies",          icon: ClipboardList, href: "/study-radar/studies" },
    { type: "link", label: "Study Gantt",      icon: CalendarDays,  href: "/study-radar/studies-gantt" },
    { type: "link", label: "Archived Studies", icon: Archive,       href: "/study-radar/archived" },
    { type: "link", label: "Invoice Queue",    icon: Receipt,       href: "/study-radar/invoice-queue" },
    {
      type: "group",
      label: "Reporting",
      icon: BarChart3,
      children: [
        { type: "leaf", label: "Reports",               href: "/study-radar/reports" },
        { type: "leaf", label: "Data Quality",          href: "/study-radar/data-quality" },
        { type: "leaf", label: "Master Study Schedule", href: "/study-radar/reporting/master-schedule" },
        { type: "leaf", label: "Milestones",            href: "/study-radar/reporting/milestones" },
        { type: "leaf", label: "Dates",                 href: "/study-radar/reporting/dates" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      children: [
        { type: "leaf", label: "Merge Studies",          href: "/study-radar/config/merge-studies" },
        { type: "leaf", label: "Invoice Schedule Config", href: "/study-radar/config/invoice-schedule" },
        { type: "leaf", label: "WIP & Deferred Revenue",  href: "/study-radar/config/wip-settings" },
        { type: "leaf", label: "Date Months",            href: "/study-radar/config/date-months" },
        { type: "leaf", label: "Study Type",             href: "/study-radar/config/study-type" },
        { type: "leaf", label: "Study Status",           href: "/study-radar/config/study-status" },
        { type: "leaf", label: "Species",                href: "/study-radar/config/species" },
        { type: "leaf", label: "Room Management",        href: "/facility/config/rooms" },
        { type: "leaf", label: "Activity",               href: "/study-radar/config/activity" },
        { type: "leaf", label: "Milestone Templates",    href: "/study-radar/config/milestone-templates" },
        { type: "leaf", label: "Study Programs",         href: "/study-radar/config/study-programs" },
      ],
    },
  ],
};

// ── Substance Tracker ────────────────────────────────────────────────────────
//
// Its own app, not a page inside Projects — the legacy system had it as a
// separate Odoo module ("Pharmacy") for the same reason: the people who
// receive, store and weigh material are not the people running studies.

export const SUBSTANCE_NAV: AppSidebarConfig = {
  // The backend app name, as for Projects above: the route slug hid Register
  // a Substance and Configuration from every non-admin (found 2026-10-11).
  appId: "substance_tracker",
  appName: "Substance Tracker",
  appSubtitle: "Pharmacy",
  appIcon: FlaskConical,
  cta: { label: "Register a Substance", href: "/substance-tracker/substances/new" },
  defaultOpen: [],
  nav: [
    {
      type: "link",
      label: "Dashboard",
      icon: LayoutDashboard,
      href: "/substance-tracker",
    },
    // One entry for what the legacy system reached through a dashboard tile per
    // register; the register is a filter on the page, not four pages.
    {
      type: "link",
      label: "Substances",
      icon: FlaskConical,
      href: "/substance-tracker/substances",
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      // Visible to a Controlled Substance Manager alone, who holds no
      // `configure` — the one leaf they can use (Controlled Substance Names)
      // would otherwise never be reachable from the sidebar.
      requiredPermissions: ["configure", "manage_controlled"],
      children: [
        { type: "leaf", label: "Fate",               href: "/substance-tracker/config/fate" },
        { type: "leaf", label: "Storage Condition",   href: "/substance-tracker/config/storage-condition" },
        { type: "leaf", label: "Storage Option",      href: "/substance-tracker/config/storage-option" },
        { type: "leaf", label: "Storage Location",    href: "/substance-tracker/config/storage-location" },
        { type: "leaf", label: "Container",           href: "/substance-tracker/config/container" },
        { type: "leaf", label: "Receipt Condition",   href: "/substance-tracker/config/receipt-condition" },
        {
          type: "leaf",
          label: "Controlled Substance Names",
          href: "/substance-tracker/config/controlled-substance-names",
          requiredPermissions: ["manage_controlled"],
        },
      ],
    },
  ],
};

// ── Chemical Inventory ───────────────────────────────────────────────────────
//
// A simplified sibling of Substance Tracker: one register, no custody ledger.
// `appId` is deliberately the real backend app name (`chem_inventory`, with
// the underscore) rather than the route slug — `requiredPermissions` below is
// checked against this field, and a route-slug mismatch here is exactly what
// leaves Substance Tracker's own Configuration group unreachable by a
// non-admin (its `appId` is the hyphenated route slug, not the backend name).
export const CHEM_INVENTORY_NAV: AppSidebarConfig = {
  appId: "chem_inventory",
  appName: "Chemical Inventory",
  appSubtitle: "Chemical Register",
  appIcon: TestTube,
  cta: { label: "New Chemical", href: "/chem-inventory/chemicals/new" },
  defaultOpen: [],
  nav: [
    {
      type: "link",
      label: "Chemicals",
      icon: TestTube,
      href: "/chem-inventory/chemicals",
    },
    // No separate "Import Chemicals" nav link — the list page's own "Import
    // CSV" button is the one entry point, matching how every other module's
    // CSV import is reached (a button on the list, not a sidebar item).
    {
      type: "group",
      label: "Report",
      icon: BarChart3,
      children: [
        { type: "leaf", label: "Chemical List", href: "/chem-inventory/report/chemical-list" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Fate", href: "/chem-inventory/config/fate" },
        { type: "leaf", label: "Storage Condition", href: "/chem-inventory/config/storage-condition" },
        { type: "leaf", label: "Storage Option", href: "/chem-inventory/config/storage-option" },
        { type: "leaf", label: "Receipt Condition", href: "/chem-inventory/config/receipt-condition" },
        { type: "leaf", label: "Container", href: "/chem-inventory/config/container" },
        // Storage Location is not this module's own list — it reuses Substance
        // Tracker's shared reference values, configured over there.
      ],
    },
  ],
};

// ── Cost Estimate (pt_costing) ───────────────────────────────────────────────
//
// `appId` is the real backend app name (`pt_costing`, with the underscore),
// not the route slug — same reasoning as `CHEM_INVENTORY_NAV` above. Using the
// hyphenated route slug instead (as `SUBSTANCE_NAV`/`SR_NAV` do) is the known,
// acknowledged bug that leaves THEIR OWN Configuration groups unreachable by a
// non-admin, since `requiredPermissions` below is checked against this field.
export const PT_COSTING_NAV: AppSidebarConfig = {
  appId: "pt_costing",
  appName: "Cost Estimate",
  appSubtitle: "Study Costing",
  appIcon: Calculator,
  cta: { label: "New Estimate", href: "/pt-costing/cost-estimates/new" },
  defaultOpen: [],
  nav: [
    {
      type: "link",
      label: "Cost Estimates",
      icon: Calculator,
      href: "/pt-costing/cost-estimates",
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Study Types", href: "/pt-costing/config/study-types" },
        { type: "leaf", label: "Phases", href: "/pt-costing/config/phases" },
        { type: "leaf", label: "Tasks", href: "/pt-costing/config/tasks" },
        { type: "leaf", label: "Direct Costs", href: "/pt-costing/config/direct-costs" },
        { type: "leaf", label: "PK Models", href: "/pt-costing/config/pk-models" },
        { type: "leaf", label: "PK Samples", href: "/pt-costing/config/pk-samples" },
        { type: "leaf", label: "PK Productions", href: "/pt-costing/config/pk-productions" },
        { type: "leaf", label: "PK Expenses", href: "/pt-costing/config/pk-expenses" },
        { type: "leaf", label: "Settings", href: "/pt-costing/config/settings" },
      ],
    },
  ],
};

// ── Study Tracker ────────────────────────────────────────────────────────────

export const STUDIES_NAV: AppSidebarConfig = {
  appId: "study-tracker",
  appName: "Study Tracker",
  appSubtitle: "Research Studies",
  appIcon: ClipboardList,
  cta: { label: "New Study", href: "/studies/new" },
  defaultOpen: ["Workspace"],
  nav: [
    {
      type: "group",
      label: "Workspace",
      icon: ClipboardList,
      children: [
        { type: "leaf", label: "Active Projects", href: "/studies/workspace/active" },
        { type: "leaf", label: "Archived", href: "/studies/workspace/archived" },
      ],
    },
    {
      type: "link",
      label: "Phase 1",
      icon: Microscope,
      href: "/studies/phase-1",
    },
    {
      type: "link",
      label: "Phase 2",
      icon: Beaker,
      href: "/studies/phase-2",
    },
    {
      type: "link",
      label: "Settings",
      icon: Settings,
      href: "/studies/settings",
    },
  ],
};

// ── Veterinary Care ──────────────────────────────────────────────────────────

export const VETERINARY_NAV: AppSidebarConfig = {
  appId: "veterinary",
  appName: "Veterinary Care",
  appSubtitle: "Clinical care & welfare",
  appIcon: Stethoscope,
  cta: { label: "New Care Request", href: "/veterinary/cases/new", appId: "veterinary" },
  defaultOpen: ["Cases"],
  nav: [
    {
      type: "link",
      label: "Today",
      icon: LayoutDashboard,
      href: "/veterinary",
      appId: "veterinary",
    },
    {
      // The addon's Tasks menu — same four views, as shareable filters.
      type: "group",
      label: "Cases",
      icon: ClipboardList,
      appId: "veterinary",
      children: [
        { type: "leaf", label: "All Cases", href: "/veterinary/cases" },
        { type: "leaf", label: "My Tasks", href: "/veterinary/cases?assigned_to=me" },
        { type: "leaf", label: "My Requests", href: "/veterinary/cases?requested_by=me&state=all" },
        { type: "leaf", label: "Board", href: "/veterinary/cases?view=board" },
        { type: "leaf", label: "Completed", href: "/veterinary/cases?state=completed" },
      ],
    },
    {
      // Every animal's Timeline and Records, without going through a case
      // or Test System Management (user feedback, 2026-11-19).
      type: "link",
      label: "Animals",
      icon: PawPrint,
      href: "/veterinary/animals",
      appId: "veterinary",
    },
    {
      type: "link",
      label: "Treatment Board",
      icon: Pill,
      href: "/veterinary/treatments",
      appId: "veterinary",
    },
    {
      type: "link",
      label: "Cage-side Reports",
      icon: ScanSearch,
      href: "/veterinary/observations",
      appId: "veterinary",
    },
    {
      type: "link",
      label: "Health Rounds",
      icon: ClipboardCheck,
      href: "/veterinary/rounds",
      appId: "veterinary",
    },
    {
      type: "link",
      label: "Endpoint Watch",
      icon: HeartPulse,
      href: "/veterinary/endpoints",
      appId: "veterinary",
    },
    {
      type: "link",
      label: "Reports",
      icon: BarChart3,
      href: "/veterinary/reports",
      appId: "veterinary",
      requiredPermissions: ["run_reports"],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "veterinary",
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Care Types", href: "/veterinary/settings/care-types" },
        { type: "leaf", label: "Clinical Signs", href: "/veterinary/settings/clinical-signs" },
        { type: "leaf", label: "Health Round Rooms", href: "/veterinary/settings/rounds" },
        { type: "leaf", label: "Thresholds & Alerts", href: "/veterinary/settings/general" },
      ],
    },
    // The module's PDF guide (the platform's one-guide-per-app pattern, as
    // /supply/user-guide). Anyone in the app can read it.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/veterinary/user-guide", appId: "veterinary" },
  ],
};

// ── Compliance ───────────────────────────────────────────────────────────────

export const COMPLIANCE_NAV: AppSidebarConfig = {
  appId: "compliance",
  appName: "Compliance",
  appSubtitle: "GLP & Quality",
  appIcon: ShieldCheck,
  cta: { label: "New SOP", href: "/compliance/documents/new" },
  defaultOpen: ["Documents"],
  nav: [
    {
      type: "group",
      label: "Documents",
      icon: FileText,
      children: [
        { type: "leaf", label: "All SOPs", href: "/compliance/documents" },
        { type: "leaf", label: "Pending Review", href: "/compliance/documents/pending" },
        { type: "leaf", label: "Archived", href: "/compliance/documents/archived" },
      ],
    },
    {
      type: "link",
      label: "Incidents",
      icon: AlertTriangle,
      href: "/compliance/incidents",
    },
    {
      type: "link",
      label: "Audit Trail",
      icon: Activity,
      href: "/compliance/audit",
    },
    {
      type: "link",
      label: "Configuration",
      icon: Settings,
      href: "/compliance/config",
    },
  ],
};

// ── Settings ─────────────────────────────────────────────────────────────────

export const SETTINGS_NAV: AppSidebarConfig = {
  appId: "settings",
  appName: "Settings",
  appSubtitle: "Platform Configuration",
  appIcon: Settings,
  defaultOpen: ["Users & Access"],
  nav: [
    {
      type: "link",
      label: "General",
      icon: Globe,
      href: "/settings/general",
      adminOnly: true,
    },
    {
      type: "group",
      label: "Users & Access",
      icon: UserCog,
      // Admins, plus two delegated groups: "User Access Manager", which may only
      // assign groups to other users (enforced server-side on /users/set-groups),
      // and "User Support", which may only send password resets and resend
      // invitations from All Users.
      appId: "settings",
      requiredPermissions: ["assign_groups", "reset_passwords", "resend_invitations"],
      children: [
        { type: "leaf", label: "All Users",          href: "/settings/users" },
        { type: "leaf", label: "Access Rights",      href: "/settings/users/access-rights", requiredPermissions: ["assign_groups"] },
      ],
    },
    {
      type: "link",
      label: "Company",
      icon: Building2,
      href: "/settings/company",
      adminOnly: true,
    },
    {
      type: "link",
      label: "Apps",
      icon: LayoutGrid,
      href: "/settings/apps",
      adminOnly: true,
    },
    {
      type: "link",
      label: "Payment Details",
      icon: Landmark,
      href: "/settings/payment-details",
      adminOnly: true,
    },
    {
      type: "link",
      label: "Subscription",
      icon: CreditCard,
      href: "/settings/subscription",
      adminOnly: true,
    },
    {
      type: "link",
      label: "Sequence Numbers",
      icon: Hash,
      href: "/settings/sequences",
      adminOnly: true,
    },
    {
      type: "link",
      label: "Groups",
      icon: ShieldCheck,
      href: "/settings/groups",
      adminOnly: true,
    },
    {
      type: "group",
      label: "Technical",
      icon: Wrench,
      adminOnly: true,
      children: [
        { type: "leaf", label: "Email Configuration", href: "/settings/technical/email" },
        { type: "leaf", label: "API Keys",            href: "/settings/technical/api-keys" },
        { type: "leaf", label: "Scheduled Jobs",      href: "/settings/technical/scheduled-jobs" },
        { type: "leaf", label: "Session Management",  href: "/settings/technical/session-management" },
        { type: "leaf", label: "Offline Use",         href: "/settings/technical/offline" },
        { type: "leaf", label: "Synapse",             href: "/settings/technical/synapse" },
        { type: "leaf", label: "Attachments",         href: "/settings/technical/attachments" },
        { type: "leaf", label: "AI Assistant",        href: "/settings/technical/ai-assistant" },
      ],
    },
  ],
};

// ── Accounting ────────────────────────────────────────────────────────────────

export const ACCOUNTING_NAV: AppSidebarConfig = {
  appId: "accounting",
  appName: "Accounting",
  appSubtitle: "Financial Management",
  appIcon: ReceiptText,
  cta: { label: "New Invoice", href: "/accounting/invoices/new" },
  defaultOpen: ["Customers"],
  nav: [
    { type: "link",  label: "Overview",    icon: LayoutDashboard, href: "/accounting" },
    {
      type: "group",
      label: "Customers",
      icon: TrendingUp,
      children: [
        { type: "leaf", label: "Invoices",     href: "/accounting/invoices" },
      ],
    },
    {
      type: "group",
      label: "Vendors",
      icon: TrendingDown,
      children: [
        { type: "leaf", label: "Bills", href: "/accounting/bills" },
      ],
    },
    { type: "link",  label: "Credit Notes", icon: FileMinus,       href: "/accounting/credit-notes" },
    { type: "link",  label: "Payments",      icon: CreditCard,      href: "/accounting/payments" },
    { type: "link", label: "Bank Reconciliation", icon: Landmark, href: "/accounting/bank-reconciliation", appId: "bank_reconciliation" },
    { type: "link", label: "Journal Entries", icon: BookOpen, href: "/accounting/journal-entries" },
    { type: "link", label: "Journal Items", icon: Rows3, href: "/accounting/journal-items" },
    { type: "link", label: "Budgets", icon: Target, href: "/accounting/budgets", appId: "budgets" },
    {
      type: "group",
      label: "Reporting",
      icon: BarChart3,
      children: [
        { type: "leaf", label: "Balance Sheet",   href: "/accounting/reports",                  appId: "accounts" },
        { type: "leaf", label: "Profit & Loss",   href: "/accounting/reports?tab=pl",           appId: "accounts" },
        { type: "leaf", label: "Cash Flow",       href: "/accounting/reports/cash-flow",        appId: "accounts" },
        { type: "leaf", label: "Trial Balance",   href: "/accounting/reports/trial-balance",    appId: "accounts" },
        { type: "leaf", label: "General Ledger",  href: "/accounting/general-ledger",           appId: "accounts" },
        { type: "leaf", label: "Partner Ledger",  href: "/accounting/reports/partner-ledger",   appId: "accounts" },
        { type: "leaf", label: "Aged Receivable", href: "/accounting/reports/aged-receivable",  appId: "accounts" },
        { type: "leaf", label: "Aged Payable",    href: "/accounting/reports/aged-payable",     appId: "accounts" },
        { type: "leaf", label: "Budget vs Actual", href: "/accounting/reports/budget-vs-actual", appId: "budgets" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      children: [
        { type: "leaf", label: "Chart of Accounts", href: "/accounting/chart-of-accounts", appId: "accounts" },
        { type: "leaf", label: "Journals", href: "/accounting/journals", appId: "journals" },
        { type: "leaf", label: "Taxes", href: "/accounting/taxes", appId: "taxes" },
        { type: "leaf", label: "Tax Groups", href: "/accounting/tax-groups", appId: "taxes" },
      ],
    },
  ],
};

// ── Partners ──────────────────────────────────────────────────────────────────

export const PARTNERS_NAV: AppSidebarConfig = {
  appId: "partners",
  appName: "Partners",
  appSubtitle: "Contacts & Companies",
  appIcon: Users2,
  cta: { label: "New Partner", href: "/partners/new" },
  defaultOpen: [],
  nav: [
    // The mirror of the Configuration case below: these three read the `partners`
    // app, so a tags-only role must not see them either. Stated rather than
    // inherited, so both halves of the sidebar name the app they depend on.
    { type: "link", label: "All Partners", icon: Users2,      href: "/partners", appId: "partners", requiredPermissions: ["read"] },
    { type: "link", label: "Customers",    icon: TrendingUp,  href: "/partners?role=customer", appId: "partners", requiredPermissions: ["read"] },
    { type: "link", label: "Vendors",      icon: TrendingDown, href: "/partners?role=vendor", appId: "partners", requiredPermissions: ["read"] },
    // Tags are governed by the `partner_tags` app, not `partners`. Without an
    // appId override the group inherits the sidebar's `partners`, so a Contact
    // Admin with no tag role saw a Configuration menu whose only screen 403s
    // (NAP-194).
    //
    // The leaf's gate is what hides the menu today — a group with no visible
    // descendant is dropped. The group carries the same gate so that stays true
    // of a second leaf added later without one; it is deliberately redundant,
    // not load-bearing.
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "partner_tags",
      requiredPermissions: ["read"],
      children: [
        {
          type: "leaf",
          label: "Tags",
          href: "/partners/config/tags",
          appId: "partner_tags",
          requiredPermissions: ["read"],
        },
      ],
    },
  ],
};

// ── Consultant Management ────────────────────────────────────────────────────

export const CONSULTANT_MANAGEMENT_NAV: AppSidebarConfig = {
  appId: "consultant_management",
  appName: "Consultants",
  appSubtitle: "Consultant Management",
  appIcon: Briefcase,
  cta: { label: "New Consultant", href: "/consultant-management/new" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "All Consultants", icon: Briefcase, href: "/consultant-management" },
    { type: "link", label: "Org Chart", icon: Network, href: "/consultant-management/org-chart" },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "consultant_tags",
      children: [
        { type: "leaf", label: "Tags", href: "/consultant-management/config/tags" },
      ],
    },
  ],
};

// ── Calendar ──────────────────────────────────────────────────────────────────

export const CALENDAR_NAV: AppSidebarConfig = {
  appId: "calendar",
  appName: "Calendar",
  appSubtitle: "Events & Scheduling",
  appIcon: CalendarClock,
  cta: { label: "New Event", href: "/calendar" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Calendar", icon: CalendarClock, href: "/calendar" },
  ],
};

// ── Synapse ───────────────────────────────────────────────────────────────────

export const SYNAPSE_NAV: AppSidebarConfig = {
  appId: "synapse",
  appName: "Synapse",
  appSubtitle: "Team Messaging",
  appIcon: MessageSquare,
  cta: { label: "New Channel", href: "/synapse/channels?new=1" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Inbox",           icon: Inbox,         href: "/synapse",          badgeKey: "synapse:inbox" },
    { type: "link", label: "Direct Messages", icon: MessageCircle, href: "/synapse/dms",      badgeKey: "synapse:dms" },
    { type: "link", label: "Channels",        icon: Hash,          href: "/synapse/channels", badgeKey: "synapse:channels" },
    { type: "link", label: "Search",          icon: TextSearch,    href: "/synapse/search" },
    { type: "link", label: "Drafts",          icon: PencilLine,    href: "/synapse/drafts" },
    { type: "link", label: "Preferences",     icon: SlidersHorizontal, href: "/synapse/preferences" },
  ],
};

// ── Support ───────────────────────────────────────────────────────────────────

export const SUPPORT_NAV: AppSidebarConfig = {
  appId: "support",
  appName: "Support",
  appSubtitle: "Help & Tickets",
  appIcon: LifeBuoy,
  nav: [
    { type: "link", label: "My Tickets", icon: LifeBuoy, href: "/support/tickets" },
  ],
};

// ── Procedures ───────────────────────────────────────────────────────────────

export const SOP_TRACKER_NAV: AppSidebarConfig = {
  appId: "sop-tracker",
  appName: "Procedures",
  appSubtitle: "Standard Operating Procedures",
  appIcon: ClipboardList,
  cta: { label: "New SOP", href: "/sop-tracker/documents/new", appId: "sop_tracker" },
  defaultOpen: [],
  // One appId for the whole module — the four sub-apps collapsed into
  // `sop_tracker`. Entries with no `requiredPermissions` show for anyone
  // holding a SOP group at all, which is what keeps the two scoped reader
  // roles (external reviewers, internal-procedure readers) able to reach the
  // boards and their own readings. Everything narrower names its verb.
  nav: [
    {
      // The two boards split the corpus by DocumentType.is_internal: Operating
      // Procedures asks the API for is_internal=false, Business Procedures for
      // true. So each scoped reader has exactly one board that can ever return
      // rows, and being shown the other one is a trap — it renders an empty
      // list with no explanation, which reads as "I cannot see my documents".
      // Naming the read verbs here means a reader only ever sees their board.
      type: "link",
      label: "Operating Procedures",
      icon: FileText,
      href: "/sop-tracker/documents",
      appId: "sop_tracker",
      requiredPermissions: ["read", "read_external"],
    },
    {
      type: "link",
      label: "Business Procedures",
      icon: BookMarked,
      href: "/sop-tracker/business-procedures",
      appId: "sop_tracker",
      requiredPermissions: ["read", "read_internal_only"],
    },
    {
      type: "link",
      label: "My Readings",
      icon: BookOpen,
      href: "/sop-tracker/readings",
      appId: "sop_tracker",
    },
    {
      type: "link",
      label: "User Guide",
      icon: HelpCircle,
      href: "/sop-tracker/user-guide",
      appId: "sop_tracker",
      // No requiredPermissions — visible to anyone holding any sop_tracker
      // group, matching "My Readings".
    },
    {
      // Administration, not an everyday surface: Odoo's SOP User cannot manage
      // reading groups either.
      type: "link",
      label: "Reading Groups",
      icon: Users2,
      href: "/sop-tracker/reading-groups",
      appId: "sop_tracker",
      requiredPermissions: ["manage_readings"],
    },
    {
      // Scoped readers have no broad `read`, so reports stay out of their nav.
      type: "link",
      label: "Reports",
      icon: BarChart3,
      href: "/sop-tracker/reports",
      appId: "sop_tracker",
      requiredPermissions: ["read"],
    },
    {
      // `configure` is held by Document Admin directly AND by the SOP
      // Configuration Admin add-on, so an SOP administrator sees this without
      // anyone remembering to grant a second group. That was the original bug.
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "sop_tracker",
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Document Types", href: "/sop-tracker/config/document-types" },
        { type: "leaf", label: "Word Exceptions", href: "/sop-tracker/config/word-exceptions" },
      ],
    },
  ],
};

// ── Inventory ─────────────────────────────────────────────────────────────────

// Inventory hosts the product catalogue (CRUD-only) as a dashboard tab; the
// /products/* CRUD routes render under this shell. So this one sidebar spans
// TWO backend apps — `inventory` for the stock screens, `products` for the
// catalogue and UoM — and every entry below gates on whichever app actually
// owns its pages. Getting that wrong is what the cross-app note further down
// is about.
export const INVENTORY_NAV: AppSidebarConfig = {
  appId: "inventory",
  appName: "Inventory",
  appSubtitle: "Stock & Products",
  appIcon: Boxes,
  // No sidebar CTA — product creation is a modal launched from the Products
  // list ("New Product" button there). /products/new stays as a deep-link page.
  // ── Five top-level tabs, aligned to Odoo's `stock` menu ─────────────────────
  //
  // Overview · Products · Operations · Reporting · Configuration — the same
  // headings Odoo's stock module uses, verified against
  // `_odoo-modules/stock/views/*.xml`. Configuration is flat: the Warehouse
  // Management group inside it was removed in NAP-217, because once Inventory
  // Settings moved out it wrapped a single list and nothing else.
  //
  // **The cross-app rule, which is the whole difficulty here.** These screens
  // span two backend apps: UoM and product categories are `products`,
  // everything else is `inventory`. A group carries `appId`/
  // `requiredPermissions` ONLY when every descendant belongs to that app.
  // Where a group is mixed it stays ungated and each leaf declares its own, or
  // you recreate the D-11/D-12 trap in
  // `backend/app/api/v1/inventory/permissions.py` — a user sees a list, then
  // 403s on the thing that populates it. AppSidebar drops a group whose
  // descendants all resolve hidden, so nobody sees an empty heading.
  //
  // **Deliberate divergence from Odoo:** Odoo keeps Product Categories and UoM
  // under Configuration. We hoist everything product-shaped under `Products`
  // instead, because burying it under Configuration put it behind the
  // `inventory`+`configure` gate and hid it from product managers who have no
  // inventory rights at all. Moving UoM up with it is what leaves
  // `Configuration` purely `inventory`, so it can carry one group-level gate.
  nav: [
    // The shell's landing page, gated on `inventory` not `products` — an
    // operator with no catalogue rights still needs a way in. The page itself
    // hides the Products tab for them (NAP-136).
    { type: "link", label: "Overview", icon: Boxes, href: "/inventory", appId: "inventory", requiredPermissions: ["read"] },
    {
      // MIXED — Valuation Accounts is `inventory`, the rest is `products`.
      // Ungated on purpose; every leaf gates itself. See the cross-app rule.
      type: "group",
      label: "Products",
      icon: Package,
      children: [
        // The catalogue list is a tab on the /inventory dashboard, not its own
        // route — the query param is load-bearing, isLinkActive matches on it.
        { type: "leaf", label: "Products", href: "/inventory?tab=products", appId: "products" },
        {
          type: "leaf",
          label: "Product Categories",
          href: "/products/config/categories",
          appId: "products",
          requiredPermissions: ["create", "update", "delete"],
        },
        // Unit Categories and Units of Measure are cards on
        // Configuration → Warehouse Management → UoM (NAP-216), together with
        // the switch that decides whether either of them does anything. That
        // switch used to live on a third screen two groups away, so somebody
        // turning UoM on had no way to see where they had turned it on for.
        // Their routes are unchanged and every old link still lands.
        // Valuation Accounts is hidden (`SHOW_VALUATION_ACCOUNTS`). The same
        // five accounts are set on the product category, where the decision
        // belongs and where they fill themselves from the chart — a second
        // place to set them is a second place for them to disagree. Spread
        // rather than a guard inside the array so the leaf is absent, not
        // present-and-false: `isLinkActive` walks these entries, and a
        // `false` in the list is a crash waiting for the next reader.
        ...(SHOW_VALUATION_ACCOUNTS
          ? [
              {
                type: "leaf" as const,
                label: "Valuation Accounts",
                href: "/inventory/config/valuation",
                appId: "inventory",
                requiredPermissions: ["read"],
              },
            ]
          : []),
        // NAP-158 (Reordering Rules) belongs in this group when it is unparked.
        // Omitted rather than stubbed: a leaf pointing at a route that does not
        // exist is a 404 with a nav entry in front of it.
      ],
    },
    {
      // Uniformly `inventory` read, so it can carry a group-level gate: an
      // operator with no product rights can still run the warehouse.
      type: "group",
      label: "Operations",
      icon: Truck,
      appId: "inventory",
      requiredPermissions: ["read"],
      children: [
        { type: "leaf", label: "Receipts", href: "/inventory/receipts" },
        { type: "leaf", label: "Deliveries", href: "/inventory/deliveries" },
        // Internal Transfers is off the sidebar (NAP-214). Relocating stock
        // between our own shelves is what Physical Inventory's Relocate
        // already does, and two screens that both move a quant from A to B is
        // the pair nobody can choose between.
        //
        // The board, its routes and the two-step transit machinery are all
        // untouched — a transfer raised elsewhere still opens, and every
        // existing link still lands. Only the way in is gone.
        // "Physical Inventory", not Odoo's "Inventory Adjustments": what the
        // screen shows is the count of what is physically on each shelf, and
        // adjusting is one thing you can do from it rather than its purpose.
        // The route already said so.
        { type: "leaf", label: "Physical Inventory", href: "/inventory/physical-inventory" },
        // Stock Counts is hidden (`SHOW_STOCK_COUNTS`). Physical Inventory
        // already corrects a line at a time, and two screens that both "fix
        // the number" is the pair nobody can choose between.
        ...(SHOW_STOCK_COUNTS
          ? [
              {
                type: "leaf" as const,
                label: "Stock Counts",
                href: "/inventory/counts",
              },
            ]
          : []),
        // Flag-only: what has dropped below its minimum (NAP-158). A read, so
        // it sits with the operations an operator acts on rather than under
        // Configuration — setting a minimum needs `configure`, seeing what ran
        // out does not.
        { type: "leaf", label: "Reordering Rules", href: "/inventory/reorder-rules" },
        // Batch and serial traceability (NAP-186). A read for anyone who can
        // see stock — an operator picking goods has to know which batch is
        // which, and which are close to expiry.
        { type: "leaf", label: "Batches & Serials", href: "/inventory/lots" },
      ],
    },
    {
      // One door rather than three leaves (NAP-214). Valuation, Reconciliation
      // and Product Moves are cards on /inventory/reports now, the same shape
      // as the SOP module's Reports page — a person who has learned one has
      // learned both. Their routes are unchanged, so old links still land.
      //
      // Reads, not configuration — anyone who can read stock can read what it
      // is worth (NAP-140). NAP-136 pinned "every /inventory GET needs only
      // `read`" with two tests in test_inventory_rbac_matrix.py, so this must
      // never inherit `configure`.
      type: "link",
      label: "Reporting",
      icon: BarChart3,
      href: "/inventory/reports",
      appId: "inventory",
      requiredPermissions: ["read"],
    },
    {
      // Now purely `inventory`, so one group-level gate covers it. Do not add
      // anything `products`-owned here without removing that gate.
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "inventory",
      requiredPermissions: ["configure"],
      // Flat (NAP-217). Configuration used to wrap a single "Warehouse
      // Management" group, and once Inventory Settings went there was nothing
      // else inside it — a level that existed only to be opened before the
      // real list appeared. Its four leaves sit here directly now.
      children: [
        { type: "leaf", label: "Warehouses", href: "/inventory/config/warehouses" },
        {
          type: "leaf",
          label: "Shelves",
          href: "/inventory/config/locations",
          // Follows the storage-location toggle (NAP-155). Visibility only —
          // /inventory/locations* still enforces `configure` whatever the flag
          // says, so this hides a screen, it does not protect one.
          featureFlag: "storage_locations",
          featureFlagApp: "inventory",
        },
        { type: "leaf", label: "Operation Types", href: "/inventory/config/operation-types" },
        // One door to both unit screens and the switch that governs them.
        // No `featureFlag`: this is where the flag is TURNED ON, so hiding it
        // while off would make it unreachable forever.
        { type: "leaf", label: "UoM", href: "/inventory/config/uom" },
      ],
    },
    {
      // Last, and outside Configuration on purpose: the guide is for the
      // operator who cannot open Configuration at all. Same shape as the SOP
      // Tracker's, and no requiredPermissions for the same reason — reading it
      // is open to anyone holding any inventory group, while uploading a new
      // one is gated on `configure` by the page itself and by the endpoint.
      type: "link",
      label: "User Guide",
      icon: HelpCircle,
      href: "/inventory/user-guide",
      appId: "inventory",
    },
  ],
};

// ── Sales ─────────────────────────────────────────────────────────────────────

export const SALES_NAV: AppSidebarConfig = {
  appId: "sales",
  appName: "Sales",
  appSubtitle: "Order Management",
  appIcon: ShoppingCart,
  cta: { label: "New Quotation", href: "/sales/new" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Quotations", icon: FileText,     href: "/sales/quotations" },
    { type: "link", label: "Orders",     icon: ShoppingCart, href: "/sales/orders" },
    { type: "link", label: "Cancelled",  icon: Archive,      href: "/sales/cancelled" },
    // Lost Reasons and Tags are Sales-owned tables (quotations and opportunities
    // pick from one list), but their pages are reached from CRM → Configuration,
    // which re-exports them: the Sales sidebar stays Quotations / Orders /
    // Cancelled (Nii, 2026-10-13). The pages keep their /sales/config addresses.
  ],
};

// ── Purchasing ────────────────────────────────────────────────────────────────

export const PURCHASE_NAV: AppSidebarConfig = {
  appId: "purchase",
  appName: "Purchase",
  appSubtitle: "Vendor Orders",
  appIcon: Package,
  cta: { label: "New RFQ", href: "/purchase/new" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Request for Quotation", icon: ShoppingCart, href: "/purchase/rfq" },
    { type: "link", label: "Purchase Orders", icon: FileText, href: "/purchase/orders" },
    { type: "link", label: "Cancelled", icon: XCircle, href: "/purchase/cancelled" },
  ]
};


// ── Supply Ordering ───────────────────────────────────────────────────────────

export const SUPPLY_ORDERING_NAV: AppSidebarConfig = {
  appId: "supply_ordering",
  appName: "Supply Ordering",
  appSubtitle: "Supply & Animal Ordering",
  appIcon: ShoppingBasket,
  cta: { label: "New Request", href: "/supply/requests/new" },
  defaultOpen: [],
  // Odoo's two menus, by Odoo's names (Nii, 2026-10-08). Each opens on its
  // board with a List toggle, as each Odoo menu opened on its kanban — so a
  // separate "Item Requests" entry would only be Supply Ordering with its
  // list showing. "Animal Ordering" is Odoo's animal orders, raised and worked
  // here again (2026-10-11), on a board with Odoo's seven status columns.
  // "Mine" and "Archived" are filters on the Supply Ordering page. Study
  // Expenses has no entry: Odoo kept those figures inside the study form's
  // Accounting tab, so they belong on the study page once Projects is in
  // scope (/supply/studies still works).
  nav: [
    { type: "link", label: "Supply Ordering", icon: LayoutDashboard, href: "/supply/requests?view=board" },
    { type: "link", label: "Animal Ordering", icon: Rabbit,          href: "/supply/animal-orders" },
    // The module's PDF guide, opened in place — the platform's one-guide-per-app
    // pattern (see /inventory/user-guide). Anyone in the app can read it.
    { type: "link", label: "User Guide",      icon: HelpCircle,      href: "/supply/user-guide" },
  ],
};

// ── Maintenance ───────────────────────────────────────────────────────────────

export const MAINTENANCE_NAV: AppSidebarConfig = {
  appId: "maintenance",
  appName: "Maintenance",
  appSubtitle: "Equipment & Requests",
  appIcon: Wrench,
  cta: { label: "New Request", href: "/maintenance/requests/new", appId: "maintenance" },
  defaultOpen: [],
  nav: [
    {
      type: "link",
      label: "Dashboard",
      icon: LayoutDashboard,
      href: "/maintenance",
      appId: "maintenance",
    },
    {
      type: "link",
      label: "Requests",
      icon: ClipboardList,
      href: "/maintenance/requests",
      appId: "maintenance",
    },
    {
      type: "link",
      label: "Equipment",
      icon: Package,
      href: "/maintenance/equipment",
      appId: "maintenance",
    },
    {
      type: "link",
      label: "Reports",
      icon: BarChart3,
      href: "/maintenance/reports",
      appId: "maintenance",
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "maintenance",
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Categories", href: "/maintenance/settings/categories" },
        { type: "leaf", label: "Teams", href: "/maintenance/settings/teams" },
        { type: "leaf", label: "Stages", href: "/maintenance/settings/stages" },
        { type: "leaf", label: "Notification Settings", href: "/maintenance/settings/notifications" },
      ],
    },
  ],
};

// ── Facility ──────────────────────────────────────────────────────────────────

export const FACILITY_NAV: AppSidebarConfig = {
  appId: "facility",
  appName: "Facility",
  appSubtitle: "Rooms & Reservations",
  appIcon: CalendarDays,
  // New Planning (Alf, 2026-12-01): a study is planned first; its reservation is made for it.
  cta: { label: "New Planning", href: "/facility/planning/new", appId: "facility" },
  defaultOpen: [],
  nav: [
    {
      type: "link",
      label: "Reservations",
      icon: Building2,
      href: "/facility/reservations",
      appId: "facility",
    },
    {
      type: "link",
      label: "Room Availability",
      icon: CalendarClock,
      href: "/facility/availability",
      appId: "facility",
    },
    {
      type: "link",
      label: "Scheduled",
      icon: Users,
      href: "/facility/scheduler",
      appId: "facility",
    },
    {
      type: "link",
      label: "My Tasks",
      icon: ClipboardList,
      href: "/facility/my-tasks",
      appId: "facility",
    },
    {
      type: "link",
      label: "Workload",
      icon: Gauge,
      href: "/facility/workload",
      appId: "facility",
    },
    {
      type: "link",
      label: "Facility Work",
      icon: SprayCan,
      href: "/facility/work",
      appId: "facility",
    },
    {
      // Top-level, not a Reports leaf: this is a live wall-display view (the
      // legacy Events Dashboard), not a historical report — a coordinator
      // opens it on a spare monitor and leaves it running.
      type: "link",
      label: "Today's Activity",
      icon: LayoutDashboard,
      href: "/facility/dashboard",
      appId: "facility",
    },
    {
      // Top-level rather than a Configuration leaf: ERP-530 requires a
      // read-only floor plan for non-Facility-Manager roles (and the backend
      // gates `GET /floors/{id}/layout` on `read` precisely for that), while
      // the Configuration group below is hidden from anyone without
      // `manage_config` — which is exactly who the read-only mode is for.
      type: "link",
      label: "Floor Plan",
      icon: Network,
      href: "/facility/floor-plan",
      appId: "facility",
    },
    {
      type: "link",
      label: "Over-Scheduling Alerts",
      icon: AlertTriangle,
      href: "/facility/alerts",
      appId: "facility",
    },
    {
      type: "group",
      label: "Reports",
      icon: BarChart3,
      appId: "facility",
      children: [
        { type: "leaf", label: "Activity Analytics", href: "/facility/reports/activity-analytics" },
        { type: "leaf", label: "Check-In Detail", href: "/facility/reports/check-in" },
        { type: "leaf", label: "Check-Out Detail", href: "/facility/reports/check-out" },
        { type: "leaf", label: "Room Reservation Detail", href: "/facility/reports/room-detail" },
        { type: "leaf", label: "Room Usage", href: "/facility/reports/room-usage" },
        { type: "leaf", label: "Facility Schedule", href: "/facility/reports/facility-schedule" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "facility",
      requiredPermissions: ["manage_config"],
      children: [
        { type: "leaf", label: "Floors", href: "/facility/config/floors" },
        { type: "leaf", label: "Room Types", href: "/facility/config/room-types" },
        { type: "leaf", label: "Amenities", href: "/facility/config/amenities" },
        { type: "leaf", label: "Services", href: "/facility/config/services" },
        { type: "leaf", label: "Task Types", href: "/facility/config/task-types" },
        { type: "leaf", label: "Rooms", href: "/facility/config/rooms" },
        { type: "leaf", label: "Procedure Library", href: "/facility/config/procedure-library" },
        { type: "leaf", label: "Kinds of Work", href: "/facility/config/work-kinds" },
        { type: "leaf", label: "Holidays", href: "/facility/config/holidays" },
        { type: "leaf", label: "Room Rules", href: "/facility/config/room-rules" },
        { type: "leaf", label: "Room Screens", href: "/facility/config/room-screens" },
        { type: "leaf", label: "Staff Availability", href: "/facility/config/staff-availability" },
        { type: "leaf", label: "Planner Settings", href: "/facility/config/planner-settings" },
      ],
    },
    // The module's PDF guide (the platform's one-guide-per-app pattern, as
    // /supply/user-guide). Anyone in the app can read it.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/facility/user-guide", appId: "facility" },
  ],
};


// ── Test Management ──────────────────────────────────────────────────────────

export const TEST_MANAGEMENT_NAV: AppSidebarConfig = {
  appId: "test-management",
  appName: "Test System Management",
  appSubtitle: "Colony & Health Records",
  appIcon: Microscope,
  cta: { label: "New Test System", href: "/tests/test-systems/new", appId: "test_management" },
  defaultOpen: ["Colony"],
  nav: [
    { type: "link", label: "Overview", icon: LayoutDashboard, href: "/tests", appId: "test_management", requiredPermissions: ["read"] },
    // Flat, not a "Colony" group: two entries do not need a folder, and the
    // list is where the staff start their day (Nii, 2026-10-06).
    // Due dates are a section of the Overview, not an entry here.
    { type: "link", label: "Test Systems", icon: Rabbit, href: "/tests/test-systems", appId: "test_management", requiredPermissions: ["read"] },
    {
      // Bulk weight entry lives beside the colony rather than under
      // Configuration: it is day-to-day work for the technicians who weigh the
      // animals, and a setting nobody finds stays at whatever it shipped as.
      type: "link",
      label: "Import Weights",
      icon: Upload,
      href: "/tests/import",
      appId: "test_management",
      requiredPermissions: ["import_weights"],
    },
    // One Reports page of cards, each report on its own page: the ten record
    // reports the users listed, the colony census, and Odoo's two group
    // reports (Due Dates, Pain Category) for their groups only. Those were a
    // sidebar entry each until Nii found them crowding the menu (2026-10-12).
    {
      type: "link",
      label: "Reports",
      icon: BarChart3,
      href: "/tests/reports",
      appId: "test_management",
      requiredPermissions: ["read"],
    },
    {
      // One page of cards, not a group of six leaves: Odoo had no screens for
      // these at all, and six entries for six short lists made the module
      // look bigger than it is.
      type: "link",
      label: "Configuration",
      icon: Settings,
      href: "/tests/config",
      appId: "test_management",
      requiredPermissions: ["configure"],
    },
    {
      type: "link",
      label: "User Guide",
      icon: HelpCircle,
      href: "/tests/user-guide",
      appId: "test_management",
      // No requiredPermissions — anyone holding any test_management group
      // can read how the module works.
    },
  ],
};

// ── QADM (Quality Assurance / Document Management) ──────────────────────────
//
// Phase 1 shipped Audits + Findings. Phase 3 adds Document Format (was
// labeled "Report Production" — the legacy name is ``study.document.format``,
// so the UI now matches it) — the DM/QA/SD-owned per-study document tracker —
// plus its own format-type/checklist-template catalog, gated behind
// `configure` the same way Test Management's config group is. Phase 4 adds
// CAPA, reachable both as its own top-level register and via a finding's
// "Convert to CAPA" action. Phase 5 adds Deviations/NCRs (one register, a
// `record_type` filter distinguishes them), with the same "Convert to CAPA"
// action on its own detail page. Phase 6 adds the Quality Dashboard — a
// server-aggregated `GET /qadm/dashboard` landing page (KPI tiles + due-soon
// lists) — plus a "Print" PDF on each of Audit/CAPA/Deviation/Document
// Format's own detail pages. Findings are reached via an audit's own detail
// page (no standalone register yet).
export const QADM_NAV: AppSidebarConfig = {
  appId: "qadm",
  appName: "QADM",
  appSubtitle: "Quality Assurance",
  appIcon: ShieldCheck,
  cta: { label: "New Audit", href: "/qadm/audits/new", appId: "qadm" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Dashboard", icon: LayoutDashboard, href: "/qadm", appId: "qadm" },
    { type: "link", label: "Audits", icon: ClipboardList, href: "/qadm/audits", appId: "qadm" },
    {
      type: "link",
      label: "Document Formats",
      icon: FileText,
      href: "/qadm/document-formats",
      appId: "qadm",
    },
    { type: "link", label: "CAPA", icon: Wrench, href: "/qadm/capas", appId: "qadm" },
    {
      type: "link",
      label: "Deviations",
      icon: AlertTriangle,
      href: "/qadm/deviations",
      appId: "qadm",
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "qadm",
      requiredPermissions: ["configure"],
      children: [
        {
          type: "leaf",
          label: "Audit Types",
          href: "/qadm/audits/audit-types",
        },
        {
          type: "leaf",
          label: "In-Life Audit Types",
          href: "/qadm/audits/in-life-audit-types",
        },
        {
          type: "leaf",
          label: "Document Format Types",
          href: "/qadm/document-formats/format-types",
        },
      ],
    },
    // The module's PDF guide (the platform's one-guide-per-app pattern, as
    // /supply/user-guide). Anyone in the app can read it.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/qadm/user-guide", appId: "qadm" },
  ],
};

// Deviation Tracker — standalone GLP deviation/CAPA module (EPIC ERP-600).
// Backend module served at /deviation_tracker. Deliberately separate from
// qadm's own (also-named) Deviation/NCR + CAPA system above — see
// docs/JIRA_DEVIATION_TRACKER_SPRINTS.md's "Relationship to qadm" section.
export const DEVIATION_TRACKER_NAV: AppSidebarConfig = {
  appId: "deviation_tracker",
  appName: "Deviation Tracker",
  appSubtitle: "GLP Deviations & CAPA",
  appIcon: ShieldAlert,
  cta: { label: "New Deviation", href: "/deviation_tracker/deviations/new", appId: "deviation_tracker" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Dashboard", icon: LayoutDashboard, href: "/deviation_tracker", appId: "deviation_tracker" },
    { type: "link", label: "Deviations", icon: AlertTriangle, href: "/deviation_tracker/deviations", appId: "deviation_tracker" },
    { type: "link", label: "CAPAs", icon: Wrench, href: "/deviation_tracker/capas", appId: "deviation_tracker" },
    { type: "link", label: "Analytics", icon: BarChart4, href: "/deviation_tracker/analytics", appId: "deviation_tracker" },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "deviation_tracker",
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Categories", href: "/deviation_tracker/configuration/categories" },
        { type: "leaf", label: "GLP Subsections", href: "/deviation_tracker/configuration/glp-subsections" },
      ],
    },
    // The module's PDF guide (the platform's one-guide-per-app pattern, as
    // /supply/user-guide). Anyone in the app can read it.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/deviation_tracker/user-guide", appId: "deviation_tracker" },
  ],
};

// `appId` is the BACKEND app_name, with underscores — not the route slug.
// SUBSTANCE_NAV above uses its hyphenated slug, and that is exactly why its
// Configuration group is unreachable for non-admins: `requiredPermissions` is
// resolved against the app the user holds groups on.
export const ENVIRONMENTAL_NAV: AppSidebarConfig = {
  appId: "environmental",
  appName: "Environmental",
  appSubtitle: "Room Monitoring & Alarms",
  appIcon: Thermometer,
  cta: { label: "Monitoring", href: "/environmental/monitoring", appId: "environmental" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Dashboard", icon: LayoutDashboard, href: "/environmental", appId: "environmental" },
    { type: "link", label: "Monitoring", icon: Activity, href: "/environmental/monitoring", appId: "environmental" },
    { type: "link", label: "Devices", icon: Radio, href: "/environmental/devices", appId: "environmental" },
    { type: "link", label: "Alarms", icon: BellRing, href: "/environmental/alarms", appId: "environmental" },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      appId: "environmental",
      // Not `configure`: editing the alarm limits is its own verb, because the
      // legacy ACL let every internal user silence them.
      requiredPermissions: ["manage_thresholds"],
      children: [
        { type: "leaf", label: "Thresholds", href: "/environmental/configuration/thresholds" },
      ],
    },
    // The module's PDF guide (the platform's one-guide-per-app pattern, as
    // /supply/user-guide). Anyone in the app can read it.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/environmental/user-guide", appId: "environmental" },
  ],
};

export const AI_ASSISTANT_NAV: AppSidebarConfig = {
  appId: "ai_assistant",
  appName: "AI Assistant",
  appSubtitle: "Ask About Your Data",
  appIcon: Sparkles,
  cta: { label: "New Conversation", href: "/ai-assistant?new=1", appId: "ai_assistant" },
  defaultOpen: [],
  nav: [
    { type: "link", label: "Conversations", icon: Sparkles, href: "/ai-assistant", appId: "ai_assistant" },
    // Admin-only: company-wide turns/tokens/tool-calls (incl. denials).
    { type: "link", label: "Usage", icon: BarChart3, href: "/ai-assistant/usage", appId: "ai_assistant", requiredPermissions: ["manage_config"] },
  ],
};

// ── Documents (document_management) ──────────────────────────────────────────
// Backend module served at /document_management: the Word templates and the
// documents exported from them. Opened from the launcher's "Documents" card; the export
// buttons live here rather than on the study or deviation pages, which this
// module does not change.

export const DOCUMENT_MANAGEMENT_NAV: AppSidebarConfig = {
  appId: "document_management",
  appName: "Documents",
  appSubtitle: "Word Exports",
  appIcon: FileText,
  defaultOpen: [],
  nav: [
    { type: "link", label: "Templates", icon: Upload,     href: "/documents/templates" },
    { type: "link", label: "Exports",   icon: FileOutput, href: "/documents/exports" },
    // The module's PDF guide, opened in place (the platform's one-guide-per-app
    // pattern, as /supply/user-guide). Anyone in the app can read it.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/documents/user-guide" },
  ],
};

// ── Document Library ──────────────────────────────────────────────────────────
// Folders, versioned documents and the files linked to records
// (backend app `document_library`). What a user can do inside a folder is the
// folder's own access, so every entry here only needs `read`; Tags is the
// library-wide configuration.
export const DOCUMENT_LIBRARY_NAV: AppSidebarConfig = {
  appId: "document_library",
  appName: "Document Library",
  appSubtitle: "Folders & Versions",
  appIcon: FolderOpen,
  defaultOpen: [],
  nav: [
    { type: "link", label: "Library", icon: FolderOpen, href: "/document-library" },
    { type: "link", label: "Trash", icon: Trash2, href: "/document-library/trash" },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure", "manage_retention"],
      children: [
        { type: "leaf", label: "Tags", href: "/document-library/tags", requiredPermissions: ["configure"] },
        { type: "leaf", label: "Retention", href: "/document-library/settings" },
      ],
    },
    // The module's PDF guide, opened in place (the platform's one-guide-per-app
    // pattern, as /hr/user-guide). Anyone in the library can read it.
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/document-library/user-guide" },
  ],
};

// ── Lookup map (keyed by appId) ───────────────────────────────────────────────

// ── CRM ───────────────────────────────────────────────────────────────────────
// Odoo's CRM → Sales tab, as the sales team see it today (decision N7): My
// Pipeline is CRM's own board; My Quotations reuses the Sales screen rather
// than copying it, so that entry shows only to users who hold Sales read.
// Odoo's Customers entry is deliberately not here: customers are added and
// kept in Contacts, which is what that app is for (CRM QA round 2). Lost
// Reasons and Tags are owned by `sales` (one list for quotations and
// opportunities), so their entries need Sales configure.
export const CRM_NAV: AppSidebarConfig = {
  appId: "crm",
  appName: "CRM",
  appSubtitle: "Sales pipeline",
  appIcon: Target,
  cta: { label: "New Opportunity", href: "/crm/opportunities/new" },
  defaultOpen: ["Sales"],
  nav: [
    { type: "link", label: "Dashboard", icon: LayoutDashboard, href: "/crm/dashboard" },
    {
      type: "group",
      label: "Sales",
      icon: Handshake,
      children: [
        { type: "leaf", label: "My Pipeline",   href: "/crm/opportunities" },
        { type: "leaf", label: "My Activities", href: "/crm/activities" },
        { type: "leaf", label: "My Quotations", href: "/crm/quotations", appId: "sales", requiredPermissions: ["read"] },
        { type: "leaf", label: "Teams",         href: "/crm/teams" },
      ],
    },
    { type: "link", label: "Reports", icon: BarChart3, href: "/crm/reports" },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Stages",       href: "/crm/config/stages" },
        { type: "leaf", label: "Targets",      href: "/crm/config/targets" },
        { type: "leaf", label: "Lost Reasons", href: "/crm/config/lost-reasons", appId: "sales", requiredPermissions: ["configure"] },
        { type: "leaf", label: "Tags",         href: "/crm/config/tags", appId: "sales", requiredPermissions: ["configure"] },
      ],
    },
    { type: "link", label: "User Guide", icon: HelpCircle, href: "/crm/user-guide" },
  ],
};

// ── School ────────────────────────────────────────────────────────────────────
// Kamilora Phase 2. People (students, guardians, teachers) and classes are the
// daily screens; the year, the grade levels and the curriculum are set up once
// a year by whoever holds `configure`.
export const SCHOOL_NAV: AppSidebarConfig = {
  appId: "school",
  appName: "School",
  appSubtitle: "Students & classes",
  appIcon: GraduationCap,
  cta: { label: "New Student", href: "/school/students/new" },
  defaultOpen: ["People", "Teaching"],
  nav: [
    { type: "link", label: "Dashboard", icon: LayoutDashboard, href: "/school" },
    {
      type: "group",
      label: "People",
      icon: UsersRound,
      children: [
        { type: "leaf", label: "Students",  href: "/school/students" },
        { type: "leaf", label: "Guardians", href: "/school/guardians" },
        { type: "leaf", label: "Teachers",  href: "/school/teachers" },
      ],
    },
    {
      type: "group",
      label: "Teaching",
      icon: School,
      children: [
        { type: "leaf", label: "Classes",   href: "/school/classes" },
        { type: "leaf", label: "Subjects",  href: "/school/config/subjects" },
        { type: "leaf", label: "Timetable", href: "/school/timetable" },
      ],
    },
    // Admissions (api/v1/admissions, permission app `admissions`): the
    // applications that come in from the website's form or the office, up to
    // the day one becomes a student.
    {
      type: "group",
      label: "Admissions",
      icon: ClipboardList,
      appId: "admissions",
      children: [
        { type: "leaf", label: "Applications", href: "/admissions/applications" },
        { type: "leaf", label: "Application form", href: "/admissions/settings", requiredPermissions: ["configure"] },
      ],
    },
    // The family portal (api/v1/portal, permission app `portal`): who has a
    // portal account, and the school's announcements to families.
    {
      type: "group",
      label: "Portal",
      icon: Megaphone,
      appId: "portal",
      children: [
        { type: "leaf", label: "Accounts", href: "/school/portal/accounts" },
        { type: "leaf", label: "Announcements", href: "/school/portal/announcements" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Academic Years", href: "/school/config/academic-years" },
        { type: "leaf", label: "Grade Levels",   href: "/school/config/grade-levels" },
        { type: "leaf", label: "Periods",        href: "/school/config/periods" },
        { type: "leaf", label: "Closures",       href: "/school/config/closures" },
        { type: "leaf", label: "Rooms",          href: "/school/config/rooms" },
        { type: "leaf", label: "Programmes",     href: "/school/config/programmes" },
        { type: "leaf", label: "School Profile", href: "/school/config/profile" },
        { type: "leaf", label: "Year End",       href: "/school/year-end" },
      ],
    },
  ],
};

// ── Attendance ────────────────────────────────────────────────────────────────
// Kamilora Phase 3. A class's register for a day, taken by its teacher; the
// day's board and the per-class term summary are what the office reads.
export const ATTENDANCE_NAV: AppSidebarConfig = {
  appId: "attendance",
  appName: "Attendance",
  appSubtitle: "Registers",
  appIcon: ClipboardCheck,
  cta: { label: "Take register", href: "/attendance/take" },
  defaultOpen: ["Lessons", "Reports"],
  nav: [
    { type: "link", label: "Today",         icon: CalendarDays,   href: "/attendance" },
    { type: "link", label: "Take register", icon: ClipboardCheck, href: "/attendance/take" },
    { type: "link", label: "Registers",     icon: ClipboardList,  href: "/attendance/registers" },
    // Phase 13: shown when the school takes lesson registers (the mode in
    // Attendance → Settings isn't "Once a day"; `lessons` flag).
    {
      type: "group",
      label: "Lessons",
      icon: Clock,
      children: [
        { type: "leaf", label: "Today's lessons",  href: "/attendance/lessons",          featureFlag: "lessons", featureFlagApp: "attendance" },
        { type: "leaf", label: "Lesson registers", href: "/attendance/lesson-registers", featureFlag: "lessons", featureFlagApp: "attendance" },
      ],
    },
    {
      type: "group",
      label: "Reports",
      icon: BarChart3,
      children: [
        { type: "leaf", label: "Class summary",    href: "/attendance/reports/class" },
        { type: "leaf", label: "Lessons missed",   href: "/attendance/reports/lessons",  featureFlag: "lessons", featureFlagApp: "attendance" },
        { type: "leaf", label: "Unmarked lessons", href: "/attendance/reports/unmarked", featureFlag: "lessons", featureFlagApp: "attendance" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Settings", href: "/attendance/config/settings", requiredPermissions: ["configure"] },
      ],
    },
  ],
};

// ── Exams ─────────────────────────────────────────────────────────────────────
// Kamilora Phase 4. Teachers set assessments and enter scores for their own
// subjects; the results and term reports are where the head teacher publishes.
export const EXAMS_NAV: AppSidebarConfig = {
  appId: "exams",
  appName: "Exams",
  appSubtitle: "Scores & report cards",
  appIcon: FileSpreadsheet,
  cta: { label: "Enter scores", href: "/exams/scores" },
  defaultOpen: ["Configuration"],
  nav: [
    { type: "link", label: "Dashboard",    icon: LayoutDashboard, href: "/exams" },
    { type: "link", label: "Assessments",  icon: ClipboardList,   href: "/exams/assessments" },
    { type: "link", label: "Score sheets", icon: Table2,          href: "/exams/scores" },
    { type: "link", label: "Results",      icon: BarChart3,       href: "/exams/results" },
    { type: "link", label: "Term reports", icon: FileText,        href: "/exams/reports" },
    { type: "link", label: "Exam timetables", icon: CalendarClock, href: "/exams/timetables" },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Settings",         href: "/exams/config/settings" },
        { type: "leaf", label: "Assessment types", href: "/exams/config/assessment-types" },
        { type: "leaf", label: "Grading scales",   href: "/exams/config/grading-scales" },
        { type: "leaf", label: "Comment bank",     href: "/exams/config/comments" },
      ],
    },
  ],
};

// ── Fees ──────────────────────────────────────────────────────────────────────
// Kamilora Phase 5. The bursar records payments and raises extra bills; the
// Fees Manager bills a term, sets discounts and configures items, structures
// and settings. Bills are accounting invoices to the primary guardian.
export const FEES_NAV: AppSidebarConfig = {
  appId: "fees",
  appName: "Fees",
  appSubtitle: "Bills, payments & receipts",
  appIcon: Wallet,
  cta: { label: "Record payment", href: "/fees/payments/new" },
  defaultOpen: ["Reports"],
  nav: [
    { type: "link", label: "Dashboard", icon: LayoutDashboard, href: "/fees" },
    { type: "link", label: "Students",  icon: Users,           href: "/fees/students" },
    { type: "link", label: "Bills",     icon: FileText,        href: "/fees/bills" },
    { type: "link", label: "Receipts",  icon: Receipt,         href: "/fees/receipts" },
    { type: "link", label: "Online payments", icon: Smartphone, href: "/fees/online-payments" },
    { type: "link", label: "Bill a term", icon: Banknote,      href: "/fees/billing", requiredPermissions: ["bill"] },
    {
      type: "group",
      label: "Reports",
      icon: BarChart3,
      children: [
        { type: "leaf", label: "Outstanding fees", href: "/fees/reports/outstanding" },
        { type: "leaf", label: "Collections",      href: "/fees/reports/collections" },
        { type: "leaf", label: "Online payouts",   href: "/fees/reports/payouts" },
      ],
    },
    {
      type: "group",
      label: "Configuration",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Settings",        href: "/fees/config/settings" },
        { type: "leaf", label: "Fee items",       href: "/fees/config/items" },
        { type: "leaf", label: "Fee structures",  href: "/fees/config/structures" },
        { type: "leaf", label: "Online payments", href: "/fees/config/online" },
      ],
    },
  ],
};

// ── Website ───────────────────────────────────────────────────────────────────
// Kamilora Phase 7. Editors write pages, news and events; a Website Manager
// publishes them and owns the look, the menus, the addresses and the settings.
export const WEBSITE_NAV: AppSidebarConfig = {
  appId: "website",
  appName: "Website",
  appSubtitle: "Your public site",
  appIcon: Globe,
  cta: { label: "Pages", href: "/website/pages" },
  defaultOpen: ["Settings"],
  nav: [
    { type: "link", label: "Overview",   icon: LayoutDashboard, href: "/website" },
    { type: "link", label: "Pages",      icon: FileText,        href: "/website/pages" },
    { type: "link", label: "News",       icon: BookOpen,        href: "/website/posts" },
    { type: "link", label: "Events",     icon: CalendarDays,    href: "/website/events" },
    { type: "link", label: "Media",      icon: LayoutGrid,      href: "/website/media" },
    { type: "link", label: "Forms",      icon: ClipboardList,   href: "/website/forms" },
    { type: "link", label: "Messages",   icon: Inbox,           href: "/website/messages" },
    { type: "link", label: "Menus",      icon: SlidersHorizontal, href: "/website/navigation" },
    {
      type: "group",
      label: "Settings",
      icon: Settings,
      requiredPermissions: ["configure"],
      children: [
        { type: "leaf", label: "Appearance",     href: "/website/appearance" },
        { type: "leaf", label: "Site settings",  href: "/website/settings" },
        { type: "leaf", label: "Addresses",      href: "/website/settings/domains" },
        { type: "leaf", label: "Redirects",      href: "/website/settings/redirects" },
      ],
    },
  ],
};

// ── Operator console (Phase 15: the people who run the server) ──────────────

export const OPERATOR_NAV: AppSidebarConfig = {
  appId: "operator",
  appName: "Operator",
  appSubtitle: "Schools on this server",
  appIcon: Building2,
  nav: [
    { type: "link", label: "Schools",  icon: Building2, href: "/operator/schools" },
    { type: "link", label: "Plans",    icon: Package,   href: "/operator/plans" },
    { type: "link", label: "Settings", icon: Settings,  href: "/operator/settings" },
  ],
};

export const NAV_CONFIGS: Record<string, AppSidebarConfig> = {
  hr:           HR_NAV,
  "study-radar": SR_NAV,
  "substance-tracker": SUBSTANCE_NAV,
  "chem-inventory": CHEM_INVENTORY_NAV,
  studies:      STUDIES_NAV,
  veterinary:   VETERINARY_NAV,
  compliance:   COMPLIANCE_NAV,
  settings:     SETTINGS_NAV,
  accounting:   ACCOUNTING_NAV,
  partners:     PARTNERS_NAV,
  synapse:      SYNAPSE_NAV,
  support:      SUPPORT_NAV,
  "sop-tracker": SOP_TRACKER_NAV,
  inventory:    INVENTORY_NAV,
  sales:        SALES_NAV,
  purchase:     PURCHASE_NAV,
  supply_ordering: SUPPLY_ORDERING_NAV,
  calendar:     CALENDAR_NAV,
  consultant_management: CONSULTANT_MANAGEMENT_NAV,
  facility:     FACILITY_NAV,
  maintenance:  MAINTENANCE_NAV,
  "test-management": TEST_MANAGEMENT_NAV,
  qadm:         QADM_NAV,
  "pt-costing": PT_COSTING_NAV,
  deviation_tracker: DEVIATION_TRACKER_NAV,
  environmental: ENVIRONMENTAL_NAV,
  "ai-assistant": AI_ASSISTANT_NAV,
  document_management: DOCUMENT_MANAGEMENT_NAV,
  document_library: DOCUMENT_LIBRARY_NAV,
  crm:          CRM_NAV,
  school:       SCHOOL_NAV,
  attendance:   ATTENDANCE_NAV,
  exams:        EXAMS_NAV,
  fees:         FEES_NAV,
  website:      WEBSITE_NAV,
  operator:     OPERATOR_NAV,
};
