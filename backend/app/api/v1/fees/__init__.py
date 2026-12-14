"""Fees: school fees on accounting (Kamilora Phase 5).

A school sets up fee items (tuition, feeding, transport), each booked to an
income account, and fee structures per academic year and grade level
(optionally per programme) with a line per item. Billing a term makes one
bill per student: an accounting customer invoice to the student's primary
guardian. Payments are recorded against a student, spread over their open
bills, one accounting payment per bill, grouped under a numbered receipt.
Discounts and optional items (transport, feeding) are per student.

Dependencies, one way: ``school`` (students, guardians, classes, terms),
``accounting`` (invoices, payments, journals, accounts: every money record
is accounting's, created through its own services, so a bursar needs no
accounting grant), ``sequences`` (receipt numbers), ``chatter`` and
``partners``. Neither ``school`` nor ``accounting`` imports from here: the
one hook back is ``services/accounting_hooks.py``, which registers a guard
with accounting (the same door Projects uses) so a fee invoice is cancelled
only from Fees.
"""

from .services import accounting_hooks as _accounting_hooks

_accounting_hooks.register()
