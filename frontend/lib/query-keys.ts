export const queryKeys = {
  // A neighbouring list page loaded by a detail page's record pager (lib/record-pager.ts).
  recordPager: {
    page: (scope: string, query: object, page: number) =>
      ["record-pager", scope, query, page] as const,
  },
  appGuides: {
    detail: (appName: string) => ["app-guides", appName] as const,
  },
  attachments: {
    list: (resModel: string, resId: string) =>
      ["attachments", resModel, resId] as const,
    admin: (p: object) => ["attachments", "admin", p] as const,
    adminDetail: (id: string) => ["attachments", "admin", "detail", id] as const,
  },
  testManagement: {
    all:        () => ["test-management"] as const,
    list:       (p: object) => ["test-management", "list", p] as const,
    detail:     (id: string) => ["test-management", "detail", id] as const,
    // Keyed by the animal AND the record type, so recording a weight
    // invalidates the weights list without refetching the exam history.
    records:    (id: string, kind: string) => ["test-management", "records", id, kind] as const,
    board:      () => ["test-management", "board"] as const,
    due:        (withinDays: number) => ["test-management", "due", withinDays] as const,
    policies:   () => ["test-management", "species-policies"] as const,
    strains:    (p: object) => ["test-management", "strains", p] as const,
    examParts:  (includeInactive: boolean) => ["test-management", "exam-parts", includeInactive] as const,
    locations:  (includeInactive: boolean) => ["test-management", "locations", includeInactive] as const,
    statuses:   (includeInactive: boolean) => ["test-management", "colony-statuses", includeInactive] as const,
    procedureTypes: (includeInactive: boolean) => ["test-management", "procedure-types", includeInactive] as const,
    vaccines:   (includeInactive: boolean) => ["test-management", "vaccines", includeInactive] as const,
    recordTypes: (id: string) => ["test-management", "record-types", id] as const,
    enabledRecordTypes: () => ["test-management", "record-types"] as const,
    products:         () => ["test-management", "test-system-products"] as const,
    productOptions:   (q: string) => ["test-management", "product-options", q] as const,
    studyOptions:     () => ["test-management", "study-options"] as const,
    clientOptions:    () => ["test-management", "client-options"] as const,
    substanceOptions: () => ["test-management", "substance-options"] as const,
    reports:    () => ["test-management", "reports"] as const,
    report:     (key: string, p: object) => ["test-management", "reports", key, p] as const,
  },
  partners: {
    all:    () => ["partners"] as const,
    list:   (p: object) => ["partners", "list", p] as const,
    detail: (id: string) => ["partners", "detail", id] as const,
    tags:   () => ["partners", "tags"] as const,
  },
  accounting: {
    invoices: {
      all:    () => ["accounting", "invoices"] as const,
      list:   (p: object) => ["accounting", "invoices", "list", p] as const,
      detail: (id: string) => ["accounting", "invoices", "detail", id] as const,
    },
    bills: {
      all:    () => ["accounting", "bills"] as const,
      list:   (p: object) => ["accounting", "bills", "list", p] as const,
      detail: (id: string) => ["accounting", "bills", "detail", id] as const,
    },
    creditNotes: {
      all:    () => ["accounting", "credit-notes"] as const,
      list:   (p: object) => ["accounting", "credit-notes", "list", p] as const,
      detail: (id: string) => ["accounting", "credit-notes", "detail", id] as const,
    },
    payments: {
      all:  () => ["accounting", "payments"] as const,
      list: (p: object) => ["accounting", "payments", "list", p] as const,
    },
    invoicePayments: (id: string) => ["accounting", "invoice-payments", id] as const,
    outstandingCredits: (id: string) => ["accounting", "outstanding-credits", id] as const,
    appliedCredits: (id: string) => ["accounting", "applied-credits", id] as const,
    reconciliationLog: (p: object) => ["accounting", "reconciliation-log", p] as const,
    journalItems: {
      all:    () => ["accounting", "journal-items"] as const,
      list:   (p: object) => ["accounting", "journal-items", "list", p] as const,
      detail: (id: string) => ["accounting", "journal-items", "detail", id] as const,
      matchingGroup: (id: string) => ["accounting", "journal-items", "matching-group", id] as const,
    },
    accounts:     () => ["accounting", "accounts"] as const,
    journals:     () => ["accounting", "journals"] as const,
    taxes:        () => ["accounting", "taxes"] as const,
    taxGroups:    () => ["accounting", "tax-groups"] as const,
    journalEntries: {
      all:    () => ["accounting", "journal-entries"] as const,
      list:   (p: object) => ["accounting", "journal-entries", "list", p] as const,
      detail: (id: string) => ["accounting", "journal-entries", "detail", id] as const,
    },
    bankStatements: {
      all:    () => ["accounting", "bank-statements"] as const,
      list:   (p: object) => ["accounting", "bank-statements", "list", p] as const,
      detail: (id: string) => ["accounting", "bank-statements", "detail", id] as const,
    },
    // Budget vs actual sits under `all()`, so every budget mutation refetches it.
    budgets: {
      all:     () => ["accounting", "budgets"] as const,
      list:    (p: object) => ["accounting", "budgets", "list", p] as const,
      options: () => ["accounting", "budgets", "options"] as const,
      detail:  (id: string) => ["accounting", "budgets", "detail", id] as const,
      report:  (id: string, p: object) => ["accounting", "budgets", "report", id, p] as const,
    },
    dashboard: () => ["accounting", "dashboard"] as const,
    reports: {
      trialBalance:   (p: object) => ["accounting", "reports", "trial-balance", p] as const,
      generalLedger:  (p: object) => ["accounting", "reports", "general-ledger", p] as const,
      agedPayable:    (p: object) => ["accounting", "reports", "aged-payable", p] as const,
      agedReceivable: (p: object) => ["accounting", "reports", "aged-receivable", p] as const,
      partnerLedger:  (p: object) => ["accounting", "reports", "partner-ledger", p] as const,
      cashFlow:       (p: object) => ["accounting", "reports", "cash-flow", p] as const,
      profitAndLoss:  (p: object) => ["accounting", "reports", "profit-and-loss", p] as const,
      balanceSheet:   (p: object) => ["accounting", "reports", "balance-sheet", p] as const,
    },
  },
  hr: {
    employees: {
      all:    () => ["hr", "employees"] as const,
      list:   (p: object) => ["hr", "employees", "list", p] as const,
      detail: (id: string) => ["hr", "employees", "detail", id] as const,
      // Under the employee's detail key, so every employee save (which
      // invalidates employees.all()) refetches it — a job-title change
      // swaps the job description and voids its sign-off.
      jobDescription: (id: string) => ["hr", "employees", "detail", id, "job-description"] as const,
    },
    departments: {
      all:    () => ["hr", "departments"] as const,
      list:   (p: object) => ["hr", "departments", "list", p] as const,
      detail: (id: string) => ["hr", "departments", "detail", id] as const,
    },
    directory:          () => ["hr", "directory"] as const,
    myEmployee:         () => ["hr", "my-employee"] as const,
    reportAccess:       () => ["hr", "report-access"] as const,
    // An employee's training sub-lists (Training / SOP Reading tabs).
    handson: {
      all:  (employeeId: string) => ["hr", "handson", employeeId] as const,
      list: (employeeId: string, p: object) => ["hr", "handson", employeeId, "list", p] as const,
    },
    sessions: {
      all:  (employeeId: string) => ["hr", "sessions", employeeId] as const,
      list: (employeeId: string, p: object) => ["hr", "sessions", employeeId, "list", p] as const,
    },
    sopReadings: (employeeId: string, p: object) => ["hr", "sop-readings", employeeId, p] as const,
    myTeam:             (managerId: string) => ["hr", "my-team", managerId] as const,
    onboardingDashboard: () => ["hr", "onboarding-dashboard"] as const,
    onboardingTemplates: () => ["hr", "onboarding-templates"] as const,
    employeeOnboarding:  (id: string) => ["hr", "employee-onboarding", id] as const,
    trainingSkills:     () => ["hr", "training-skills"] as const,
    curriculumSkills:   () => ["hr", "curriculum-skills"] as const,
    trainings:          () => ["hr", "trainings"] as const,
    species:            () => ["hr", "species"] as const,
    competencySearchSkills:  () => ["hr", "competency-search", "skills"] as const,
    competencySearchSpecies: () => ["hr", "competency-search", "species"] as const,
    orgChart: {
      allFull:   () => ["hr", "org-chart", "full"] as const,
      full:      (variant: string) => ["hr", "org-chart", "full", variant] as const,
      settings:  () => ["hr", "org-chart", "settings"] as const,
      // /hr/org-chart/employees for the layout settings — not `employees`,
      // which FocusedOrgChart fills with the paged employee list.
      chartPeople: () => ["hr", "org-chart", "chart-people"] as const,
      employees: () => ["hr", "org-chart", "employees"] as const,
      tree:      (id: string) => ["hr", "org-chart", "tree", id] as const,
      signature: () => ["hr", "org-chart", "signature"] as const,
    },
    jobPositions:  () => ["hr", "job-positions"] as const,
    jobTitles:     () => ["hr", "job-titles"] as const,
    settings:      () => ["hr", "settings"] as const,
    workLocations: () => ["hr", "work-locations"] as const,
    activityTypes: () => ["hr", "activity-types"] as const,
    linkableUsers: () => ["hr", "linkable-users"] as const,
  },
  consultantManagement: {
    consultants: {
      all:    () => ["consultant-management", "consultants"] as const,
      list:   (p: object) => ["consultant-management", "consultants", "list", p] as const,
      detail: (id: string) => ["consultant-management", "consultants", "detail", id] as const,
    },
    tags: () => ["consultant-management", "tags"] as const,
    orgChart: {
      allFull:   () => ["consultant-management", "org-chart", "full"] as const,
      full:      (variant: string) => ["consultant-management", "org-chart", "full", variant] as const,
      settings:  () => ["consultant-management", "org-chart", "settings"] as const,
      nodes:     () => ["consultant-management", "org-chart", "nodes"] as const,
      signature: () => ["consultant-management", "org-chart", "signature"] as const,
    },
  },
  sopTracker: {
    documents: {
      all:      () => ["sop-tracker", "documents"] as const,
      list:     (p: object) => ["sop-tracker", "documents", "list", p] as const,
      detail:   (id: string) => ["sop-tracker", "documents", "detail", id] as const,
      versions: (id: string) => ["sop-tracker", "documents", id, "versions"] as const,
      readers:  (id: string) => ["sop-tracker", "documents", id, "readers"] as const,
      archiveHistory: (id: string, p: object) => ["sop-tracker", "documents", id, "archive-history", p] as const,
    },
    versions: {
      detail:     (id: string) => ["sop-tracker", "versions", "detail", id] as const,
      procedures: (id: string) => ["sop-tracker", "versions", id, "procedures"] as const,
      attachments: (id: string) => ["sop-tracker", "versions", id, "attachments"] as const,
      compare:    (idA: string, idB: string) => ["sop-tracker", "versions", "compare", idA, idB] as const,
    },
    documentTypes: () => ["sop-tracker", "document-types"] as const,
    wordExceptions: () => ["sop-tracker", "word-exceptions"] as const,
    readingGroups: {
      all:    () => ["sop-tracker", "reading-groups"] as const,
      detail: (id: string) => ["sop-tracker", "reading-groups", "detail", id] as const,
    },
    readings: {
      all:  () => ["sop-tracker", "readings"] as const,
      list: (p: object) => ["sop-tracker", "readings", "list", p] as const,
    },
    reports: {
      sopIndex:          (p: object) => ["sop-tracker", "reports", "sop-index", p] as const,
      latestApproved:    () => ["sop-tracker", "reports", "latest-approved"] as const,
      versionExpiration: (p: object) => ["sop-tracker", "reports", "version-expiration", p] as const,
      readingCompliance: (p: object) => ["sop-tracker", "reports", "reading-compliance", p] as const,
      employeeReadings:  (id: string) => ["sop-tracker", "reports", "employee-readings", id] as const,
      employeeHistory:   (id: string) => ["sop-tracker", "reports", "employee-history", id] as const,
      employeeUnread:    (id: string) => ["sop-tracker", "reports", "employee-unread", id] as const,
      sopIndexSnapshots: {
        all:    () => ["sop-tracker", "reports", "sop-index-snapshots"] as const,
        detail: (id: string) => ["sop-tracker", "reports", "sop-index-snapshots", "detail", id] as const,
      },
    },
  },
  calendar: {
    events: (p: {
      start: string;
      end: string;
      resModel?: string;
      resId?: string;
      scope?: "organizing" | "mine" | "all";
      q?: string;
      userIds?: string[];
    }) => ["calendar", "events", p] as const,
    event:         (id: string) => ["calendar", "event", id] as const,
    myInvitations: () => ["calendar", "my-invitations"] as const,
  },
  studyRadar: {
    studies: {
      all:    () => ["study-radar", "studies"] as const,
      // The whole filter object is the last element, not spread into separate
      // entries: React Query serialises it, so changing any filter busts the
      // cache while two differently-filtered lists never share a key.
      list:   (p: object) => ["study-radar", "studies", "list", p] as const,
      detail: (id: string) => ["study-radar", "studies", "detail", id] as const,
    },
    // Per-study sub-resources. Keyed under the study so invalidating a study
    // does not have to know what else is cached about it.
    transitions: (id: string) => ["study-radar", "studies", id, "transitions"] as const,
    audit:       (id: string) => ["study-radar", "studies", id, "audit"] as const,
    signatures:  (id: string) => ["study-radar", "studies", id, "signatures"] as const,
    numberPreview: (id: string) => ["study-radar", "studies", id, "number"] as const,
    // Tenant-wide audit, distinct from one study's history: different
    // permission, different volume, different invalidation.
    auditLog:   (p: object) => ["study-radar", "audit", "log", p] as const,
    auditChain: () => ["study-radar", "audit", "chain"] as const,
    animalGroups: (studyId: string) =>
      ["study-radar", "studies", studyId, "animal-groups"] as const,
    milestones:   (studyId: string) =>
      ["study-radar", "studies", studyId, "milestones"] as const,
    facilityReservations: (studyId: string) =>
      ["study-radar", "studies", studyId, "facility-reservations"] as const,
    milestoneDependencies: (studyId: string) =>
      ["study-radar", "studies", studyId, "milestone-dependencies"] as const,
    dateChangeRequests: (studyId: string, p: object) =>
      ["study-radar", "studies", studyId, "date-change-requests", p] as const,
    derivedStatus: (studyId: string) =>
      ["study-radar", "studies", studyId, "derived-status"] as const,
    // Cross-study, so keyed by its window rather than under one study.
    milestoneCalendar: (p: object) =>
      ["study-radar", "milestones", "calendar", p] as const,
    changeOrders:    (studyId: string) =>
      ["study-radar", "studies", studyId, "change-orders"] as const,
    invoiceSchedule: (studyId: string) =>
      ["study-radar", "studies", studyId, "invoice-schedule"] as const,
    // Keyed by as-of date: the same study on two dates is two answers, and
    // caching them under one key would show a stale one.
    revenue:     (studyId: string, asOf?: string) =>
      ["study-radar", "studies", studyId, "revenue", asOf ?? "today"] as const,
    invoices:    (studyId: string) =>
      ["study-radar", "studies", studyId, "invoices"] as const,
    assumptions: (p: object) => ["study-radar", "assumptions", p] as const,
    // Cross-study finance screens.
    invoiceQueue: () => ["study-radar", "invoice-queue"] as const,
    advances:     (studyId: string) =>
      ["study-radar", "studies", studyId, "advances"] as const,
    wipSettings:  () => ["study-radar", "config", "wip-settings"] as const,
    wipEntries:   (studyId: string) =>
      ["study-radar", "studies", studyId, "wip-entries"] as const,
    reportRuns:   (p: object) => ["study-radar", "reports", "runs", p] as const,
    reportRun:    (id: string) => ["study-radar", "reports", "runs", id] as const,
    runSnapshots: (id: string) =>
      ["study-radar", "reports", "runs", id, "snapshots"] as const,
    savedViews:   (p: object) => ["study-radar", "saved-views", p] as const,
    ppsPrograms:  (p: object) => ["study-radar", "config", "pps-programs", p] as const,
    ppsLines:     (studyId: string) =>
      ["study-radar", "studies", studyId, "pps"] as const,
    ppsWorkload:  (studyId: string) =>
      ["study-radar", "studies", studyId, "pps", "workload"] as const,
    attachments:  (studyId: string, p: object) =>
      ["study-radar", "studies", studyId, "attachments", p] as const,
    attachmentHistory: (id: string) =>
      ["study-radar", "attachments", id, "history"] as const,
    dataQuality:  () => ["study-radar", "data-quality"] as const,
    // Tenant-wide picker sources. Namespaced under study-radar so invalidating
    // a study never drops them -- they change far less often than a study does.
    userDirectory:() => ["study-radar", "pickers", "users"] as const,
    partnerPicker:() => ["study-radar", "pickers", "partners"] as const,
    orderPicker:  () => ["study-radar", "pickers", "sale-orders"] as const,
    subscriptions:() => ["study-radar", "notifications", "subscriptions"] as const,
    deliveries:   (p: object) =>
      ["study-radar", "notifications", "deliveries", p] as const,
    bulkOperations: (p: object) => ["study-radar", "bulk-operations", p] as const,
    substances:   (studyId: string) =>
      ["study-radar", "studies", studyId, "substances"] as const,
    config: {
      referenceValues: (domain?: string) =>
        ["study-radar", "config", "reference-values", domain ?? "all"] as const,
      statuses:          () => ["study-radar", "config", "statuses"] as const,
      statusLadderCheck: () => ["study-radar", "config", "status-ladder"] as const,
      activities:        (p: object) => ["study-radar", "config", "activities", p] as const,
      milestoneTemplates:(p: object) => ["study-radar", "config", "templates", p] as const,
      invoiceTemplates:  (p: object) => ["study-radar", "config", "invoice-templates", p] as const,
      invoiceLadderCheck:(p: object) => ["study-radar", "config", "invoice-ladder", p] as const,
      speciesStrains:    (p: object) => ["study-radar", "config", "strains", p] as const,
      studyPrograms:     (p: object) => ["study-radar", "config", "study-programs", p] as const,
      dateMonths:        (p: object) => ["study-radar", "config", "date-months", p] as const,
    },
  },
  // Substance Tracker is its own app, so its cache namespace is its own too —
  // invalidating every study must not drop the pharmacy's registers.
  substanceTracker: {
    substances: {
      all:    () => ["substance-tracker", "substances"] as const,
      list:   (p: object) => ["substance-tracker", "substances", "list", p] as const,
      detail: (id: string) => ["substance-tracker", "substances", "detail", id] as const,
      // Custody is keyed under its substance: invalidating one substance's
      // ledger must not drop every other register from the cache.
      custody: (id: string) => ["substance-tracker", "substances", id, "custody"] as const,
      balance: (id: string) => ["substance-tracker", "substances", id, "balance"] as const,
      label:   (id: string) => ["substance-tracker", "substances", id, "label"] as const,
    },
    referenceValues: (domain?: string) =>
      ["substance-tracker", "reference-values", domain ?? "all"] as const,
    studyLookup: (p: object) => ["substance-tracker", "study-lookup", p] as const,
  },
  // Chemical Inventory is its own app and its own cache namespace, same
  // reasoning as Substance Tracker above — the two modules share only
  // Substance Tracker's storage-location/unit reference values, which stay
  // keyed under `substanceTracker.referenceValues`.
  chemInventory: {
    chemicals: {
      all:    () => ["chem-inventory", "chemicals"] as const,
      list:   (p: object) => ["chem-inventory", "chemicals", "list", p] as const,
      detail: (id: string) => ["chem-inventory", "chemicals", "detail", id] as const,
    },
    lookups: (kind: string) => ["chem-inventory", "lookups", kind] as const,
  },
  ptCosting: {
    estimates: {
      all:    () => ["pt-costing", "estimates"] as const,
      list:   (p: object) => ["pt-costing", "estimates", "list", p] as const,
      detail: (id: string) => ["pt-costing", "estimates", "detail", id] as const,
      revisions: (id: string) => ["pt-costing", "estimates", id, "revisions"] as const,
      breakdown: (id: string) => ["pt-costing", "estimates", id, "breakdown"] as const,
    },
    costTypes:     () => ["pt-costing", "cost-types"] as const,
    phases:        () => ["pt-costing", "phases"] as const,
    tasks:         () => ["pt-costing", "tasks"] as const,
    directCosts:   () => ["pt-costing", "direct-costs"] as const,
    pkModels:      () => ["pt-costing", "pk-models"] as const,
    pkSamples:     () => ["pt-costing", "pk-samples"] as const,
    pkProductions: () => ["pt-costing", "pk-productions"] as const,
    pkExpenses:    () => ["pt-costing", "pk-expenses"] as const,
    settings:      () => ["pt-costing", "settings"] as const,
  },
  company: {
    sequenceConfig: () => ["company", "sequence-config"] as const,
  },
  sequences: {
    all:    () => ["sequences"] as const,
    list:   (p?: object) => ["sequences", "list", p] as const,
    detail: (id: string) => ["sequences", "detail", id] as const,
  },
  synapse: {
    all: () => ["synapse"] as const,
    chats: () => ["synapse", "chats"] as const,
    followedThreads: () => ["synapse", "followed-threads"] as const,
    revisions: (channelId: string, messageId: string) =>
      ["synapse", "revisions", channelId, messageId] as const,
    holdEvents: (channelId: string) => ["synapse", "hold-events", channelId] as const,
    reactionEmoji: () => ["synapse", "reaction-emoji"] as const,
    mySettings: () => ["synapse", "my-settings"] as const,
    drafts: () => ["synapse", "drafts"] as const,
    pins: (channelId: string) => ["synapse", "pins", channelId] as const,
    search: (params: Record<string, unknown>) => ["synapse", "search", params] as const,
    records: (keys: string[]) => ["synapse", "records", keys] as const,
    feeds: () => ["synapse", "feeds"] as const,
    shareTargets: () => ["synapse", "share-targets"] as const,
    shareCheck: (channelId: string, resModel: string, resId: string) =>
      ["synapse", "share-check", channelId, resModel, resId] as const,
    features: () => ["synapse", "features"] as const,
    callCandidates: (q: string) => ["synapse", "call-candidates", q] as const,
    channelFeeds: (channelId: string) => ["synapse", "channel-feeds", channelId] as const,
    files: (channelId: string, params: Record<string, unknown>) =>
      ["synapse", "files", channelId, params] as const,
    versions: (attachmentId: string) => ["synapse", "versions", attachmentId] as const,
    versionChanges: (attachmentId: string, versionNo: number) =>
      ["synapse", "versions", attachmentId, "changes", versionNo] as const,
  },
  settings: {
    users:        () => ["settings", "users"] as const,
    groups:       () => ["settings", "groups"] as const,
    groupsDetail: () => ["settings", "groups", "detail"] as const,
    accessRights: () => ["settings", "access-rights"] as const,
    company:      () => ["settings", "company"] as const,
    general:      () => ["settings", "general"] as const,
    synapseRetention: () => ["settings", "synapse-retention"] as const,
    synapseReminders: () => ["settings", "synapse-reminders"] as const,
    synapseLegalHolds: () => ["settings", "synapse-legal-holds"] as const,
    synapseAdmin: () => ["settings", "synapse-admin"] as const,
    sessionLimits:    () => ["settings", "session-limits"] as const,
    offline:          () => ["settings", "offline"] as const,
    companyApps:      () => ["settings", "company-apps"] as const,
    paymentDetails:   () => ["settings", "payment-details"] as const,
    emailSettings:    () => ["settings", "email-settings"] as const,
  },
  users: {
    all:    () => ["users", "all"] as const,
    /** The name-and-email directory behind pickers — a different endpoint and a
     *  different shape from `all`, so it must not share its cache entry.
     *
     *  `activeOnly` is part of the key because it changes the response. Calendar
     *  and Procedures both keyed their picker on `users.all()` while asking the
     *  API for different filters, so whichever mounted first decided what the
     *  other one saw (NAP-202). */
    directory: (activeOnly = false) => ["users", "directory", { activeOnly }] as const,
    detail: (id: string) => ["users", "detail", id] as const,
  },
  profile: {
    me:      () => ["profile", "me"] as const,
    partner: () => ["profile", "partner"] as const,
    events:  (userId: string) => ["profile", "events", userId] as const,
    trustedDevices: () => ["profile", "trusted-devices"] as const,
  },
  products: {
    templates: (p?: object) => ["products", "templates", p] as const,
    templateGroups: (p?: object) => ["products", "templates", "groups", p] as const,
    template:  (id: string) => ["products", "templates", id] as const,
    variants:  (templateId: string, p?: object) => ["products", "variants", templateId, p] as const,
    variant:   (id: string) => ["products", "variant", id] as const,
    combinations: (templateId: string) => ["products", "combinations", templateId] as const,
    categories: () => ["products", "categories"] as const,
    uomCategories: () => ["products", "uom-categories"] as const,
    uoms:       (p?: object) => ["products", "uoms", p] as const,
    attributes: () => ["products", "attributes"] as const,
    attribute:  (id: string) => ["products", "attributes", id] as const,
    packaging:  (p?: object) => ["products", "packaging", p] as const,
    suppliers:  (p?: object) => ["products", "suppliers", p] as const,
    search:     (q: string, p?: object) => ["products", "search", q, p] as const,
    pricelists: (p?: object) => ["products", "pricelists", p] as const,
    pricelist:  (id: string) => ["products", "pricelists", id] as const,
    pricelistItems: (id: string) => ["products", "pricelist-items", id] as const,
    pricelistReport: (p?: object) => ["products", "pricelist-report", p] as const,
    pricing:    (p?: object) => ["products", "pricing", p] as const,
    settings:   () => ["products", "settings"] as const,
  },
  inventory: {
    all:          () => ["inventory"] as const,
    locations:    (p?: object) => ["inventory", "locations", p] as const,
    location:     (id: string) => ["inventory", "locations", id] as const,
    quants:       (p?: object) => ["inventory", "quants", p] as const,
    receipts:     (p?: object) => ["inventory", "receipts", p] as const,
    receipt:      (id: string) => ["inventory", "receipts", id] as const,
    deliveries:   (p?: object) => ["inventory", "deliveries", p] as const,
    delivery:     (id: string) => ["inventory", "deliveries", id] as const,
    warehouses:   () => ["inventory", "warehouses"] as const,
    pickingTypes: () => ["inventory", "picking-types"] as const,
    settings:     () => ["inventory", "settings"] as const,
    // Server-paged lists: the whole filter and the page are in the key, so
    // each page is its own cache entry and turning back is instant.
    transfers:    (kind: string, p?: object) => ["inventory", "transfers", kind, p] as const,
    quantPage:    (p?: object) => ["inventory", "quants", "page", p] as const,
    quantGroups:  (p?: object) => ["inventory", "quants", "groups", p] as const,
    quantSummary: (p?: object) => ["inventory", "quants", "summary", p] as const,
    lots:         (p?: object) => ["inventory", "lots", p] as const,
    lotsSummary:  (p?: object) => ["inventory", "lots", "summary", p] as const,
    reorderRules: (p?: object) => ["inventory", "reorder-rules", p] as const,
    reorderSummary: (p?: object) => ["inventory", "reorder-rules", "summary", p] as const,
    moves:        (p?: object) => ["inventory", "moves", p] as const,
    counts:       (p?: object) => ["inventory", "counts", p] as const,
    locationPage: (p?: object) => ["inventory", "locations", "page", p] as const,
    reconciliationLines:    (p?: object) => ["inventory", "reconciliation", "lines", p] as const,
    reconciliationSummary:  (p?: object) => ["inventory", "reconciliation", "summary", p] as const,
    reconciliationPartners: (p?: object) => ["inventory", "reconciliation", "partners", p] as const,
  },
  sales: {
    // A true prefix — no trailing `undefined` params slot — so invalidating
    // it actually matches every paginated/filtered `orders(p)` query in the
    // cache. `orders()` called with no arguments does NOT do this: its key
    // still carries a third `undefined` element, and TanStack Query's
    // partial-match only treats a filter key as matching when every element
    // it provides matches the same position in the cached key — `undefined`
    // there does not match a real params object, so a real list query never
    // gets invalidated and the UI silently keeps showing stale rows until a
    // full reload remounts the query from scratch.
    all:    () => ["sales", "orders"] as const,
    orders: (p?: object) => ["sales", "orders", p] as const,
    order:  (id: string) => ["sales", "orders", id] as const,
    sendPreview: (id: string) => ["sales", "orders", id, "send-preview"] as const,
    lostReasons: (p?: object) => ["sales", "lost-reasons", p] as const,
    tags:   () => ["sales", "tags"] as const,
  },
  crm: {
    // A true prefix, as with sales: invalidate all() and every board, list
    // and page query refetches.
    all:           () => ["crm"] as const,
    pipeline:      (p?: object) => ["crm", "pipeline", p] as const,
    opportunities: (p?: object) => ["crm", "opportunities", p] as const,
    opportunity:   (id: string) => ["crm", "opportunity", id] as const,
    duplicates:    (p: object) => ["crm", "duplicates", p] as const,
    stages:        (p?: object) => ["crm", "stages", p] as const,
    teams:         (p?: object) => ["crm", "teams", p] as const,
    targets:       (p?: object) => ["crm", "targets", p] as const,
    dashboard:     (p: object) => ["crm", "dashboard", p] as const,
    reports:       () => ["crm", "reports"] as const,
    report:        (key: string, p: object) => ["crm", "reports", key, p] as const,
  },
  activities: {
    mine:   (p?: object) => ["activities", "mine", p] as const,
    record: (resModel: string, resId: string) => ["activities", "record", resModel, resId] as const,
    types:  () => ["activities", "types"] as const,
  },
  purchase: {
    all:    () => ["purchase", "orders"] as const,
    orders: (p?: object) => ["purchase", "orders", p] as const,
    order:  (id: string) => ["purchase", "orders", id] as const,
  },
  support: {
    tickets: {
      all:      () => ["support", "tickets"] as const,
      list:     (p: object) => ["support", "tickets", "list", p] as const,
      detail:   (id: string) => ["support", "tickets", "detail", id] as const,
      messages: (id: string) => ["support", "tickets", id, "messages"] as const,
    },
  },
  facility: {
    reservationSummary: (id: string, p: object = {}) =>
      ["facility", "reservations", "summary", id, p] as const,
    taskSummary:        (id: string) => ["facility", "tasks", "summary", id] as const,
    childTaskSummary:   (id: string) => ["facility", "child-tasks", "summary", id] as const,
    reservations: {
      all:        () => ["facility", "reservations"] as const,
      list:       (p: object) => ["facility", "reservations", "list", p] as const,
      detail:     (id: string) => ["facility", "reservations", "detail", id] as const,
      necropsies: (id: string) => ["facility", "reservations", "necropsies", id] as const,
    },
    reservationLines: {
      occupancy: (lineId: string) => ["facility", "reservation-lines", lineId, "occupancy"] as const,
    },
    rooms: {
      all:          () => ["facility", "rooms"] as const,
      list:         (p?: object) => ["facility", "rooms", "list", p] as const,
      availability: (p: object) => ["facility", "rooms", "availability", p] as const,
      calendarGrid: (p: object) => ["facility", "rooms", "calendar-grid", p] as const,
      speciesCapacities: (roomId: string) => ["facility", "rooms", roomId, "species-capacities"] as const,
      reservationsWindow: (roomId: string, p: object) =>
        ["facility", "rooms", roomId, "reservations-window", p] as const,
    },
    floors:    (includeInactive?: boolean) => ["facility", "floors", { includeInactive }] as const,
    roomTypes: (includeInactive?: boolean) => ["facility", "room-types", { includeInactive }] as const,
    amenities: (includeInactive?: boolean) => ["facility", "amenities", { includeInactive }] as const,
    services:  (includeInactive?: boolean) => ["facility", "services", { includeInactive }] as const,
    taskTypes: (includeInactive?: boolean) => ["facility", "task-types", { includeInactive }] as const,
    // Read-only projections of HR's catalogs, served under /facility.
    skills:    (q?: string) => ["facility", "skills", { q }] as const,
    species:   (q?: string) => ["facility", "species", { q }] as const,
    scheduleDetails: {
      all:  () => ["facility", "schedule-details"] as const,
      list: (reservationId: string) =>
        ["facility", "schedule-details", "list", reservationId] as const,
      detail: (id: string) => ["facility", "schedule-details", "detail", id] as const,
      groups: (scheduleDetailId: string) =>
        ["facility", "schedule-details", "groups", scheduleDetailId] as const,
      childTasks: (scheduleDetailId: string) =>
        ["facility", "schedule-details", "child-tasks", scheduleDetailId] as const,
    },
    openTasks: {
      all:  () => ["facility", "tasks", "open"] as const,
      list: (p: object) => ["facility", "tasks", "open", p] as const,
    },
    reservationTasks: {
      all:  () => ["facility", "reservations", "tasks"] as const,
      list: (reservationId: string) =>
        ["facility", "reservations", "tasks", reservationId] as const,
    },
    competentPersonnel: (taskTypeId: string, speciesId: string) =>
      ["facility", "personnel", "competent", taskTypeId, speciesId] as const,
    myTodayTasksAll: () => ["facility", "tasks", "my-today"] as const,
    myTodayTasks: (today?: string) => ["facility", "tasks", "my-today", { today }] as const,
    todayActivityDashboard: (today?: string) =>
      ["facility", "dashboard", "today", { today }] as const,
    // Study planner (lib/facility-planner.ts).
    plan: {
      all:       (reservationId: string) => ["facility", "plan", reservationId] as const,
      detail:    (reservationId: string) => ["facility", "plan", reservationId, "detail"] as const,
      history:   (reservationId: string) => ["facility", "plan", reservationId, "history"] as const,
      saleOrder: (reservationId: string) => ["facility", "plan", reservationId, "sale-order"] as const,
      plans:     (reservationId: string) => ["facility", "plan", reservationId, "plans"] as const,
      progress:  (reservationId: string) => ["facility", "plan", reservationId, "progress"] as const,
      protocols: (reservationId: string) => ["facility", "plan", reservationId, "protocols"] as const,
      replacements: (reservationId: string, taskId: string) =>
        ["facility", "plan", reservationId, "replacements", taskId] as const,
      candidates: (reservationId: string, eventKey: string, role: string, body: object) =>
        ["facility", "plan", reservationId, "candidates", eventKey, role, body] as const,
    },
    procedureLibrary: () => ["facility", "planner", "library"] as const,
    workKinds:        () => ["facility", "planner", "work-kinds"] as const,
    holidays:         () => ["facility", "planner", "holidays"] as const,
    publicHolidays:   (year: number) => ["facility", "planner", "holidays", "public", year] as const,
    plannerSettings:  () => ["facility", "planner", "settings"] as const,
    roomRules:        () => ["facility", "planner", "room-rules"] as const,
    consultants:      () => ["facility", "planner", "consultants"] as const,
    staffPreferences: () => ["facility", "planner", "preferences"] as const,
    roomScreens:      () => ["facility", "room-screens"] as const,
    myRoomPin:        () => ["facility", "me", "room-pin"] as const,
    work: {
      all:        () => ["facility", "work"] as const,
      tasks:      (p: object) => ["facility", "work", "tasks", p] as const,
      board:      (p: object) => ["facility", "work", "board", p] as const,
      candidates: (taskId: string, day: string) => ["facility", "work", "candidates", taskId, day] as const,
      audit:      (p: object) => ["facility", "work", "audit", p] as const,
    },
    planTask:         (taskId: string) => ["facility", "plan-task", taskId] as const,
    housingFinder:    (p: object) => ["facility", "planner", "housing-finder", p] as const,
    workload:         (p: object) => ["facility", "planner", "workload", p] as const,
    planTaskForEvent: (eventId: string) => ["facility", "plan-task", "event", eventId] as const,
    personnelSchedule: {
      all:  () => ["facility", "personnel", "schedule"] as const,
      list: (userId: string, p: object) =>
        ["facility", "personnel", "schedule", userId, p] as const,
    },
    suggestedSlots: (userId: string, p: object) =>
      ["facility", "personnel", "suggest-slots", userId, p] as const,
    floorLayout: (floorId: string) => ["facility", "floors", "layout", floorId] as const,
    activityAnalytics: (p: object) =>
      ["facility", "reports", "activity-analytics", p] as const,
    alerts: {
      all:  () => ["facility", "alerts"] as const,
      list: (p: object) => ["facility", "alerts", "list", p] as const,
      detail: (id: string) => ["facility", "alerts", "detail", id] as const,
    },
    activityAnalyticsDetail: (p: object) =>
      ["facility", "reports", "activity-analytics", "detail", p] as const,
  },
  qadm: {
    audits: {
      all:    () => ["qadm", "audits"] as const,
      list:   (p: object) => ["qadm", "audits", "list", p] as const,
      detail: (id: string) => ["qadm", "audits", "detail", id] as const,
      signatures: (id: string) => ["qadm", "audits", id, "signatures"] as const,
      findings:   (id: string) => ["qadm", "audits", id, "findings"] as const,
      transitions: (id: string) => ["qadm", "audits", id, "transitions"] as const,
    },
    findings: {
      detail: (id: string) => ["qadm", "findings", "detail", id] as const,
      signatures: (id: string) => ["qadm", "findings", id, "signatures"] as const,
      transitions: (id: string, outcome: string) => ["qadm", "findings", id, "transitions", outcome] as const,
    },
    documentFormats: {
      all:    () => ["qadm", "document-formats"] as const,
      list:   (p: object) => ["qadm", "document-formats", "list", p] as const,
      detail: (id: string) => ["qadm", "document-formats", "detail", id] as const,
      signatures: (id: string) => ["qadm", "document-formats", id, "signatures"] as const,
      tasks:      (id: string) => ["qadm", "document-formats", id, "tasks"] as const,
      actions:    (id: string) => ["qadm", "document-formats", id, "actions"] as const,
      transitions: (id: string) => ["qadm", "document-formats", id, "transitions"] as const,
    },
    documentFormatTypes: {
      all:    () => ["qadm", "document-format-types"] as const,
      list:   (includeInactive: boolean, q = "") => ["qadm", "document-format-types", "list", includeInactive, q] as const,
      detail: (id: string) => ["qadm", "document-format-types", "detail", id] as const,
    },
    auditTypes: {
      all:    () => ["qadm", "audit-types"] as const,
      list:   (includeInactive: boolean, q = "") => ["qadm", "audit-types", "list", includeInactive, q] as const,
      detail: (id: string) => ["qadm", "audit-types", "detail", id] as const,
    },
    inLifeAuditTypes: {
      all:    () => ["qadm", "in-life-audit-types"] as const,
      list:   (includeInactive: boolean, q = "") => ["qadm", "in-life-audit-types", "list", includeInactive, q] as const,
      detail: (id: string) => ["qadm", "in-life-audit-types", "detail", id] as const,
    },
    capas: {
      all:    () => ["qadm", "capas"] as const,
      list:   (p: object) => ["qadm", "capas", "list", p] as const,
      detail: (id: string) => ["qadm", "capas", "detail", id] as const,
      signatures: (id: string) => ["qadm", "capas", id, "signatures"] as const,
      actions:    (id: string) => ["qadm", "capas", id, "actions"] as const,
      transitions: (id: string) => ["qadm", "capas", id, "transitions"] as const,
    },
    deviations: {
      all:    () => ["qadm", "deviations"] as const,
      list:   (p: object) => ["qadm", "deviations", "list", p] as const,
      detail: (id: string) => ["qadm", "deviations", "detail", id] as const,
      signatures: (id: string) => ["qadm", "deviations", id, "signatures"] as const,
      transitions: (id: string) => ["qadm", "deviations", id, "transitions"] as const,
    },
    studyLookup: (q: string) => ["qadm", "studies", "lookup", q] as const,
    roomLookup:  (q: string) => ["qadm", "rooms", "lookup", q] as const,
    roomDetail:  (id: string) => ["qadm", "rooms", "detail", id] as const,
    documentOwners: (role: string) => ["qadm", "document-owners", role] as const,
    dashboard:   () => ["qadm", "dashboard"] as const,
  },
  deviationTracker: {
    deviations: {
      all:    () => ["deviation_tracker", "deviations"] as const,
      list:   (p: object) => ["deviation_tracker", "deviations", "list", p] as const,
      detail: (id: string) => ["deviation_tracker", "deviations", "detail", id] as const,
      signatures: (id: string) => ["deviation_tracker", "deviations", id, "signatures"] as const,
      responsible: (id: string) => ["deviation_tracker", "deviations", id, "responsible"] as const,
    },
    capas: {
      all:    () => ["deviation_tracker", "capas"] as const,
      list:   (p: object) => ["deviation_tracker", "capas", "list", p] as const,
      detail: (id: string) => ["deviation_tracker", "capas", "detail", id] as const,
      signatures: (id: string) => ["deviation_tracker", "capas", id, "signatures"] as const,
      actions:    (id: string) => ["deviation_tracker", "capas", id, "actions"] as const,
    },
    categories: {
      all:    () => ["deviation_tracker", "categories"] as const,
      list:   (includeInactive: boolean) => ["deviation_tracker", "categories", "list", includeInactive] as const,
      detail: (id: string) => ["deviation_tracker", "categories", "detail", id] as const,
    },
    glpSubsections: {
      all:    () => ["deviation_tracker", "glp-subsections"] as const,
      list:   (includeInactive: boolean) => ["deviation_tracker", "glp-subsections", "list", includeInactive] as const,
      detail: (id: string) => ["deviation_tracker", "glp-subsections", "detail", id] as const,
    },
    analyticsTrend:    (p: object) => ["deviation_tracker", "analytics", "trend", p] as const,
    topProblemAreas:   (p: object) => ["deviation_tracker", "analytics", "top-problem-areas", p] as const,
    dashboard:         () => ["deviation_tracker", "dashboard"] as const,
  },

  environmental: {
    devices: {
      all:          () => ["environmental", "devices"] as const,
      list:         (p: object) => ["environmental", "devices", "list", p] as const,
      detail:       (id: string) => ["environmental", "devices", "detail", id] as const,
      // Sub-resources key UNDER the device id, so invalidating one logger's
      // room history does not drop every other logger's cached series.
      assignments:  (id: string) => ["environmental", "devices", id, "assignments"] as const,
      backfillJobs: (id: string) => ["environmental", "devices", id, "backfill-jobs"] as const,
    },
    readings: {
      all:    () => ["environmental", "readings"] as const,
      series: (p: object) => ["environmental", "readings", "series", p] as const,
      latest: (p: object) => ["environmental", "readings", "latest", p] as const,
      table:  (p: object) => ["environmental", "readings", "table", p] as const,
    },
    thresholds: {
      all:    () => ["environmental", "thresholds"] as const,
      list:   (p: object) => ["environmental", "thresholds", "list", p] as const,
      detail: (id: string) => ["environmental", "thresholds", "detail", id] as const,
    },
    alarms: {
      all:    () => ["environmental", "alarms"] as const,
      list:   (p: object) => ["environmental", "alarms", "list", p] as const,
      detail: (id: string) => ["environmental", "alarms", "detail", id] as const,
    },
    dashboard: () => ["environmental", "dashboard"] as const,
  },

  aiAssistant: {
    conversations: {
      all:    () => ["ai-assistant", "conversations"] as const,
      list:   (p: object) => ["ai-assistant", "conversations", "list", p] as const,
      detail: (id: string) => ["ai-assistant", "conversations", "detail", id] as const,
    },
    providers:      () => ["ai-assistant", "providers"] as const,
    pendingActions: () => ["ai-assistant", "pending-actions"] as const,
    usage:          (p: object) => ["ai-assistant", "usage", p] as const,
    context:        (path: string | null) => ["ai-assistant", "context", path] as const,
    digest:         () => ["ai-assistant", "digest"] as const,
    draft:          (id: string) => ["ai-assistant", "draft", id] as const,
    memories:       () => ["ai-assistant", "memories"] as const,
    preferences:    () => ["ai-assistant", "preferences"] as const,
    settings:       () => ["ai-assistant", "settings"] as const,
  },

  supplyOrdering: {
    all:     () => ["supply-ordering"] as const,
    list:    (p: object) => ["supply-ordering", "requests", "list", p] as const,
    counts:  (p: object) => ["supply-ordering", "requests", "counts", p] as const,
    detail:  (id: string) => ["supply-ordering", "requests", "detail", id] as const,
    prefill: (p: object) => ["supply-ordering", "requests", "prefill", p] as const,
    studyExpenses: (p: object) => ["supply-ordering", "study-expenses", "list", p] as const,
    studyExpense:  (id: string) => ["supply-ordering", "study-expenses", "detail", id] as const,
    animalOrders:  (p: object) => ["supply-ordering", "animal-orders", p] as const,
    animalOrderCounts: (p: object) => ["supply-ordering", "animal-orders", "counts", p] as const,
    animalOrder:   (id: string) => ["supply-ordering", "animal-orders", "detail", id] as const,
    animalStudyDefaults: (id: string) => ["supply-ordering", "animal-orders", "study-defaults", id] as const,
    productSuggestion: (id: string) => ["supply-ordering", "animal-orders", "product-suggestion", id] as const,
  },
  documentManagement: {
    all:              () => ["document_management"] as const,
    contract:         () => ["document_management", "contract"] as const,
    sample:           (discriminator: string, recordId: string) => ["document_management", "sample", discriminator, recordId] as const,
    templates:        (p: object) => ["document_management", "templates", p] as const,
    studySummary:     (id: string) => ["document_management", "exports", "study", id] as const,
    deviationSummary: (id: string) => ["document_management", "exports", "deviation", id] as const,
  },
  school: {
    all:          () => ["school"] as const,
    dashboard:    () => ["school", "dashboard"] as const,
    profile:      () => ["school", "profile"] as const,
    years:        () => ["school", "academic-years"] as const,
    year:         (id: string) => ["school", "academic-years", id] as const,
    gradeLevels:  (includeInactive: boolean) => ["school", "grade-levels", includeInactive] as const,
    programmes: {
      all:    () => ["school", "programmes"] as const,
      list:   (q: string) => ["school", "programmes", "list", q] as const,
      detail: (id: string) => ["school", "programmes", "detail", id] as const,
    },
    subjects: {
      all:     () => ["school", "subjects"] as const,
      list:    (p: object) => ["school", "subjects", "list", p] as const,
      detail:  (id: string) => ["school", "subjects", "detail", id] as const,
      options: () => ["school", "subjects", "options"] as const,
    },
    teachers: {
      all:       () => ["school", "teachers"] as const,
      list:      (p: object) => ["school", "teachers", "list", p] as const,
      options:   () => ["school", "teachers", "options"] as const,
      employees: (q: string) => ["school", "teachers", "employees", q] as const,
      times:     (teacherId: string) => ["school", "teachers", "times", teacherId] as const,
    },
    students: {
      all:     () => ["school", "students"] as const,
      list:    (p: object) => ["school", "students", "list", p] as const,
      detail:  (id: string) => ["school", "students", "detail", id] as const,
      options: (p: object) => ["school", "students", "options", p] as const,
      photo:   (id: string, size: string, version: string) =>
        ["school", "students", "photo", id, size, version] as const,
    },
    guardians: {
      all:  () => ["school", "guardians"] as const,
      list: (p: object) => ["school", "guardians", "list", p] as const,
    },
    classes: {
      all:      () => ["school", "classes"] as const,
      list:     (p: object) => ["school", "classes", "list", p] as const,
      detail:   (id: string) => ["school", "classes", "detail", id] as const,
      options:  (p: object) => ["school", "classes", "options", p] as const,
      students: (id: string, includePast: boolean) =>
        ["school", "classes", "students", id, includePast] as const,
    },
    periods:      () => ["school", "periods"] as const,
    periodPresets: () => ["school", "periods", "presets"] as const,
    setupPresets: (kind: string, yearId: string) => ["school", "presets", kind, yearId] as const,
    rooms: {
      all:     () => ["school", "rooms"] as const,
      list:    (p: object) => ["school", "rooms", "list", p] as const,
      /** Room names for the lesson pickers (register + typed rooms). */
      options: (p: object) => ["school", "rooms", "options", p] as const,
    },
    closures: {
      all:  () => ["school", "closures"] as const,
      list: (p: object) => ["school", "closures", "list", p] as const,
    },
    electives: {
      all:     () => ["school", "electives"] as const,
      class:   (classId: string) => ["school", "electives", "class", classId] as const,
      student: (studentId: string) => ["school", "electives", "student", studentId] as const,
    },
    timetable: {
      all:  () => ["school", "timetable"] as const,
      view: (p: object) => ["school", "timetable", "view", p] as const,
      mine: (termId: string) => ["school", "timetable", "mine", termId] as const,
      generateCheck: (termId: string, p: object) =>
        ["school", "timetable", "generate", termId, "check", p] as const,
      generateRun: (termId: string) => ["school", "timetable", "generate", termId, "run"] as const,
    },
    yearEnd: {
      all:        () => ["school", "year-end"] as const,
      classes:    (from: string, to: string) => ["school", "year-end", "classes", from, to] as const,
      timetables: (from: string, to: string) => ["school", "year-end", "timetables", from, to] as const,
      promotion:  (from: string, to: string) => ["school", "year-end", "promotion", from, to] as const,
    },
  },
  attendance: {
    all:            () => ["attendance"] as const,
    day:            (date: string) => ["attendance", "day", date] as const,
    sheet:          (classId: string, date: string) => ["attendance", "sheet", classId, date] as const,
    registers: {
      all:  () => ["attendance", "registers"] as const,
      list: (p: object) => ["attendance", "registers", "list", p] as const,
    },
    classSummary:   (p: object) => ["attendance", "summary", "class", p] as const,
    studentSummary: (p: object) => ["attendance", "summary", "student", p] as const,
    settings:       () => ["attendance", "settings"] as const,
    lessons:        (p: object) => ["attendance", "lessons", p] as const,
    lessonSheet:    (classId: string, periodId: string, date: string) =>
      ["attendance", "lesson-sheet", classId, periodId, date] as const,
    lessonRegisters: {
      all:  () => ["attendance", "lesson-registers"] as const,
      list: (p: object) => ["attendance", "lesson-registers", "list", p] as const,
    },
    lessonsMissed:   (p: object) => ["attendance", "reports", "lessons-missed", p] as const,
    unmarkedLessons: (p: object) => ["attendance", "reports", "unmarked", p] as const,
  },
  exams: {
    all:              () => ["exams"] as const,
    dashboard:        (termId?: string) => ["exams", "dashboard", termId ?? null] as const,
    settings:         () => ["exams", "settings"] as const,
    assessmentTypes:  (includeInactive = false) => ["exams", "assessment-types", includeInactive] as const,
    scales: {
      all:    () => ["exams", "scales"] as const,
      list:   () => ["exams", "scales", "list"] as const,
      detail: (id: string) => ["exams", "scales", "detail", id] as const,
    },
    commentTemplates: (p: object = {}) => ["exams", "comment-templates", p] as const,
    classSubjects:    (p: object) => ["exams", "class-subjects", p] as const,
    assessments: {
      all:    () => ["exams", "assessments"] as const,
      list:   (p: object) => ["exams", "assessments", "list", p] as const,
      detail: (id: string) => ["exams", "assessments", "detail", id] as const,
    },
    sheet:            (classSubjectId: string, termId: string) => ["exams", "sheet", classSubjectId, termId] as const,
    broadsheet:       (classId: string, termId: string) => ["exams", "broadsheet", classId, termId] as const,
    studentResults:   (p: object) => ["exams", "student-results", p] as const,
    reportSets: {
      all:    () => ["exams", "report-sets"] as const,
      list:   (p: object) => ["exams", "report-sets", "list", p] as const,
      detail: (id: string) => ["exams", "report-sets", "detail", id] as const,
    },
    timetables: {
      all:          () => ["exams", "timetables"] as const,
      list:         (p: object) => ["exams", "timetables", "list", p] as const,
      detail:       (id: string) => ["exams", "timetables", "detail", id] as const,
      classOptions: (id: string, subjectId: string) => ["exams", "timetables", "class-options", id, subjectId] as const,
    },
  },
  fees: {
    all:             () => ["fees"] as const,
    dashboard:       (termId?: string) => ["fees", "dashboard", termId ?? null] as const,
    settings:        () => ["fees", "settings"] as const,
    journalOptions:  (kind?: string) => ["fees", "journal-options", kind ?? null] as const,
    incomeAccounts:  () => ["fees", "income-accounts"] as const,
    paymentJournals: () => ["fees", "payment-journals"] as const,
    items:           (p: object = {}) => ["fees", "items", p] as const,
    structures: {
      all:    () => ["fees", "structures"] as const,
      list:   (p: object) => ["fees", "structures", "list", p] as const,
      detail: (id: string) => ["fees", "structures", "detail", id] as const,
      copyYear: (from: string, to: string) => ["fees", "structures", "copy-year", from, to] as const,
    },
    students: {
      all:       () => ["fees", "students"] as const,
      list:      (p: object) => ["fees", "students", "list", p] as const,
      detail:    (id: string) => ["fees", "students", "detail", id] as const,
      options:   (id: string, yearId?: string) => ["fees", "students", "options", id, yearId ?? null] as const,
      reminders: (id: string) => ["fees", "students", "reminders", id] as const,
    },
    billingPreview: (p: object) => ["fees", "billing-preview", p] as const,
    bills: {
      all:    () => ["fees", "bills"] as const,
      list:   (p: object) => ["fees", "bills", "list", p] as const,
      detail: (id: string) => ["fees", "bills", "detail", id] as const,
    },
    receipts: {
      all:    () => ["fees", "receipts"] as const,
      list:   (p: object) => ["fees", "receipts", "list", p] as const,
      detail: (id: string) => ["fees", "receipts", "detail", id] as const,
    },
    outstanding: (p: object) => ["fees", "outstanding", p] as const,
    collections: (p: object) => ["fees", "collections", p] as const,
    reminders:   (p: object) => ["fees", "reminders", p] as const,
    online: {
      all:      () => ["fees", "online"] as const,
      settings: () => ["fees", "online", "settings"] as const,
      options:  () => ["fees", "online", "options"] as const,
      summary:  () => ["fees", "online", "summary"] as const,
      list:     (p: object) => ["fees", "online", "list", p] as const,
      detail:   (id: string) => ["fees", "online", "detail", id] as const,
      payouts:  (p: object) => ["fees", "online", "payouts", p] as const,
      recorded: (p: object) => ["fees", "online", "recorded", p] as const,
      payoutJournals: () => ["fees", "online", "payout-journals"] as const,
    },
  },
  payroll: {
    all:      () => ["payroll"] as const,
    settings: () => ["payroll", "settings"] as const,
    options:  () => ["payroll", "options"] as const,
    bandSets: {
      all:    () => ["payroll", "band-sets"] as const,
      list:   () => ["payroll", "band-sets", "list"] as const,
      detail: (id: string) => ["payroll", "band-sets", "detail", id] as const,
    },
    profiles: {
      all:             () => ["payroll", "profiles"] as const,
      list:            (p: object) => ["payroll", "profiles", "list", p] as const,
      detail:          (id: string) => ["payroll", "profiles", "detail", id] as const,
    },
    runs: {
      all:     () => ["payroll", "runs"] as const,
      list:    (p: object) => ["payroll", "runs", "list", p] as const,
      detail:  (id: string) => ["payroll", "runs", "detail", id] as const,
      payslip: (runId: string, payslipId: string) => ["payroll", "runs", "payslip", runId, payslipId] as const,
    },
  },
  maintenance: {
    equipment: {
      all:     () => ["maintenance", "equipment"] as const,
      list:    (p: object) => ["maintenance", "equipment", "list", p] as const,
      detail:  (id: string) => ["maintenance", "equipment", "detail", id] as const,
      options: (p: object) => ["maintenance", "equipment", "options", p] as const,
    },
    requests: {
      all:      () => ["maintenance", "requests"] as const,
      list:     (p: object) => ["maintenance", "requests", "list", p] as const,
      detail:   (id: string) => ["maintenance", "requests", "detail", id] as const,
      calendar: (p: object) => ["maintenance", "requests", "calendar", p] as const,
    },
    categories: () => ["maintenance", "categories"] as const,
    teams:      (includeInactive?: boolean) => ["maintenance", "teams", includeInactive] as const,
    stages:     () => ["maintenance", "stages"] as const,
    dashboard:  () => ["maintenance", "dashboard"] as const,
    settings:   () => ["maintenance", "settings"] as const,
  },
  veterinary: {
    cases: {
      all:    () => ["veterinary", "cases"] as const,
      list:   (p: object) => ["veterinary", "cases", "list", p] as const,
      detail: (id: string) => ["veterinary", "cases", "detail", id] as const,
      notes:  (id: string) => ["veterinary", "cases", "notes", id] as const,
      plans:  (id: string) => ["veterinary", "cases", "plans", id] as const,
    },
    planDoses:     (id: string) => ["veterinary", "cases", "plan-doses", id] as const,
    doseBoard:     (p: object) => ["veterinary", "doses", "board", p] as const,
    observations: {
      all:  () => ["veterinary", "observations"] as const,
      list: (p: object) => ["veterinary", "observations", "list", p] as const,
    },
    rounds: {
      all:    () => ["veterinary", "rounds"] as const,
      list:   (day: string, q = "") => ["veterinary", "rounds", "list", day, q] as const,
      detail: (id: string) => ["veterinary", "rounds", "detail", id] as const,
    },
    animals: {
      options: (p: object) => ["veterinary", "animals", "options", p] as const,
      summary: (id: string) => ["veterinary", "animals", "summary", id] as const,
      history: (id: string) => ["veterinary", "animals", "history", id] as const,
      scores:  (id: string) => ["veterinary", "animals", "scores", id] as const,
      records: (id: string, kind: string) => ["veterinary", "animals", "records", id, kind] as const,
      recordTypes: (id: string) => ["veterinary", "animals", "record-types", id] as const,
    },
    endpointWatch: (q = "") => ["veterinary", "endpoint-watch", q] as const,
    dashboard:     () => ["veterinary", "dashboard"] as const,
    report:        (p: object) => ["veterinary", "report", p] as const,
    careTypes:     (includeInactive?: boolean, q = "") => ["veterinary", "care-types", !!includeInactive, q] as const,
    signs:         (includeInactive?: boolean, q = "") => ["veterinary", "signs", !!includeInactive, q] as const,
    roundRooms:    (q = "") => ["veterinary", "round-rooms", q] as const,
    settings:      () => ["veterinary", "settings"] as const,
    vets:          () => ["veterinary", "vets"] as const,
    rooms:         () => ["veterinary", "rooms"] as const,
    studies:       (q: string) => ["veterinary", "studies", q] as const,
    medicines:     (q: string) => ["veterinary", "medicines", q] as const,
    locations:     (q: string) => ["veterinary", "locations", q] as const,
  },
  documentLibrary: {
    all:      () => ["document-library"] as const,
    tree:     () => ["document-library", "tree"] as const,
    folders:  {
      all:    () => ["document-library", "folders"] as const,
      detail: (id: string) => ["document-library", "folders", "detail", id] as const,
      access: (id: string) => ["document-library", "folders", "access", id] as const,
    },
    groups:   (q: string) => ["document-library", "groups", q] as const,
    record:   (resModel: string, resId: string) =>
      ["document-library", "record", resModel, resId] as const,
    tags:     () => ["document-library", "tags"] as const,
    limits:   () => ["document-library", "limits"] as const,
    settings: () => ["document-library", "settings"] as const,
    documents: {
      all:       () => ["document-library", "documents"] as const,
      list:      (p: object) => ["document-library", "documents", "list", p] as const,
      detail:    (id: string) => ["document-library", "documents", "detail", id] as const,
      accessLog: (id: string, page: number) =>
        ["document-library", "documents", "access-log", id, page] as const,
    },
  },
  website: {
    all:        () => ["website"] as const,
    site:       () => ["website", "site"] as const,
    dashboard:  () => ["website", "dashboard"] as const,
    preview:    () => ["website", "preview"] as const,
    sources:    () => ["website", "sources"] as const,
    domains:    () => ["website", "domains"] as const,
    nav:        () => ["website", "nav"] as const,
    redirects: {
      all:  () => ["website", "redirects"] as const,
      list: (p: object) => ["website", "redirects", "list", p] as const,
    },
    media: {
      all:    () => ["website", "media"] as const,
      list:   (p: object) => ["website", "media", "list", p] as const,
      detail: (id: string) => ["website", "media", "detail", id] as const,
    },
    pages: {
      all:       () => ["website", "pages"] as const,
      list:      (p: object) => ["website", "pages", "list", p] as const,
      options:   () => ["website", "pages", "options"] as const,
      templates: () => ["website", "pages", "templates"] as const,
      detail:    (id: string) => ["website", "pages", "detail", id] as const,
      versions:  (id: string) => ["website", "pages", "versions", id] as const,
      version:   (id: string, versionId: string) => ["website", "pages", "version", id, versionId] as const,
    },
    posts: {
      all:    () => ["website", "posts"] as const,
      list:   (p: object) => ["website", "posts", "list", p] as const,
      detail: (id: string) => ["website", "posts", "detail", id] as const,
    },
    events: {
      all:    () => ["website", "events"] as const,
      list:   (p: object) => ["website", "events", "list", p] as const,
      detail: (id: string) => ["website", "events", "detail", id] as const,
    },
    forms: {
      all:     () => ["website", "forms"] as const,
      list:    (p: object) => ["website", "forms", "list", p] as const,
      options: () => ["website", "forms", "options"] as const,
      detail:  (id: string) => ["website", "forms", "detail", id] as const,
    },
    submissions: {
      all:    () => ["website", "submissions"] as const,
      list:   (p: object) => ["website", "submissions", "list", p] as const,
      detail: (id: string) => ["website", "submissions", "detail", id] as const,
    },
  },
  admissions: {
    all:      () => ["admissions"] as const,
    settings: () => ["admissions", "settings"] as const,
    options:  () => ["admissions", "options"] as const,
    classes:  (yearId: string | null) => ["admissions", "classes", yearId] as const,
    applications: {
      all:    () => ["admissions", "applications"] as const,
      list:   (p: object) => ["admissions", "applications", "list", p] as const,
      board:  (p: object) => ["admissions", "applications", "board", p] as const,
      counts: () => ["admissions", "applications", "counts"] as const,
      detail: (id: string) => ["admissions", "applications", "detail", id] as const,
    },
  },
  portal: {
    all: () => ["portal"] as const,
    accounts: {
      all:  () => ["portal", "accounts"] as const,
      list: (p: object) => ["portal", "accounts", "list", p] as const,
    },
    studentAccess:  (id: string) => ["portal", "accounts", "student", id] as const,
    guardianAccess: (id: string) => ["portal", "accounts", "guardian", id] as const,
    announcements: {
      all:    () => ["portal", "announcements"] as const,
      list:   (p: object) => ["portal", "announcements", "list", p] as const,
      detail: (id: string) => ["portal", "announcements", "detail", id] as const,
    },
    family: {
      all:        () => ["portal", "family"] as const,
      me:         () => ["portal", "family", "me"] as const,
      overview:   (id: string) => ["portal", "family", "overview", id] as const,
      attendance: (id: string) => ["portal", "family", "attendance", id] as const,
      reports:    (id: string) => ["portal", "family", "reports", id] as const,
      fees:       (id: string) => ["portal", "family", "fees", id] as const,
      payOptions: (id: string) => ["portal", "family", "pay-options", id] as const,
      payment:    (ref: string) => ["portal", "family", "payment", ref] as const,
      timetable:  (id: string) => ["portal", "family", "timetable", id] as const,
      exams:      (id: string) => ["portal", "family", "exams", id] as const,
      termDates:  () => ["portal", "family", "term-dates"] as const,
      announcements: (p: object) => ["portal", "family", "announcements", p] as const,
      announcement:  (id: string) => ["portal", "family", "announcement", id] as const,
    },
  },
  tenants: {
    all: () => ["tenants"] as const,
    schools: {
      all:    () => ["tenants", "schools"] as const,
      list:   (p: object) => ["tenants", "schools", "list", p] as const,
      detail: (id: string) => ["tenants", "schools", "detail", id] as const,
    },
    plans: {
      all:    () => ["tenants", "plans"] as const,
      list:   (p: object) => ["tenants", "plans", "list", p] as const,
      detail: (id: string) => ["tenants", "plans", "detail", id] as const,
    },
    settings: () => ["tenants", "settings"] as const,
    my:       () => ["tenants", "my"] as const,
  },
};
