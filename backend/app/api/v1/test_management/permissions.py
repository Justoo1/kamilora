"""Test Management RBAC — Odoo's Test System Groups, by Odoo's names.

Odoo's "Test System Groups" (`security/group.xml`) were Test system Super
User, Test System Archivist, Vaccination Manager, Vaccination Report Group and
Pain Reporting, and every other internal user could read, create and edit
animals and their lines and import weights. The original port had shipped four tiers of
its own (User, Manager, Admin, Viewer); migration 8b4e1d7c3a95 moved every
member across (QA round, 2026-10-12, as Documents did the same day). A user
may hold several groups, as in Odoo, and gets the union of their verbs.

A single `test_management` app rather than a sub-app split per screen. Products
(D-11/D-12) and Inventory both tried splitting authz across apps for one UI
surface and both reversed it: the only thing it reliably produces is cross-app
403s, where a user who can open the list cannot read the filter that populates
it.

What each group unlocked in Odoo, and the verbs that carry it here:

* **Test System User** — Odoo's every user: `read`, `create`, `update` and
  `import_weights`. The technicians who weigh the animals upload the sheet.
* **Test System Super User** — Odoo's unlink on animals and their lines, the
  Settings menu and `change_id`. Here:
  * `delete` — every child record is part of the colony's history, and an
    animal is archived (`is_active = false`), not removed, by ordinary use.
  * `amend_identity` — change WHICH ANIMAL a record is: its ID number,
    species, strain, sex, date of birth, arrival date or vendor. Everything
    else is a running record anyone with `update` may correct; these say
    which animal the running record belongs to, and a study report citing
    TS00042 has to keep meaning the same beagle a year later. Odoo's
    `change_id` was a Boolean forced False on every create and write and
    shown only to this group: the effect is kept, as a verb.
  * `configure` — species policies, strains, exam parts: Odoo's Settings.
  * `review_exam` — countersigning a physical exam. Deliberately NOT implied
    by `update`: performing an exam and attesting to it are different duties,
    and the service blocks it on your own exam whatever group you hold.
  * `intake` — minting test systems from a purchase order line. A
    cross-module action that creates colony records, so a Purchase user must
    not get it by holding `purchase:create`.
  The group also carries the User's verbs, so it works on its own.
* **Test System Archivist** — the Archive button: `archive`, retiring an
  animal from the active colony or bringing it back. Not deletion — the
  record and its history stay — but it takes the animal off every list and
  board (the users' UPDATES list, 2026-09-14). The Archive field is on the Edit form,
  so it goes with Test System User, as every Odoo user was one.
* **Vaccination Manager** — the recipients of Odoo's vaccination reminder
  emails: `due_digest`, the nightly what-is-coming-due email.
* **Vaccination Report Group** — Reports → Vaccine Due Date:
  `report_due_dates`, the Due Dates sheet.
* **Pain Reporting** — Reports → Pain category: `report_pain`, the Pain
  Category report the USDA annual report draws on.
* **Test System Viewer** — Kamilora's one addition: study directors and QA read
  the colony and never record against it. Odoo had no read-only group.

Every group reads: a group that opens nothing is a group nobody can use.
"""

APP_PERMISSIONS = {
    "test_management": {
        "Test System User": ["read", "create", "update", "import_weights"],
        "Test System Super User": [
            "read",
            "create",
            "update",
            "import_weights",
            "delete",
            "amend_identity",
            "configure",
            "review_exam",
            "intake",
        ],
        "Test System Archivist": ["read", "archive"],
        "Vaccination Manager": ["read", "due_digest"],
        "Vaccination Report Group": ["read", "report_due_dates"],
        "Pain Reporting": ["read", "report_pain"],
        "Test System Viewer": ["read"],
    },
}
