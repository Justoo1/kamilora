from api.v1.auth.dependencies import require_permission

APP_NAME = "document_management"

require_dm_read = require_permission(APP_NAME, ["read"])
require_dm_configure = require_permission(APP_NAME, ["configure"])
require_dm_export_change_order = require_permission(APP_NAME, ["export_change_order"])
require_dm_export_formulation = require_permission(APP_NAME, ["export_formulation"])
require_dm_export_deviation = require_permission(APP_NAME, ["export_deviation"])
require_dm_delete = require_permission(APP_NAME, ["delete"])
