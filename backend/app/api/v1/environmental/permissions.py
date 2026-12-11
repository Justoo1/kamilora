# Environmental monitoring RBAC — one app, a short base ladder plus one add-on.
#
# Same collapsed shape as deviation_tracker and sop_tracker: the person who
# configures a logger is usually the person who sets its limits and fields its
# alarms, so splitting Devices / Thresholds / Alarms into separate apps would
# recreate the "which menu is this role missing" problem that collapsing fixed
# elsewhere.
#
# Two verbs are deliberately *not* folded into `configure`, each because the
# legacy system got it wrong in a way that mattered:
#
#   manage_thresholds  The Odoo ACL granted `base.group_user` — every internal
#                      user — full CRUD on `temperature.range`, which IS the
#                      alarm limit table. Anyone with a login could silence the
#                      environmental alarms for the whole facility.
#   export             Odoo gated "Print Numerical Data" behind a super-user
#                      group via a `check_user_group` RPC, not behind plain
#                      read. Keeping that separable preserves the distinction.
#
# Verbs:
#   read                broad read: devices, assignments, readings, alarms,
#                       thresholds, dashboard
#   export              CSV and PDF of the numerical data
#   alarm_acknowledge   acknowledge / resolve an alarm event
#   alarm_receive       NOT a route guard — a notification-recipient marker.
#                       Replaces the legacy "Alarm Mail User" group, which was
#                       looked up by its display-name string. Listed here so
#                       `_guard` accepts it and the group editor offers it.
#   manage_thresholds   threshold CRUD — create, edit, AND delete.
#                       Deletion sits here rather than under `delete` because
#                       bulk-delete is the only way to remove a threshold (there
#                       is no single-row DELETE route), so splitting it off would
#                       leave Environmental Manager able to create and edit
#                       limits but never retire one. It also would not buy a
#                       security boundary: the thing this verb guards against is
#                       somebody silencing the facility's alarms, and anyone who
#                       can PATCH `is_active = false` has already done that.
#   configure           device CRUD, room assignment, poll-now, backfill
#   delete              bulk delete DEVICES. Separate from `configure` because
#                       deleting a device cascades its readings — the only
#                       action in this module that destroys monitoring history.
APP_PERMISSIONS = {
    "environmental": {
        # ── Base ladder — grant exactly one ────────────────────────────────
        "Environmental Viewer": [
            "read",
        ],
        "Environmental Technician": [
            "read",
            "export",
            "alarm_acknowledge",
        ],
        "Environmental Manager": [
            "read",
            "export",
            "alarm_acknowledge",
            "alarm_receive",
            "manage_thresholds",
            "configure",
        ],
        "Environmental Admin": [
            "read",
            "export",
            "alarm_acknowledge",
            "alarm_receive",
            "manage_thresholds",
            "configure",
            "delete",
        ],
        # ── Add-on — standalone, no base ladder required ───────────────────
        # For the facility veterinarian or on-call staffer who must hear about
        # an excursion but has no business editing the monitoring setup.
        "Environmental Alarm Recipient": [
            "read",
            "alarm_receive",
        ],
    },
}
