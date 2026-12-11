"""Exams: assessments, scores, results and term reports (Kamilora Phase 4).

A teacher sets assessments for a class subject in a term (class tests,
projects, the end-of-term paper), each out of some marks, and enters the
students' scores on a sheet or from Excel. A subject's result is its class
score and exam score, weighted as the school sets (30/70 by default), graded
on the class's grading scale. The class broadsheet ranks the students, and
term reports carry each student's results, attendance and comments onto a
report card. Publishing a class's reports freezes them and locks its scores.

Dependencies, one way: ``school`` (classes, subjects, electives, terms,
students, teachers), ``attendance`` (a report card's attendance, read only
when that app is installed), ``hr`` (a teacher's sign-in), ``chatter``
(audit trails) and ``users``. Neither ``school`` nor ``attendance`` imports
from here.
"""
