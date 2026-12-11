# Veterinary Care RBAC.
#
# Odoo groups mapped per docs/VETERINARY_PORT_SPEC.md §4:
#
#   Veterinary User                   -> User
#   (new — Odoo had no such tier)     -> Veterinarian
#   Veterinary Manager (implies user) -> Manager
#   (new)                             -> Notification Recipient
#
# Verbs:
#   read        use the module at all. Without `read_all`, only cases the
#               caller requested or is assigned to are visible — the addon's
#               record rule, enforced in services/cases.py, since it is a
#               per-row rule, not a verb
#   create      file a care request
#   update      edit a case the caller requested or is assigned to
#   record      bench work: file a cage-side observation, walk a health
#               round, mark a dose given
#   treat       clinical acts: triage/assign, SOAP notes and sign-off,
#               prescribe, endpoint scores, complete a case
#   read_all    see every case, not just one's own (Odoo's manager rule)
#   delete      hard-delete a case (Manager only, as in Odoo)
#   configure   care types, clinical signs, round rooms, thresholds
#   run_reports analytics and exports
#   notify      receives urgent / endpoint / missed-round alerts

APP_PERMISSIONS = {
    "veterinary": {
        "User": ["read", "create", "update", "record"],
        "Veterinarian": ["read", "create", "update", "record", "treat", "read_all"],
        "Manager": [
            "read",
            "create",
            "update",
            "record",
            "treat",
            "read_all",
            "delete",
            "configure",
            "run_reports",
        ],
        "Notification Recipient": ["notify"],
    },
}

#: Opt-in, same as maintenance.
DEFAULT_GROUPS: dict[str, list[str]] = {}

VETERINARY_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["veterinary"].values() for verb in verbs
)

# Group links (core/permissions.py::collect_group_links): whoever is granted
# the first group gets the second with it, and loses it with it.
#
# An animal's health records (vaccinations, physical exams, temperatures and
# the rest) are entered here and read-only on the test system's page, so the
# people who record on test systems cannot do that work without `record`
# here. Granting them Test System User is granting them the job; an
# administrator must not have to remember a second group in another module
# for it to work (Nii, 2026-11-18).
#
# Each gets here what it could do to those records there, no more:
#   Test System User        add and correct a line        -> User (`record`)
#   Test System Super User  that, delete a line, and      -> Manager (`delete`,
#                           countersign a physical exam      `treat`)
# so the Super User who countersigned exams on the test system's page still
# can, without a second grant ("so its not a friction to countersign", Nii).
# Veterinarian is linked from nothing: it stays an administrator's choice.
GROUP_LINKS = [
    (("test_management", "Test System User"), ("veterinary", "User")),
    (("test_management", "Test System Super User"), ("veterinary", "Manager")),
]

# Companion groups (core/permissions.py): a case hangs off an animal, a
# room and a study.
COMPANION_GROUPS = [
    ("test_management", "Test System Viewer"),
    ("facility", "Facility User"),
    ("study_radar", "Guest"),
]
