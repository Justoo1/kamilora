"""Payroll: monthly pay runs with Ghana PAYE and SSNIT (Kamilora Phase 5).

Each employee on the payroll has a pay profile (basic salary, allowances and
deductions, how they are paid). A pay run works out every on-payroll
employee's payslip for a month (``calculation.py``), posts one balanced
journal entry to accounting, and is marked paid from a bank or cash journal.
Posted and paid runs are read-only until reopened with a reason.

Shown as the Payroll section of the Employees app; permission app
``hr_payroll``. Dependencies, one way: ``hr`` (employees), ``accounting``
(journals, accounts, journal entries), ``chatter`` and ``users``. Neither
``hr`` nor ``accounting`` imports from here.
"""
