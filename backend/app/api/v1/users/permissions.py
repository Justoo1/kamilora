APP_PERMISSIONS = {
    "users": {
        "Administrator": ["read", "create", "update", "delete"],
        "Internal User": ["read"],
        "External User": ["read"],
    },
    # Delegated user administration: members can open Settings → Users and
    # change which groups another user in their company belongs to — nothing
    # else. The guard rails (no self-edits, no Administrator / User Access
    # Manager changes) live in services.assert_can_assign_groups.
    #
    # User Support: members open Settings → Users only to send a user a
    # password-reset link or resend an unanswered invitation — no editing,
    # no groups, no other settings page. A resend is limited to users in the
    # member's own company (services.resend_activation).
    "settings": {
        "User Access Manager": ["read", "assign_groups"],
        "User Support": ["read", "reset_passwords", "resend_invitations"],
    },
}
