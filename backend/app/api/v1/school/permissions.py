# School RBAC.
#
# One app for the whole education core, so a head teacher grants one group,
# not one per screen.
#
# Verbs:
#   read       see students, guardians, classes, subjects, teachers, years
#   create     admit students, add guardians, enrol students, create classes
#   update     edit them; move a student to another class; promote a class
#   delete     delete records nothing else uses (a student with class history,
#              a class with students, a year with classes are refused)
#   configure  academic years and terms, closures, grade levels, programmes, subjects,
#              teachers and the school profile
#
#   School Viewer   e.g. a bursar or a teacher who only looks things up
#   School User     the registrar / school secretary: day-to-day records
#   School Manager  the head teacher or administrator: setup and deletes

APP_PERMISSIONS = {
    "school": {
        "School Viewer": ["read"],
        "School User": ["read", "create", "update"],
        "School Manager": ["read", "create", "update", "delete", "configure"],
    },
}

# A guardian is a contact: the guardian picker searches the contact list and
# the student page shows each guardian's contact details. Read-only, as every
# companion is; the school's own routes create the guardian contacts.
COMPANION_GROUPS = [
    ("partners", "Contact User"),
]

#: Every verb this module recognises, so a typo in a `require_permission` call
#: fails at import rather than 403-ing at runtime.
SCHOOL_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["school"].values() for verb in verbs
)
