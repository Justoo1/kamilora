from api.v1.auth.dependencies import require_any_permission, require_permission

require_partners_read = require_permission("partners", ["read"])
require_partners_create = require_permission("partners", ["create"])
require_partners_update = require_permission("partners", ["update"])
require_partners_delete = require_permission("partners", ["delete"])

# Tags are a separate RBAC sub-resource (partner_tags) so tag management can be
# granted independently of partner access. (Transferred from the partner_tags module.)
#
# Reading the list is not management: the partner form offers it to anyone who
# may attach a tag (partners:update), and without it a Contact Manager holding
# no Partner Tag group got a 403 and an empty picker (2026-10-21). So any
# partners grant reads the list; creating, renaming and deleting a tag stay
# partner_tags' own.
require_tags_read = require_any_permission(
    ("partner_tags", ["read"]), ("partners", ["read"])
)
require_tags_create = require_permission("partner_tags", ["create"])
require_tags_update = require_permission("partner_tags", ["update"])
require_tags_delete = require_permission("partner_tags", ["delete"])
