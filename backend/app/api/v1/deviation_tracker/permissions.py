# Deviation Tracker RBAC — one collapsed app, a short base ladder (ERP-604).
#
# Standalone from ``qadm`` — see docs/JIRA_DEVIATION_TRACKER_SPRINTS.md's
# "Relationship to qadm" section. This ladder's shape otherwise follows the
# same lesson qadm/sop_tracker already learned: a QA reviewer who investigates
# a deviation is usually the same person who later disposes it and manages
# the CAPA it spawns — splitting Deviation/CAPA/Configuration into separate
# apps would recreate the "which menu is this role missing" bug that
# collapse fixed elsewhere.
#
# Verbs:
#   read                    broad read across deviations and capas
#   deviation_report        create (raise) a deviation/NCR only
#   deviation_investigate   draft->in_progress->reviewed, author-sign, cancel
#   deviation_review        in_progress->reviewed (signs)              [Sprint 2]
#   deviation_final_sign    author_signed->completed (signs)           [Sprint 2]
#   deviation_edit_severity change severity after creation             [Sprint 4]
#   capa_manage             CAPA CRUD, draft..completed, spawn from deviation [Sprint 3]
#   capa_close              verified->closed (signs)                  [Sprint 3]
#   capa_action_update      update own assigned dvt_capa_action rows only [Sprint 3]
#   configure               category / GLP subsection catalogs
#   archive                 hard admin verbs
APP_PERMISSIONS = {
    "deviation_tracker": {
        # ── Base ladder — grant exactly one ────────────────────────────────
        "Deviation Reporter": [
            "read",
            "deviation_report",
        ],
        "Deviation Investigator": [
            "read",
            "deviation_report",
            "deviation_investigate",
        ],
        "QA Reviewer": [
            "read",
            "deviation_report",
            "deviation_investigate",
            "deviation_review",
            "deviation_final_sign",
            "deviation_edit_severity",
            "capa_manage",
        ],
        "Deviation Admin": [
            "read",
            "deviation_report",
            "deviation_investigate",
            "deviation_review",
            "deviation_final_sign",
            "deviation_edit_severity",
            "capa_manage",
            "capa_close",
            "configure",
            "archive",
        ],
        # ── Add-ons — standalone, no base ladder required ──────────────────
        "CAPA Action Owner": ["read", "capa_action_update"],
    },
}
