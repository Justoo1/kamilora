"""Purchase module dependency injection helpers."""

from api.v1.auth.dependencies import require_permission

require_po_read = require_permission("purchase_orders", ["read"])
require_po_create = require_permission("purchase_orders", ["create"])
require_po_update = require_permission("purchase_orders", ["update"])
require_po_delete = require_permission("purchase_orders", ["delete"])
