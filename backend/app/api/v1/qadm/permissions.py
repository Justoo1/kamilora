# QADM RBAC — ONE app, a short base ladder, and narrow standalone add-ons.
#
# Follows the same collapse sop_tracker already went through (see
# sop_tracker/permissions.py): a QA auditor who logs a finding is usually the
# same person who later reviews the CAPA it spawns and dispositions the
# deviation that fed it — splitting Audit/Findings/CAPA/Deviation into
# separate apps would recreate the exact "which menu is this role missing"
# bug that collapse fixed. Document Format is the one sub-area with a
# genuinely different actor population (Document Management staff, Study
# Directors), so it gets narrow standalone add-ons instead of its own app —
# the same trick sop_tracker uses for "SOP Configuration Admin".
#
# Because everything is one app, `require_permission` unions verbs across all
# of a caller's groups.
#
# Verbs:
#   read                  broad read across audits, findings, report
#                          productions, capa, deviations
#   create_audit / update_audit / delete_audit
#   manage_findings       log findings, open->in_progress->disposition_pending
#   dispose_finding       disposition_pending->closed (signs)
#   qa_review             draft->qa_action, qa_action->sd_action, hold/cancel
#                          of an audit
#   sd_review             sd_action->completed of an audit (signs)
#   report_dm_action      draft->dm_action, dm_action->qa_action of a report
#                          production; edit own checklist tasks   [Phase 3]
#   report_qa_action      qa_action->sd_action, hold/cancel of a report
#                          production                              [Phase 3]
#   report_sd_action      sd_action->completed of a document format (signs)
#                                                                   [Phase 3]
#   capa_manage           draft..pending_effectiveness_check, cancel, reopen;
#                         also spawns a CAPA from a finding/deviation
#   capa_close            pending_effectiveness_check->closed (signs)
#   capa_action_update    update own assigned qadm_capa_action rows only
#   deviation_report      create (raise) a deviation/NCR only
#   deviation_investigate draft->investigation->disposition_pending, cancel
#   deviation_disposition disposition_pending->closed (signs)
#   configure             audit type/in-life audit type catalogs, report
#                          format type/task-template catalog, finding
#                          classification lookups
#   archive                hard admin verbs
APP_PERMISSIONS = {
    "qadm": {
        # ── Base ladder — grant exactly one ────────────────────────────────
        "QA Auditor": [
            "read",
            "create_audit",
            "update_audit",
            "manage_findings",
            "qa_review",
            "capa_manage",
            "deviation_investigate",
        ],
        "QA Lead": [
            "read",
            "create_audit",
            "update_audit",
            "manage_findings",
            "qa_review",
            "sd_review",
            "dispose_finding",
            "report_qa_action",
            "report_sd_action",
            "capa_manage",
            "capa_close",
            "deviation_investigate",
            "deviation_disposition",
            "configure",
        ],
        "Quality Admin": [
            "read",
            "create_audit",
            "update_audit",
            "delete_audit",
            "manage_findings",
            "qa_review",
            "sd_review",
            "dispose_finding",
            "report_dm_action",
            "report_qa_action",
            "report_sd_action",
            "capa_manage",
            "capa_close",
            "deviation_report",
            "deviation_investigate",
            "deviation_disposition",
            "configure",
            "archive",
        ],
        # ── Add-ons — standalone, no base ladder required ──────────────────
        # Each carries `read` too, the same lesson sop_tracker's add-ons
        # already learned: a verb with no way to see what it acts on is not
        # usable standalone (`Reading Admin` needed `read` for the same
        # reason — see sop_tracker/permissions.py).
        "Report Production DM": ["read", "report_dm_action"],
        "Report Production QA": ["read", "report_qa_action"],
        "Report Production SD": ["read", "report_sd_action"],
        "CAPA Action Owner": ["read", "capa_action_update"],
        "Deviation Reporter": ["read", "deviation_report"],
    },
}

# Companion groups (core/permissions.py): an audit names a partner and a
# study, and its files live in the Document Library.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
    ("study_radar", "Guest"),
    # Opens the Document Library, where every QADM record keeps its files.
    # Read-only, as companions must be: what a QADM user may do in the
    # Quality Assurance folders is that folder's own access (document_links).
    ("document_library", "Document Reader"),
]
