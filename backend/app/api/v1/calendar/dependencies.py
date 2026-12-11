from api.v1.auth.dependencies import require_permission

require_calendar_read = require_permission("calendar", ["read"])
require_calendar_create = require_permission("calendar", ["create"])
require_calendar_update = require_permission("calendar", ["update"])
require_calendar_delete = require_permission("calendar", ["delete"])
