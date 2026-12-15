# Admissions RBAC.
#
# Applications to join the school: sent from the public site or entered by
# the office, reviewed, decided, and turned into students.
#
# Verbs:
#   read       see applications and their documents
#   create     enter an application by hand (a family who walked in)
#   update     correct an application, add documents, start reviewing it,
#              record that a family withdrew
#   delete     delete an application that did not become a student
#   decide     offer a place, put on the waiting list, decline, reopen
#   enrol      turn an offered application into a School student
#   configure  open and close admissions, the intake, what the form asks
#
#   Admissions Viewer   e.g. a head of year who reads applications
#   Admissions User     the admissions clerk: day-to-day handling
#   Admissions Manager  the registrar or head: decisions, enrolling, set-up

APP_PERMISSIONS = {
    "admissions": {
        "Admissions Viewer": ["read"],
        "Admissions User": ["read", "create", "update"],
        "Admissions Manager": [
            "read",
            "create",
            "update",
            "delete",
            "decide",
            "enrol",
            "configure",
        ],
    },
}

# An application names a grade level and, when enrolled, a class: the screens
# read those lists from School. Read-only, as every companion is; enrolling
# goes through this module's own route, which calls School's services.
COMPANION_GROUPS = [
    ("school", "School Viewer"),
]

#: Every verb this module recognises, so a typo in a `require_permission` call
#: fails at import rather than 403-ing at runtime.
ADMISSIONS_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["admissions"].values() for verb in verbs
)
