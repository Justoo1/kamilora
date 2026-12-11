# Document Library RBAC — a short ladder; the folder tree does the rest.
#
# What a user may do inside a folder (upload, new version, rename, move,
# trash, restore, sub-folders, access) is decided by the folder's own access
# level for the user's security groups — read / write / manage, see
# services/access.py — not by a verb here. The verbs only open the app and
# carry the library-wide powers.
#
# Verbs:
#   read             open the library; everything else follows folder access
#   configure        tags, top-level folders, and manage on every folder
#   view_access_log  every document's download/preview log (a folder's
#                    managers see their own folders' logs without it)
#   purge            remove a trashed document's bytes for good, once its
#                    retention has passed
#   manage_retention set the retention periods (Configuration → Retention)
#
# "Document Reader" is read-only on purpose: it is the group other modules
# hand out as a COMPANION_GROUPS entry, and companions may carry `read` only.
APP_PERMISSIONS = {
    "document_library": {
        "Document Reader": ["read"],
        "Document Manager": ["read", "configure", "view_access_log"],
        "Document Admin": [
            "read",
            "configure",
            "view_access_log",
            "purge",
            "manage_retention",
        ],
    },
}
