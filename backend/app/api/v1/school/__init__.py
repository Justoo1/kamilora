"""School: the education core (Kamilora Phase 2, the EduTrac port).

One school is one company. This module holds what every other school app
builds on: academic years and their terms, grade levels, programmes and
subjects, teachers, students with their guardians, classes and the
enrollments that put a student in a class for a year.

The platform plan proposed two packages, ``school`` and ``academics``. They
are one here, because students and classes need each other in both
directions: the student list shows each student's class, a class lists its
students, and a student who leaves the school leaves their class with them.
Split, that is an import cycle. Attendance, exams and fees (Phases 3-5)
depend on this module; it depends on none of them.

Dependencies, one way: ``partners`` (a guardian is a contact, so a fee bill
can be invoiced to them later), ``hr`` (a teacher is an employee),
``sequences`` (student numbers), ``chatter`` (audit trail) and ``company``
(multi-tenancy, automatic via ``BaseModel``). None of them imports from here.

EduTrac tables merged on the way in (see ``models.py``): ``classEnrollments``
and ``studentClassHistory`` are one enrollment table with an outcome;
``batches`` are a grade level in an academic year; ``courses`` are
programmes, and ``studentCourses`` follows from the class, because a senior
high class belongs to one programme.
"""
