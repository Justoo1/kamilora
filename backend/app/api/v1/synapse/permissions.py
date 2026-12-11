# Synapse is a universal app: every authenticated user can message, so the
# endpoints gate on authentication (CurrentUser) rather than these groups.
# The groups are declared only so Synapse appears alongside the other apps in
# the security-group registry and can be granted explicitly if access is ever
# narrowed (e.g. an admin role for managing/deleting channels).
#
# ``audit`` is the one verb that IS enforced (ADR 0001 D1): it opens message
# edit/delete history and placing/releasing a channel's legal hold.
APP_PERMISSIONS = {
    "synapse": {
        "Synapse Admin": ["read", "create", "update", "delete", "audit"],
        "Synapse User": ["read", "create"],
    }
}
