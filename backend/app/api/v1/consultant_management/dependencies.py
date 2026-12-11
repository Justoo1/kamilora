from api.v1.auth.dependencies import require_permission

require_consultants_read = require_permission("consultant_management", ["read"])
require_consultants_create = require_permission("consultant_management", ["create"])
require_consultants_update = require_permission("consultant_management", ["update"])
require_consultants_delete = require_permission("consultant_management", ["delete"])
require_consultants_sign_org_chart = require_permission(
    "consultant_management", ["sign_org_chart"]
)

# Tags are a separate RBAC sub-resource so tag management can be granted
# independently of consultant record access (mirrors partners/partner_tags).
require_tags_read = require_permission("consultant_tags", ["read"])
require_tags_create = require_permission("consultant_tags", ["create"])
require_tags_update = require_permission("consultant_tags", ["update"])
require_tags_delete = require_permission("consultant_tags", ["delete"])
