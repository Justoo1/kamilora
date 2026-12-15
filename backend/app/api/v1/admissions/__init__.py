"""Admissions: applications to join the school (Kamilora Phase 7a).

A family applies on the school's public site (or the office enters the
application for them): the child, one or two guardians, the documents the
school asks for, and a declaration. The applicant gets a reference
(``adm_application`` sequence, ADM/2026/00001) and a private link that shows
where the application stands. Staff review it, decide (offer, waiting list,
decline) and enrol: enrolling creates the School student through School's
own services, links the guardians (matched to existing contacts by email or
phone, so siblings share one) and moves the documents onto the student.

Tables ``adm_*``. Depends one way on ``school``, ``partners`` (through
School's guardian service), ``sequences``, ``attachments`` (the documents
become the student's attachments), ``chatter`` and ``website`` (the public
form is reached through a site's hostname, uses its spam guard, and is
offered to pages as the "Apply now" block). None of them imports from here.

Shown as the Admissions section of the School sidebar; permission app
``admissions``.
"""
