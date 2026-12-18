# Fees RBAC.
#
# Verbs:
#   read       see bills, receipts, statements, reports and the configuration
#   create     record payments; raise extra and draft bills
#   update     edit and post draft bills; opt students into optional items;
#              email bills and receipts; send fee reminders
#   delete     delete draft bills
#   configure  fee items, fee structures and the fees settings
#   bill       bill a term (the billing run)
#   discount   give, change and remove a student's discounts and scholarships
#   void       cancel a bill, void a receipt (both with a reason)
#   refund     refund credit held from an online payment through the gateway
#   settle     record (and undo) a gateway payout in the books
#
# Online payments (Phase 10) use the same verbs: ``read`` to see them and the
# payouts, ``create`` to check, retry a booking and apply credit to bills,
# ``delete`` for failed and abandoned attempts, ``configure`` for the gateway.
#
#   Fees Viewer   e.g. the head teacher, who looks things up
#   Fees User     the bursar's clerk: takes payments, raises extra bills
#   Fees Manager  the bursar: everything
#
# The bursar needs no accounting group: the fees routes create invoices and
# payments through accounting's own services.

APP_PERMISSIONS = {
    "fees": {
        "Fees Viewer": ["read"],
        "Fees User": ["read", "create", "update"],
        "Fees Manager": [
            "read",
            "create",
            "update",
            "delete",
            "configure",
            "bill",
            "discount",
            "void",
            "refund",
            "settle",
        ],
    },
}

# Bills and payments are a student's: the pickers read the school's students,
# classes, grade levels and terms. Read-only, as every companion is.
COMPANION_GROUPS = [
    ("school", "School Viewer"),
]

#: Every verb this module recognises.
FEES_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["fees"].values() for verb in verbs
)
