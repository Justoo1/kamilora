"""Document Management RBAC — Odoo's three groups, by Odoo's names.

Odoo's "Document Management Groups" were Manager, Formulation Sheet Verifier
and User (Nii, 2026-10-12: "we drifted a little bit and need to make the
alignment"). The original port had shipped User, Manager and Admin; migration
0f6c2d9e4b71 moved every member across. A user may hold several groups, as in
Odoo, and gets the union of their verbs.

The groups carry the app's name, as Supply Ordering's do: SOP Tracker already
has a "Document User", and with two of each in Settings -> Assign Groups an
admin could not tell them apart (walkthrough dry run, 2026-10-11).

What each group unlocked in Odoo, and the verb that carries it here:

* **User** — read the templates (its one line in ir.model.access). Here:
  `read`, which opens Templates (read only) and Exports.
* **Formulation Sheet Verifier** — read the templates, and the study's
  "Formulation Sheet" button. Here: `read` + `export_formulation`. Odoo also
  drew that button for a Pharmacy (substance tracker) Manager; in Kamilora the
  export lives in Documents, so a Pharmacy Manager who prints Formulation
  Sheets is given this group.
* **Manager** — the Document Management menu, full rights on templates, and
  the study's "Export CO To Word" button. Here: `configure` (create and edit
  templates), `delete` (templates) and `export_change_order`. Not the
  Formulation Sheet: Odoo did not draw it for a Manager; one who needs it
  also holds the Verifier group. Odoo's Manager also had "Word Demo", a
  developer's practice model; it was built here and taken out again at the
  users' request (2026-10-16), with its `word_demo` verb.

`export_deviation` is every group's: Odoo's "Export Deviation To Word" had no
group, so anyone who could open the deviation printed it.

The lookups (which study, which deviation) are served under this app's own
`read`, so no group needs a Study Radar right to find a study (supply
ordering's stage 9 lesson).
"""

APP_PERMISSIONS = {
    "document_management": {
        "Document Management User": ["read", "export_deviation"],
        "Document Management Formulation Sheet Verifier": [
            "read",
            "export_formulation",
            "export_deviation",
        ],
        "Document Management Manager": [
            "read",
            "export_deviation",
            "export_change_order",
            "configure",
            "delete",
        ],
    },
}
