from api.v1.auth.dependencies import require_permission

APP_NAME = "supply_ordering"

require_so_read = require_permission(APP_NAME, ["read"])
require_so_create = require_permission(APP_NAME, ["create"])
# `update` is necessary, not sufficient: services.update_item_request also
# asks whose request it is and what state it is in.
require_so_update = require_permission(APP_NAME, ["update"])
require_so_delete = require_permission(APP_NAME, ["delete"])
require_so_approve = require_permission(APP_NAME, ["approve"])
require_so_archive = require_permission(APP_NAME, ["archive"])
# Turning approved requests into an RFQ, adding one to an open RFQ, or taking
# it off again. Odoo drew "Create PO" for its Approver group, so the Approver
# holds this; it stays a verb of its own so a request can say which right it
# needs (see permissions.py).
require_so_order = require_permission(APP_NAME, ["order"])
# Odoo's Animal Orderer group: raising an animal order's item request.
require_so_animal_order = require_permission(APP_NAME, ["animal_order"])
