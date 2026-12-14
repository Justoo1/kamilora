# Payroll RBAC.
#
# The permission app is ``hr_payroll`` and its three group names are the ones
# Employees declared before payroll existed: group names are database
# identifiers (users already hold them), so they move here unchanged. The
# Employees launcher card lists ``hr_payroll`` as a sub-app, and
# ``hr/permissions.py`` OPENS_WITH still names it, so a payroll grant opens
# the Employees module's read-only companions as before.
#
# Verbs:
#   read       see pay runs, payslips, pay profiles, settings, tax bands and
#              the run reports (PAYE schedule, SSNIT, bank list)
#   create     add pay profiles and pay runs
#   update     edit pay profiles and a draft run's pay date and notes
#   compute    work out (or again) a draft run's payslips
#   delete     delete pay profiles and draft or cancelled runs; cancel a run
#   configure  payroll settings (rates, accounts, journal) and PAYE tax bands
#   post       post a run to accounting; email payslips
#   pay        mark a posted run paid
#   reopen     take a posted or paid run back to draft (with a reason)
#
#   Payroll User     e.g. a manager who looks things up
#   Payroll Manager  prepares the month: profiles, runs, payslips
#   Payroll Admin    the accountant: posts, pays, reopens, configures

APP_PERMISSIONS = {
    "hr_payroll": {
        "Payroll Admin": [
            "read",
            "create",
            "update",
            "compute",
            "delete",
            "configure",
            "post",
            "pay",
            "reopen",
        ],
        "Payroll Manager": ["read", "create", "update", "compute"],
        "Payroll User": ["read"],
    },
}

# Pay profiles belong to employees: the pages link to the employee and the
# Employees app's screens open with them. Read-only, as every companion is.
COMPANION_GROUPS = [
    ("hr_employees", "Employee User"),
]

#: Every verb this module recognises.
PAYROLL_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["hr_payroll"].values() for verb in verbs
)
