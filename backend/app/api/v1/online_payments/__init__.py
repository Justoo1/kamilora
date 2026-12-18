"""Online payments: families pay the school through a payment gateway
(Kamilora Phase 10; design in ``docs/PLATFORM_PLAN.md``).

Generic: this package imports no business module. An app that takes money
online registers a *purpose* (``purposes.register_purpose``): ``fees`` for
school fee bills, ``admissions`` for the application fee. A purpose says
what a payment is for and books it once the gateway says it was paid
(``on_paid``).

The flow is always the same. A purpose starts a payment
(``services/transactions.py::start``), which records a pending
``OpayTransaction`` and sends the payer to the gateway's own hosted page. The
gateway calls the webhook here, the payer comes back to a return page, a
beat job asks about payments left pending, and staff may press "Check":
each of those calls ``services/confirm.py::confirm``, which asks the gateway
itself (never trusting a webhook body), moves the row to ``processing`` in
one compare-and-set, runs the purpose's ``on_paid`` and marks it paid.

Money held at the gateway sits in a clearing account (the Online payments
journal's default debit account) until the gateway pays it out; recording a
payout (``services/settlements.py``) moves it to the bank, less the
gateway's charges.

Staff screens and permissions are the Fees app's (Fees calls this package as
it calls accounting); this package's own routes are the public webhook and
the development sandbox's hosted page.
"""
