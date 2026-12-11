from api.v1.auth.dependencies import require_permission

# Single `test_management` app gates the whole module (see permissions.py).
require_tms_read = require_permission("test_management", ["read"])
require_tms_create = require_permission("test_management", ["create"])
require_tms_update = require_permission("test_management", ["update"])
require_tms_delete = require_permission("test_management", ["delete"])

# Species policies, strains and exam parts — the rules, not the records.
require_tms_configure = require_permission("test_management", ["configure"])

# Countersigning a physical exam. Separate from `update` on purpose: whoever
# performed the exam must not be the one who attests to it. Holding this verb
# is necessary but not sufficient — services.review_physical_exam still refuses
# when the reviewer is the examiner.
require_tms_review_exam = require_permission("test_management", ["review_exam"])

# Creating test systems from a purchase order line. The endpoint ALSO requires
# `purchase:read`, because it reads a purchase document to do its work.
require_tms_intake = require_permission("test_management", ["intake"])

# The bulk spreadsheet import.
require_tms_import_weights = require_permission("test_management", ["import_weights"])

# Odoo's two group reports (report_due_dates, report_pain) have no route of
# their own: the record-report endpoint checks each report's right.

# `amend_identity` deliberately has NO route dependency. The identity fields
# arrive in the same PATCH as everything else, so gating the route would refuse
# an ordinary edit that happens to be made by somebody without the verb. The
# check is in the service, against the fields actually sent — see
# services.IDENTITY_FIELDS and `holds_permission`.

# Deleting a species: HR owns the list, so HR's own right to delete one.
require_hr_species_delete = require_permission("hr_training_config", ["delete"])
