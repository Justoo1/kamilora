# Verb glossary:
#   read / create / update / delete — base CRUD on reservations & schedule details
#   manage_config   — create/update rooms, floors, room types, amenities, services
#   delete_config   — hard-delete rooms, floors, room types, amenities, services
#                      (the "cannot delete rooms with reservation history" rule is
#                      a row-level business check, not a permission — it applies
#                      regardless of who holds this verb)
#   (no invoice verb — generating an invoice from a reservation is gated on
#    Accounting's own "create" right instead, so only accountants can do it;
#    see dependencies.require_accounting_invoice)
#   configure       — upload/replace/remove the module's PDF user guide; the
#                      platform-wide verb app_guides checks, held by the same
#                      tiers that hold manage_config
#   plan            — study planner: import a reservation's study design, answer
#                      its questions, edit the study model (and, from phase 2,
#                      set dates, plan rooms and staff, apply the plan)
#   approve_plan    — approve a study model (Alf's "Technical Services Approver";
#                      docs/FACILITY_STUDY_PLANNER_DESIGN.md, section 6). The
#                      procedure library is edited with manage_config.
#                      plan also covers general facility work (phase 6): add,
#                      change and retire its tasks, assign people, fill gaps
#                      and publish to calendars.
APP_PERMISSIONS = {
    "facility": {
        "Facility Admin": [
            "read",
            "create",
            "update",
            "delete",
            "manage_config",
            "delete_config",
            "configure",
            "plan",
            "approve_plan",
        ],
        "Facility Manager": [
            "read",
            "create",
            "update",
            "delete",
            "manage_config",
            "configure",
            "plan",
        ],
        "Facility Coordinator": ["read", "create", "update", "plan"],
        "Facility User": ["read"],
        "Facility Plan Approver": ["read", "approve_plan"],
        # The technical pool: who the study planner may put on "no training
        # needed" work and restraint (anyone technical, not management).
        "Facility Technician": ["read"],
        # Who may be put on general facility work (cleaning, checks...), so
        # management isn't booked for cleaning (phase 6, Alf's own pool).
        "Facility Work Staff": ["read"],
    },
}

# Companion groups (core/permissions.py): room responsible and reservation
# pickers list employees and partners. Calendar User is already a default.
COMPANION_GROUPS = [
    ("hr_employees", "Employee User"),
    ("partners", "Contact User"),
]
