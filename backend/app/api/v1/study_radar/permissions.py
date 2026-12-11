# Study Radar RBAC — ONE app, a verb ladder, and one opt-in add-on.
#
# The legacy module defined seventeen groups across a single Odoo module. They
# are preserved below as named roles, but they all grant verbs on one app rather
# than on several.
#
# That choice follows this repo's own history. `sop_tracker/permissions.py`
# records that its four-sub-app split "only ever produced cross-app 403s for
# things a single role obviously should do", and was collapsed into exactly this
# shape. Study Radar has the same problem in a larger form: a Study Coordinator
# touches milestones, schedule visibility and attachments in one sitting, and a
# Study Director reads financials while approving a report.
#
# Because everything is one app, `require_permission` unions verbs across all of
# a caller's groups. That is what makes "Study Costing + Milestone Manager" a
# real, working combination with no new group.
#
# FIELD-LEVEL RESTRICTION (spec 8) is a verb, not an app. `view_financials`
# decides whether the financials block is serialised onto the study aggregate at
# all — the server omits it rather than sending it for the client to hide. The
# legacy system's Accounting tab was visible only to Study Costing and Study
# Director, and that is the behaviour this reproduces.
#
# Verbs:
#   read                      see studies, milestones, substances, schedules
#   create / update / delete  study CRUD
#   configure                 reference data, statuses, activities, templates
#   manage_pipeline           pre-award state changes (new -> won -> uninitiated)
#   manage_operations         in-life state changes, and cancellation
#   quality_review            release an unaudited draft as a draft report
#   approve_report            approve the final report (signed)
#   archive_study             move a study to Archived, from any open state
#   manage_milestones         create/edit/delete milestones and dependencies
#   record_milestone_actuals  set actual start/completion only — the verb for
#                             bench roles who work on a study but do not own it
#   request_date_change       raise a milestone date-change request
#   approve_date_change       decide one
#   delete_milestone          add-on: delete a milestone (legacy "Can Delete
#                             Milestone" was its own group for exactly this)
#   view_financials           see study value, revenue and invoice schedules
#   manage_costing            edit costing assumptions, resync the base value
#   manage_invoice_schedule   edit schedule containers, trigger invoicing
#   manage_attachments        upload/supersede study documents
#   bulk_operations           run a bulk milestone/status/schedule change
#   run_reports               enqueue a report run
#   manage_report_runs        cancel or delete someone else's run
#   sign                      apply a 21 CFR Part 11 electronic signature
#   manage_animal_groups      dosing groups on a study
#   manage_substances         link/unlink an existing Substance Tracker
#                             register row to this study (2026-10-19)
#
# The substance REGISTER itself (receiving, weighing, chain of custody) still
# lives entirely in its own app, `substance_tracker`, with its own groups and
# its own `create`/`update`/`delete` verbs — nothing here grants any of that.
# `manage_substances` only covers the many-to-many link between a study and a
# substance that already exists, because requiring a Study Coordinator to also
# hold a Pharmacy group just to book an existing test article onto their own
# study produced exactly the cross-app 403s this file's own intro warns about.
#
# There is no `export_audit` verb. A study's history is its Chatter thread, and
# Chatter grants thread access from the parent record's own `read` -- anyone who
# can open a study can read what happened to it.

APP_PERMISSIONS = {
    "study_radar": {
        "Study Technician": [
            "read",
            "record_milestone_actuals",
        ],
        "Study Coordinator": [
            "read",
            "create",
            "update",
            "manage_operations",
            "manage_milestones",
            "record_milestone_actuals",
            "request_date_change",
            "manage_attachments",
            "manage_animal_groups",
            "manage_substances",
        ],
        "Study Director": [
            "read",
            "update",
            "view_financials",
            "manage_operations",
            "manage_milestones",
            "record_milestone_actuals",
            "approve_date_change",
            "approve_report",
            "sign",
            "manage_animal_groups",
            "manage_substances",
        ],
        "Study Admin": [
            "read",
            "create",
            "update",
            "delete",
            "configure",
            "manage_pipeline",
            "manage_operations",
            "quality_review",
            "approve_report",
            "archive_study",
            "manage_milestones",
            "record_milestone_actuals",
            "request_date_change",
            "approve_date_change",
            "delete_milestone",
            "view_financials",
            "manage_costing",
            "manage_invoice_schedule",
            "manage_attachments",
            "bulk_operations",
            "run_reports",
            "manage_report_runs",
            "sign",
            "manage_animal_groups",
            "manage_substances",
        ],
        "Study Costing": [
            "read",
            "view_financials",
            "manage_costing",
            "manage_attachments",
        ],
        "Invoice Schedule Manager": [
            "read",
            "view_financials",
            "manage_invoice_schedule",
            "run_reports",
        ],
        "Quality Assurance": [
            "read",
            "quality_review",
            "sign",
        ],
        "Document Management": [
            "read",
            "manage_attachments",
        ],
        "Necropsy": ["read", "record_milestone_actuals"],
        "Formulations": ["read", "record_milestone_actuals"],
        "Analytical": ["read", "record_milestone_actuals"],
        "Milestone Manager": [
            "read",
            "manage_milestones",
            "record_milestone_actuals",
            "approve_date_change",
            "bulk_operations",
        ],
        "Archivist": ["read", "archive_study"],
        "Master Schedule Reviewer": ["read", "run_reports"],
        "Accounting Reviewer": ["read", "view_financials", "run_reports"],
        "Guest": ["read"],
        # Add-on. Stacks on any base role, because verbs union across groups.
        "Can Delete Milestone": ["delete_milestone"],
    },
}

#: Every verb the module recognises. `dependencies.py` asserts against this so a
#: typo in a require_* binding fails at import rather than 403-ing at runtime.
STUDY_RADAR_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["study_radar"].values() for verb in verbs
)

# Companion groups (core/permissions.py): the sponsor picker and the
# quotation link.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("sales", "Sales Viewer"),
]
