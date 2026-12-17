# Portal RBAC (the staff side; families need no group, see scope.py).
#
# Verbs:
#   read       see who has a portal account, and the announcements
#   create     invite a guardian or student, draft an announcement
#   update     resend an invitation, edit a draft announcement
#   delete     delete a portal account or a draft announcement
#   manage     switch a family's account off and back on
#   publish    publish, pin and withdraw announcements
#
#   Portal Viewer   e.g. a head of year who checks who has signed up
#   Portal User     the office: invitations and drafting announcements
#   Portal Manager  the head or registrar: switching off, publishing

APP_PERMISSIONS = {
    "portal": {
        "Portal Viewer": ["read"],
        "Portal User": ["read", "create", "update"],
        "Portal Manager": [
            "read",
            "create",
            "update",
            "delete",
            "manage",
            "publish",
        ],
    },
}

# Accounts belong to students and guardians, and announcements are aimed at
# grade levels and classes: the screens read those from School.
COMPANION_GROUPS = [
    ("school", "School Viewer"),
]

#: Every verb this module recognises, so a typo in a `require_permission` call
#: fails at import rather than 403-ing at runtime.
PORTAL_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["portal"].values() for verb in verbs
)
