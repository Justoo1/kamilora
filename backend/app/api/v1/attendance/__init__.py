"""Attendance: daily class registers (Kamilora Phase 3).

A register is one class on one school day: who was present, absent, late
or excused. A teacher takes it from the class's roster on that day (the
students whose enrollment covers the date), the school sees the day's
board, and each class and student has a summary per term.

Dependencies, one way: ``school`` (classes, terms, students, enrollments,
school days, and the class's audit trail, where a deleted register is
noted), ``chatter`` (each register's own audit trail) and ``users`` (who
took it). Nothing in ``school`` imports from here.
"""
