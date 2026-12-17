"""Portal: the school's families sign in to see their children (Kamilora
Phase 9; design in ``docs/PLATFORM_PLAN.md``).

Two halves. Staff (permission app ``portal``, shown as a Portal section of
the School sidebar) invite guardians and students, see and switch off their
accounts, and write announcements. Families (a sign-in with
``users.portal_kind``) read their own children's pages: attendance,
published report cards, fees (the primary guardian only), the class
timetable, term dates and closures, and the announcements meant for them.

Scoping is one rule, ``scope.my_students``: every family route takes a
student id and answers 404 unless that student is the caller's own child
(or, for a student account, themselves). No family route takes a bill,
receipt or report id on its own: each is looked up through the student.
``auth/remote_access.py::network_guard`` keeps a portal account out of every
other module, so a staff route that forgot its permission check leaks
nothing.

Staff who are also parents keep their staff sign-in: their own contact,
linked as a guardian (``partners.user_id``), opens the same family pages.

Tables ``portal_*`` (announcements and their audience); the accounts are
``users`` rows (``portal_kind``, ``portal_disabled_at``), linked through
``partners.user_id`` (guardians) and ``sch_students.user_id`` (students).
Reads ``school``, ``attendance``, ``exams`` and ``fees`` one way through
their services; none of them imports this package.
"""
