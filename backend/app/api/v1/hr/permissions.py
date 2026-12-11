APP_PERMISSIONS = {
    "hr_employees": {
        "Employee Admin": [
            "read",
            "create",
            "update",
            "delete",
            "seepersonaldata",
            "sign_org_chart",
            # Upload/replace/remove the Employees app's PDF user guide — the
            # platform-wide verb app_guides checks (see facility/permissions.py).
            "configure",
        ],
        # Signing the org chart is deliberately Admin-only (plus system
        # admins, who bypass all permission checks) — not every manager.
        "Employee Manager": [
            "read",
            "create",
            "update",
            "seepersonaldata",
        ],
        "Employee User": ["read"],
        # The only people (with system admins) who may filter the register for
        # inactive employees — Status is Inactive, or a status filter that
        # would otherwise bring them back. Held on its own, not by Employee
        # Admin: it is a separate grant. Opening the module brings Employee
        # User with it (COMPANION_GROUPS), so this group needs no `read`.
        "Employee Inactive Viewer": ["view_inactive"],
    },
    "hr_departments": {
        "Department Admin": ["read", "create", "update", "delete"],
        "Department Manager": ["read", "create", "update"],
        "Department User": ["read"],
    },
    "hr_payroll": {
        "Payroll Admin": ["read", "create", "update", "delete"],
        "Payroll Manager": ["read", "create", "update"],
        "Payroll User": ["read"],
    },
    "hr_time_off": {
        "Time Off Admin": ["read", "create", "update", "delete"],
        "Time Off Manager": ["read", "create", "update"],
        "Time Off User": ["read"],
    },
    "hr_configuration": {
        "Configuration Admin": ["read", "create", "update", "delete"],
        "Configuration Manager": ["read", "create", "update"],
        "Configuration User": ["read"],
    },
    "hr_training_config": {
        "Training Config Admin": ["read", "create", "update", "delete"],
        "Training Config Manager": ["read", "create", "update"],
        "Training Config User": ["read"],
    },
    "hr_training": {
        # Record management only — approving/signing is a separate duty (below).
        "Training Admin": ["read", "create", "update", "delete"],
        "Training Manager": ["read", "create", "update"],
        # Separation of duties: the approver capability for hands-on + sessions
        # (and the approver e-signature) is its own role, held independently of
        # who creates/edits the records. An approver does not get create/edit.
        #
        # Split into two independent tracks (perform vs. train) rather than one
        # combined "Training Approver" — a person competent to sign off that
        # someone can *perform* a skill is not automatically qualified to sign
        # off that they can *train others* in it, and the two are frequently
        # different people. approve_session/sign_approver aren't perform/train-
        # specific, so both track groups carry them — either approver can clear
        # a session or apply the combined e-signature.
        "Training Approver - Perform": [
            "approve_perform",
            "approve_session",
            "sign_approver",
        ],
        "Training Approver - Train": [
            "approve_train",
            "approve_session",
            "sign_approver",
        ],
        # Trainees see ONLY their own records (via the ownership branch of the
        # self-service guards) and can apply their own (employee) signature. They
        # deliberately hold no global `read`, which would expose every employee's
        # training records, CVs and signatures.
        "Trainee": ["sign_employee"],
    },
    # Curriculum records are managed under hr_training (read/create/update/delete),
    # but its approvals are a dedicated, separable duty in their own sub-resource.
    "hr_curriculum": {
        # Same perform/train split as hr_training's Training Approver, for the
        # same reason — see the note there.
        "Curriculum Approver - Perform": ["approve_perform", "sign_approver"],
        "Curriculum Approver - Train": ["approve_train", "sign_approver"],
    },
}

# Every user gets Training Config User automatically — any employee can now
# add their own hands-on/session/curriculum training records (see
# hr_training's self-service create dependency in dependencies.py) and needs
# at least read access to the training catalogs (skills, species, trainings)
# to fill those forms out.
DEFAULT_GROUPS = {
    "hr_training_config": ["Training Config User"],
}

# Any group of these apps opens the Employees module: the same five the
# launcher card lists (apps-registry.ts subAppIds). The training apps are
# left out on purpose, so a Trainee or an approver stays narrow.
OPENS_WITH = [
    "hr_employees",
    "hr_departments",
    "hr_payroll",
    "hr_time_off",
    "hr_configuration",
]

# Every such user also gets these read-only groups, or the module 403s on
# its first screen: the employee list loads departments for its filter, the
# employee form loads job titles, work locations and activity types, the
# Time Off page reads leave. Payroll stays an explicit grant. See
# core/permissions.py (collect_companion_groups) and
# security_groups/services.py for how they are kept in step.
COMPANION_GROUPS = [
    ("hr_employees", "Employee User"),
    ("hr_departments", "Department User"),
    ("hr_configuration", "Configuration User"),
    ("hr_time_off", "Time Off User"),
]
