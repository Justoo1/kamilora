from api.v1.auth.dependencies import require_permission

# Single `inventory` app gates the whole module (see permissions.py).
require_inventory_read = require_permission("inventory", ["read"])
require_inventory_create = require_permission("inventory", ["create"])
require_inventory_update = require_permission("inventory", ["update"])
require_inventory_delete = require_permission("inventory", ["delete"])

# Warehouse configuration — locations and settings. Gated above Inventory User
# so operators can move stock without reshaping the warehouse.
require_inventory_configure = require_permission("inventory", ["configure"])
