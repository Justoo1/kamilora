"""Supply Ordering RBAC — Odoo's four groups, by Odoo's names.

Odoo gave every internal user full CRUD on these models through
ir.model.access; its four groups only decided which buttons were drawn. Here
the same four groups exist under the same names, and what each one unlocked is
enforced on the server. A user may hold several, as in Odoo, and gets the
union of their verbs.

* **User** raises requests and corrects their own while they are still
  theirs (submitted or rejected).
* **Approver** approves and rejects, and places the order: Odoo drew both
  Approve/Reject and "Create PO" for this group only. In Kamilora that is the
  `order` verb (raise an RFQ, add to an open one, take one off). The export
  shows two approvers did almost all 10,000 approvals and one of them also
  raises requests, so approving is NOT kept apart from `create`.
  `update` on someone else's request rides on `approve`: once a request is
  approved, changing what was approved is the approver's call.
* **Manager** was the one group shown "Auto Create PO upon Approval"
  (`auto_po`). Kamilora adds the two rights Odoo never gated: `archive` (the users
  asked for it by name, the users' UPDATES list 2026-09-14) and `delete`, which refuses
  anything that has reached a purchase order. A Manager does not approve, as
  in Odoo; in practice every Odoo Approver but one also held Manager.
* **Animal Orderer** implied Manager (and Study Director) and unlocked the
  orderer's part of an animal order: raising its item request and filling
  the request number, room and scheduled arrival. Here that is
  `animal_order`, on top of Manager's rights. Study Director is not implied:
  Kamilora has no implied groups, and Study Radar gives its own rights.

Anyone with `create` raises an animal order (Odoo: the study director, from
the study); see animal_orders.py for who may change it afterwards.

There is no Supply Admin and no Buyer: Odoo had neither. A system admin
(`is_admin`) still has every right.
"""

_USER = ["read", "create", "update"]
_MANAGER = [*_USER, "auto_po", "archive", "delete"]

APP_PERMISSIONS = {
    "supply_ordering": {
        "Supply Ordering User": _USER,
        "Supply Ordering Approver": [*_USER, "approve", "order"],
        "Supply Ordering Manager": _MANAGER,
        "Supply Ordering Animal Orderer": [*_MANAGER, "animal_order"],
    },
}

# Companion groups (core/permissions.py): the stock-first request form
# reads on-hand stock, products and vendors.
COMPANION_GROUPS = [
    ("inventory", "Inventory Viewer"),
    ("products", "Product Viewer"),
    ("partners", "Contact User"),
]
