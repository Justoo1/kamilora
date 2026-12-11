"""Maintenance & Equipment Register.

Ported from Odoo's `maintenance` module plus the `maintenance_asset_number`
extension (see `maintenance_port_spec.md`). An equipment register organised by
category, with asset numbers issued per category, calibration-driven
preventive-maintenance scheduling, and corrective/preventive maintenance
requests that move through stages.

Dependency direction: `substance_tracker`, `chem_inventory`, `test_management`
and any device-data module import from here (via `GET /equipment/options`) to
pick an equipment row; this module imports from none of them. It depends on
`partners` (vendor), `users` (owner/technician), `chatter` (threads + field
tracking), `calendar` (scheduled-date reminders) and `company`
(multi-tenancy, automatic via `BaseModel`).
"""
