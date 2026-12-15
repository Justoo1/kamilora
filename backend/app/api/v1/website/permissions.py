# Website RBAC.
#
# Verbs:
#   read       see the site's pages, posts, events, media, forms, what
#              visitors sent and the visit counts
#   create     add pages, posts, events, media and forms
#   update     edit drafts, media details, menus, and file what visitors
#              sent (read, replied, spam, notes)
#   delete     delete pages, posts, events, media, forms and submissions
#   publish    make a draft public, take something off the site, restore
#              an earlier version, schedule a post
#   configure  the site's look, settings, hostnames and redirects
#
#   Website Viewer   someone who looks things up, e.g. reads the enquiries
#   Website User     an editor: writes and edits, but a Manager publishes
#   Website Manager  the person who runs the site

APP_PERMISSIONS = {
    "website": {
        "Website Viewer": ["read"],
        "Website User": ["read", "create", "update"],
        "Website Manager": [
            "read",
            "create",
            "update",
            "delete",
            "publish",
            "configure",
        ],
    },
}

#: Every verb this module recognises.
WEBSITE_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["website"].values() for verb in verbs
)
