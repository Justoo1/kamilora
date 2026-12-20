import {
  LayoutDashboard,
  FileSpreadsheet,
  Users,
  Users2,
  ShoppingCart,
  Boxes,
  Receipt,
  TrendingUp,
  ClipboardList,
  Microscope,
  Building2,
  ShieldCheck,
  Beaker,
  TestTube,
  Stethoscope,
  FileText,
  MessageSquare,
  Settings,
  BarChart3,
  CalendarDays,
  CalendarClock,
  AlertTriangle,
  Radar,
  LifeBuoy,
  Briefcase,
  ClipboardCheck,
  Calculator,
  ShoppingBasket,
  ShieldAlert,
  Sparkles,
  Thermometer,
  Wrench,
  FolderOpen,
  GraduationCap,
  Wallet,
  Globe,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";

export type AppCategory = "core" | "education" | "research" | "operations" | "compliance";

export type AppModule = {
  id: string;
  name: string;
  description: string;
  icon: LucideIcon;
  href: string;
  tags: string[];
  category: AppCategory;
  roles: string[];
  isPinned?: boolean;
  /**
   * Additional backend `app_name` values that should grant this app visibility
   * in the launcher. Use for apps split into sub-apps (e.g. HR has hr_employees,
   * hr_departments, ...) — a user in any sub-app sees the parent app card.
   */
  subAppIds?: string[];
};

export const ALL_APPS: AppModule[] = [
  // Core Business
  {
    id: "dashboard",
    name: "Dashboard",
    description: "Analytics & KPIs overview",
    icon: LayoutDashboard,
    href: "/dashboard",
    tags: ["analytics", "home", "overview", "kpi"],
    category: "core",
    roles: ["*"],
    isPinned: true,
  },
  {
    id: "crm",
    name: "CRM",
    description: "Contacts, leads & pipeline",
    icon: Users,
    href: "/crm",
    tags: ["contacts", "leads", "pipeline", "sales"],
    category: "operations",
    roles: ["admin", "manager", "sales_rep"],
  },
  {
    id: "sales",
    name: "Sales",
    description: "Quotes, orders & revenue",
    icon: TrendingUp,
    href: "/sales",
    tags: ["orders", "quotes", "revenue", "invoices"],
    category: "operations",
    roles: ["admin", "manager", "sales_rep"],
  },
  {
    id: "inventory",
    name: "Inventory",
    description: "Products, stock & warehouse operations",
    icon: Boxes,
    href: "/inventory",
    tags: ["inventory", "products", "catalog", "variants", "stock", "warehouse"],
    category: "operations",
    roles: ["admin", "manager"],
    // The shell hosts two backend apps: `products` (catalog) and `inventory`
    // (warehouse — locations, settings, and the stock flows landing in S3–S6).
    // Listing both means either grant alone surfaces the tile, so an
    // inventory-only operator isn't locked out of their own module.
    subAppIds: ["products", "inventory"],
  },
  {
    id: "accounting",
    name: "Accounting",
    description: "Invoices, bills, payments & financial reporting",
    icon: Receipt,
    href: "/accounting",
    tags: ["invoicing", "bills", "payments", "finance", "AP", "AR", "budgets"],
    category: "operations",
    roles: [
      "admin",
      "manager",
      "accounting_manager",
      "accounting_admin",
      "accounting_user",
      "budget_admin",
      "budget_manager",
      "budget_user",
    ],
    subAppIds: ["accounts", "journals", "taxes", "budgets"],
  },
  {
    id: "purchase",
    name: "Purchase",
    description: "Purchase orders & vendors",
    icon: ShoppingCart,
    href: "/purchase/rfq",
    tags: ["purchase", "vendors", "orders", "supply"],
    category: "operations",
    roles: ["admin", "manager"],
  },
  {
    id: "supply_ordering",
    name: "Supply Ordering",
    description: "Item requests & approvals",
    icon: ShoppingBasket,
    // Opens on the board, as Odoo's Supply Ordering menu opened on its kanban.
    href: "/supply/requests?view=board",
    tags: ["supply", "requests", "approvals", "ordering", "purchase"],
    category: "operations",
    roles: ["admin", "manager"],
  },
  {
    id: "hr",
    name: "Employees",
    description: "HR management & org structure",
    icon: Building2,
    href: "/hr",
    tags: ["employees", "hr", "org", "payroll"],
    category: "core",
    roles: ["admin", "manager"],
    subAppIds: [
      "hr_employees",
      "hr_departments",
      "hr_payroll",
      "hr_time_off",
      "hr_configuration",
    ],
  },
  {
    id: "partners",
    name: "Partners",
    description: "Contacts, customers & vendors",
    icon: Users2,
    href: "/partners",
    tags: ["contacts", "customers", "vendors", "partners", "companies"],
    category: "operations",
    roles: ["admin", "manager", "accounting_manager", "accounting_admin", "accounting_user", "partners_admin", "partners_editor", "partners_viewer"],
  },
  {
    id: "consultant_management",
    name: "Consultants",
    description: "Contractor & consultant profiles, CVs & org structure",
    icon: Briefcase,
    href: "/consultant-management",
    tags: ["consultants", "contractors", "cv", "org chart"],
    category: "core",
    roles: ["admin", "manager"],
    subAppIds: ["consultant_management", "consultant_tags"],
  },
  // Research Modules
  {
    id: "study-radar",
    name: "Projects",
    description: "Project & study lifecycle, milestones and billing",
    icon: Radar,
    href: "/study-radar",
    tags: ["projects", "studies", "radar", "glp", "lifecycle", "milestones", "kanban"],
    category: "research",
    roles: ["admin", "manager", "researcher", "qa_manager"],
    // The card id is the route slug; groups are stored under the backend name.
    subAppIds: ["study_radar"],
  },
  {
    id: "sop-tracker",
    name: "Procedures",
    description: "Policies, standard operating procedures & reading compliance",
    icon: ClipboardList,
    href: "/sop-tracker",
    tags: ["procedures", "policies", "sops", "protocols", "compliance", "research"],
    category: "research",
    roles: ["admin", "manager", "researcher", "lab_tech", "qa_manager"],
    subAppIds: ["sop_tracker"],
  },
  {
    id: "facility",
    name: "Facility",
    description: "Rooms, equipment & reservations",
    icon: CalendarDays,
    href: "/facility",
    tags: ["facility", "rooms", "equipment", "scheduling"],
    category: "research",
    roles: ["admin", "manager", "researcher", "lab_tech"],
  },
  {
    // Kamilora Phase 2: the EduTrac port's core. Students, guardians,
    // classes, subjects, teachers and academic years — one card, one
    // permission app (`school`).
    id: "school",
    name: "School",
    description: "Students, classes, subjects & academic years",
    icon: GraduationCap,
    href: "/school",
    tags: ["school", "students", "classes", "subjects", "teachers", "education", "guardians", "admissions", "applications", "portal", "parents", "announcements"],
    category: "education",
    roles: ["admin", "manager"],
    // Admissions and the family portal are sections of this app's sidebar:
    // someone who only handles applications or announcements still gets the
    // card.
    subAppIds: ["admissions", "portal"],
  },
  {
    // Kamilora Phase 3: daily class registers. Launcher id, route and
    // permission app are all `attendance` (the backend module name).
    id: "attendance",
    name: "Attendance",
    description: "Daily class registers, absences & term summaries",
    icon: ClipboardCheck,
    href: "/attendance",
    tags: ["attendance", "register", "roll call", "absent", "late", "school", "education"],
    category: "education",
    roles: ["admin", "manager"],
  },
  {
    // Kamilora Phase 4: assessments, scores, results and term reports.
    // Launcher id, route and permission app are all `exams`.
    id: "exams",
    name: "Exams",
    description: "Assessments, scores, results & report cards",
    icon: FileSpreadsheet,
    href: "/exams",
    tags: ["exams", "assessments", "scores", "grades", "results", "report cards", "school", "education"],
    category: "education",
    roles: ["admin", "manager"],
  },
  {
    id: "fees",
    name: "Fees",
    description: "Fee bills, payments, receipts & reminders",
    icon: Wallet,
    href: "/fees",
    tags: ["fees", "school fees", "bills", "payments", "receipts", "bursar", "school", "education"],
    category: "education",
    roles: ["admin", "manager"],
  },
  {
    // Kamilora Phase 7: the company's public website. Launcher id, route and
    // permission app are all `website`. For any company, not only schools.
    id: "website",
    name: "Website",
    description: "Your public site: pages, news, events & enquiries",
    icon: Globe,
    href: "/website",
    tags: ["website", "site", "pages", "news", "events", "forms", "enquiries", "domain", "public"],
    category: "core",
    roles: ["admin", "manager"],
  },
  {
    id: "maintenance",
    name: "Maintenance",
    description: "Equipment register & maintenance requests",
    icon: Wrench,
    href: "/maintenance",
    tags: ["equipment", "maintenance", "requests", "calibration", "asset"],
    category: "operations",
    roles: ["admin", "manager", "researcher", "lab_tech"],
  },
  {
    id: "substance-tracker",
    name: "Pharmacy",
    description: "Test articles & formulations",
    icon: Beaker,
    href: "/substance-tracker",
    tags: ["substances", "compounds", "formulations", "articles"],
    category: "research",
    roles: ["admin", "manager", "researcher", "lab_tech"],
    // The card id is the route slug; groups are stored under the backend name.
    subAppIds: ["substance_tracker"],
  },
  {
    // The backend app name (underscore), not the route slug — this is what
    // gets checked against the user's group `app_name` values below, and
    // against `ENABLED_APPS` for the region gate.
    id: "chem_inventory",
    name: "Chemical Inventory",
    description: "Chemical register & barcode labels",
    icon: TestTube,
    href: "/chem-inventory",
    tags: ["chemicals", "inventory", "register", "barcode"],
    category: "research",
    roles: ["admin", "manager", "researcher", "lab_tech"],
  },
  {
    // The backend app name (underscore), not the route slug — same reasoning
    // as `chem_inventory` above: this is what gets checked against the user's
    // group `app_name` values and against `ENABLED_APPS` for the region gate.
    id: "pt_costing",
    name: "Cost Estimate",
    description: "Study costing worksheets & quotations",
    icon: Calculator,
    href: "/pt-costing",
    tags: ["costing", "estimate", "quotation", "pricing", "pharmacokinetics"],
    category: "research",
    roles: ["admin", "manager", "researcher"],
  },
  {
    id: "test-management",
    name: "Test System Management",
    // The "test system" is the animal — this is the vivarium colony, its
    // weights, health records and study history. (The card previously read
    // "test methods & procedures", which described a different module that
    // does not exist.)
    description: "Colony, health records & study history",
    icon: Microscope,
    href: "/tests",
    tags: ["test systems", "animals", "colony", "vaccinations", "weights", "vivarium"],
    category: "research",
    roles: ["admin", "manager", "researcher", "lab_tech", "qa_manager"],
    subAppIds: ["test_management"],
  },
  {
    id: "veterinary",
    name: "Veterinary Care",
    description: "Care requests, treatments & health rounds",
    icon: Stethoscope,
    href: "/veterinary",
    tags: ["veterinary", "vet", "health", "treatments", "observations", "animals", "rounds", "sick"],
    category: "research",
    roles: ["admin", "manager", "researcher", "lab_tech"],
  },
  // Compliance
  {
    id: "compliance",
    name: "Compliance",
    description: "GLP, SOP & audit trails",
    icon: ShieldCheck,
    href: "/compliance",
    tags: ["glp", "sop", "audit", "regulatory", "compliance"],
    category: "compliance",
    roles: ["admin", "qa_manager"],
  },
  {
    // The Odoo "Document Management" addon, rebuilt as the backend app
    // `document_management`: Word templates and the Change Order,
    // Formulation Sheet and deviation documents exported from them. The card
    // keeps the id and name it had as a placeholder; `subAppIds` lets a user
    // holding only a Document Management role see it.
    id: "documents",
    name: "Documents",
    description: "Word templates & exports",
    icon: FileText,
    href: "/documents",
    tags: ["documents", "word", "templates", "change order", "formulation", "deviation", "export"],
    category: "compliance",
    roles: ["admin", "manager", "researcher", "qa_manager"],
    subAppIds: ["document_management"],
  },
  {
    // One place to keep, version and find quality documents in folders
    // (backend app `document_library`) — not the Word-template engine above.
    id: "document_library",
    name: "Document Library",
    description: "Folders, versions & linked files",
    icon: FolderOpen,
    href: "/document-library",
    tags: ["documents", "files", "folders", "library", "versions", "qa", "upload"],
    category: "compliance",
    roles: ["admin", "manager", "researcher", "qa_manager"],
  },
  {
    id: "incidents",
    name: "Incidents",
    description: "Deviations & corrective actions",
    icon: AlertTriangle,
    href: "/incidents",
    tags: ["incidents", "deviations", "capa", "nonconformance"],
    category: "compliance",
    roles: ["admin", "qa_manager", "manager"],
  },
  {
    id: "qadm",
    name: "QADM",
    description: "QA audits, findings & report production",
    icon: ClipboardCheck,
    href: "/qadm",
    tags: ["qa", "audit", "findings", "report production", "quality"],
    category: "compliance",
    roles: ["admin", "qa_manager"],
  },
  {
    id: "deviation_tracker",
    name: "Deviation Tracker",
    description: "GLP deviations, NCRs & CAPA",
    icon: ShieldAlert,
    href: "/deviation_tracker",
    tags: ["deviations", "capa", "glp", "ncr", "nonconformance", "quality"],
    category: "compliance",
    roles: ["admin", "qa_manager"],
  },
  {
    id: "environmental",
    name: "Environmental",
    description: "Vivarium room monitoring & alarms",
    icon: Thermometer,
    href: "/environmental",
    tags: [
      "temperature",
      "humidity",
      "light",
      "hobo",
      "logger",
      "vivarium",
      "monitoring",
      "alarms",
      "excursion",
    ],
    category: "compliance",
    roles: ["admin", "facility_manager", "qa_manager"],
  },
  // Platform
  {
    id: "synapse",
    name: "Synapse",
    description: "Team messaging & discussions",
    icon: MessageSquare,
    href: "/synapse",
    tags: ["messaging", "chat", "discussions", "communication"],
    category: "core",
    roles: ["*"],
  },
  {
    id: "ai-assistant",
    name: "AI Assistant",
    description: "Ask about records, reports & reservations",
    icon: Sparkles,
    href: "/ai-assistant",
    tags: ["ai", "assistant", "chat", "ask", "reports", "search", "agent"],
    category: "core",
    roles: ["*"],
  },
  {
    id: "calendar",
    name: "Calendar",
    description: "Events, meetings & reminders",
    icon: CalendarClock,
    href: "/calendar",
    tags: ["calendar", "events", "schedule", "meetings", "reminders"],
    category: "core",
    roles: ["*"],
  },
  {
    id: "support",
    name: "Support",
    description: "Report issues & track support tickets",
    icon: LifeBuoy,
    href: "/support/tickets",
    tags: ["support", "tickets", "help", "issues", "bug"],
    category: "core",
    roles: ["*"],
  },
  {
    id: "reports",
    name: "Reports",
    description: "Custom reports & exports",
    icon: BarChart3,
    href: "/reports",
    tags: ["reports", "analytics", "exports", "charts"],
    category: "core",
    roles: ["admin", "manager", "qa_manager"],
  },
  {
    id: "settings",
    name: "Settings",
    description: "Platform configuration & users",
    icon: Settings,
    href: "/settings",
    tags: ["settings", "config", "users", "permissions"],
    category: "core",
    roles: ["admin"],
  },
];

/**
 * The operator console (Phase 15, backend api/v1/tenants): shown in the
 * launcher to operators only (`/users/me` `is_operator`), never by group or
 * by being a school's administrator, so it is not in ALL_APPS.
 */
export const OPERATOR_APP: AppModule = {
  id: "operator",
  name: "Operator",
  description: "Schools, plans and sign-up on this server",
  icon: Building2,
  href: "/operator/schools",
  tags: ["operator", "schools", "plans", "tenants", "subscriptions"],
  category: "core",
  roles: [],
};

export const CATEGORIES: Record<
  AppCategory,
  { label: string; color: string; dot: string }
> = {
  core:       { label: "Core Business",        color: "text-blue-400",   dot: "bg-blue-400" },
  education:  { label: "Education",            color: "text-sky-400",    dot: "bg-sky-400" },
  operations: { label: "Operations",           color: "text-emerald-400", dot: "bg-emerald-400" },
  research:   { label: "Research Modules",     color: "text-violet-400", dot: "bg-violet-400" },
  compliance: { label: "Compliance & Quality", color: "text-amber-400",  dot: "bg-amber-400" },
};

/**
 * Whether a single app (by id) is offered in this deployment, per the
 * current user's `enabled_apps` (driven by this region's ENABLED_APPS env
 * var). `null` means "all apps enabled" — the default for regions that offer
 * everything. Region reflects what this deployment actually offers, so this
 * is NOT bypassed for admins (same rule as `getAppsForUser`'s `regionAllows`).
 */
export function isAppEnabledForRegion(
  appId: string,
  enabledApps: string[] | null,
): boolean {
  return enabledApps === null || enabledApps.includes(appId);
}

export function getAppsForRole(role: string): AppModule[] {
  return ALL_APPS.filter(
    (app) => app.roles.includes("*") || app.roles.includes(role)
  );
}

/**
 * The app names a user was actually granted: every group they hold except
 * the companions that came with a module (backend `COMPANION_GROUPS`). A
 * companion opens the module's own screens and pickers — a CRM user can read
 * contacts — but it is not a grant of the other module, so it earns no card.
 * An older backend sends no `companion_group_ids`; then every group counts.
 */
export function grantedAppNames(user: {
  groups: { id: string; app_name: string }[];
  companion_group_ids?: string[];
}): Set<string> {
  const companions = new Set(user.companion_group_ids ?? []);
  return new Set(
    user.groups.filter((g) => !companions.has(g.id)).map((g) => g.app_name),
  );
}

/**
 * Returns the apps a user can see in the launcher based on their backend
 * SecurityGroup assignments. Admins see everything. Regular users see only
 * apps whose `id` matches one of their group's `app_name` values.
 *
 * `enabledApps` (from the current user's session, ultimately driven by this
 * deployment's ENABLED_APPS region setting) is applied on top, REGARDLESS of
 * admin status — region reflects what this deployment actually offers, not a
 * permission an admin should be able to override. `null` means "all apps
 * enabled" (unset ENABLED_APPS — the default for regions that offer everything).
 */
export function getAppsForUser(
  isAdmin: boolean,
  accessibleAppNames: Set<string>,
  enabledApps: string[] | null = null,
): AppModule[] {
  const regionAllows = (app: AppModule) =>
    isAppEnabledForRegion(app.id, enabledApps);

  if (isAdmin) return ALL_APPS.filter(regionAllows);

  return ALL_APPS.filter(
    (app) =>
      regionAllows(app) &&
      (app.roles.includes("*") ||
        accessibleAppNames.has(app.id) ||
        (app.subAppIds?.some((sub) => accessibleAppNames.has(sub)) ?? false)),
  );
}
