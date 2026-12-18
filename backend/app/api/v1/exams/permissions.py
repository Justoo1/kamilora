# Exams RBAC.
#
# Verbs:
#   read       see assessments, scores, results, broadsheets and term reports
#   create     add assessments
#   update     edit assessments, enter and import scores, write a report's
#              conduct and class teacher comment
#   delete     delete assessments (with their scores) and draft report sets
#   configure  assessment types, weights, grading scales, the comment bank
#   publish    publish and reopen a class's term reports; the head's comment
#   schedule   build, publish and delete exam timetables (everyone who
#              reads Exams sees them)
#   any_class  do the ``create``/``update`` work above for any class subject.
#              Without it, a user works only on the class subjects they teach
#              (their HR employee is the subject's teacher) and writes reports
#              only for the classes they are class teacher of.
#
#   Exams Viewer   e.g. the office or a head of department, who looks things up
#   Exams User     a teacher: assessments and scores for their own subjects
#   Exams Manager  the head teacher or exams officer: everything

APP_PERMISSIONS = {
    "exams": {
        "Exams Viewer": ["read"],
        "Exams User": ["read", "create", "update"],
        "Exams Manager": [
            "read",
            "create",
            "update",
            "delete",
            "configure",
            "publish",
            "schedule",
            "any_class",
        ],
    },
}

# Score sheets and reports are a class's students and subjects: the pickers
# read the school's classes, terms, subjects and students. Read-only, as
# every companion is.
COMPANION_GROUPS = [
    ("school", "School Viewer"),
]

#: Every verb this module recognises.
EXAMS_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["exams"].values() for verb in verbs
)
