# Attendance RBAC.
#
# Verbs:
#   read       see registers, the day's board, class and student summaries,
#              the class summary PDF
#   create     take a register for a class and day nobody has taken yet
#   update     correct a register that has been taken
#   delete     delete a register (noted on the class's audit trail)
#   configure  attendance settings (once a day, by lesson, or both)
#   any_lesson take and correct the register of any lesson; without it, an
#              Attendance User takes only the lessons they teach (their
#              sign-in's HR employee is the lesson's teacher)
#
#   Attendance Viewer   e.g. a head of year or the office, who looks things up
#   Attendance User     a teacher: takes and corrects registers
#   Attendance Manager  the head teacher or administrator: also deletes

APP_PERMISSIONS = {
    "attendance": {
        "Attendance Viewer": ["read"],
        "Attendance User": ["read", "create", "update"],
        "Attendance Manager": [
            "read",
            "create",
            "update",
            "delete",
            "configure",
            "any_lesson",
        ],
    },
}

# A register is a class's students on a day: the class picker and the
# roster read the school's classes and students. Read-only, as every
# companion is; attendance never writes school records (the one note it
# posts on a class goes through the chatter service, not a school route).
COMPANION_GROUPS = [
    ("school", "School Viewer"),
]

#: Every verb this module recognises.
ATTENDANCE_VERBS: frozenset[str] = frozenset(
    verb for verbs in APP_PERMISSIONS["attendance"].values() for verb in verbs
)
