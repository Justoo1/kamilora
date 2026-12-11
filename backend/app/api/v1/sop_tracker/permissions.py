# SOP Tracker RBAC — ONE app, a short base ladder, and two opt-in add-ons.
#
# This replaced a four-sub-app split (sop_documents / sop_versions /
# sop_readings / sop_configuration, fifteen groups). The split only ever
# produced cross-app 403s for things a single role obviously should do: a
# Document Admin couldn't open the Configuration menu, and — because the New
# SOP form reads /document_types/ — couldn't create a document at all. Granting
# a working SOP user meant handing out four groups at once.
#
# Because everything is now one app, `require_permission` unions the verbs
# across all of a caller's groups. That is what makes the add-ons below
# compose: Document User + Reading Admin is a real, sensible role with no new
# group needed for it.
#
# Odoo mapping (the SOP_tracker addon this module tracks):
#   SOP User                        -> Document User
#   SOP Administrator               -> Document Admin
#   SOP Super User                  -> platform `user.is_admin` (no group)
#   SOP Tracker Archivist           -> Document Archivist
#   Internal Business Procedure User-> Document Reader Internal
#   Non Employee SOP Reviewer (PDF) -> Document Reader External
#   SOP Approver                    -> SOP Approver (add-on). Approval is still
#                                      owner-based by default; this add-on lets a
#                                      named approver decide a version they do
#                                      not own (see services/versions.py).
#   SOP Reviewer                    -> SOP Reviewer (add-on). Only meaningful
#                                      in a region with FEATURE_SOP_REVIEWER
#                                      on — see services/versions.py::
#                                      review_version. Where the flag is off,
#                                      no version ever reaches `in_review`, so
#                                      holding this group grants nothing to do.
#
# Verbs:
#   read                 broad read of every document in the tenant
#   create/update/delete document CRUD
#   archive              archive/unarchive a document (weaker than delete)
#   submit               author + edit versions and procedures, submit for approval.
#                        Held by the internal scoped reader too — service-level
#                        owner checks keep each author to their own draft. The
#                        external reader does not hold it: read-only.
#   configure            document types + word exceptions
#   manage_readings      reading groups, plus seeing readings/grids that are not
#                        your own and the tenant-wide compliance report
#   approve              decide a version (approve/reject) and an unarchive
#                        request on a document you do NOT own. The document
#                        owner can always do this without the verb.
#   review               sign off a version awaiting review (the `in_review`
#                        state). Only reachable when FEATURE_SOP_REVIEWER is
#                        on for this region; pool-based like `approve` — any
#                        holder may review any version, no per-document
#                        assignment.
#   manage_index_snapshots  generate/regenerate/delete SOP index snapshots
#                        (Reports > SOP index > Snapshots)
#   read_external        scoped reader: only externally-invited external-type docs
#   read_internal_only   scoped reader: only internal-type docs
#
# `read_external` / `read_internal_only` are deliberately NOT `read`: holding
# `read` is what makes a caller a broad reader in
# services/documents.py::_doc_row_scope. Adding `read` to a scoped reader would
# silently hand them the whole corpus.
APP_PERMISSIONS = {
    "sop_tracker": {
        # ── Base ladder — grant exactly one ──────────────────────────────────
        "Document User": ["read", "create", "update", "submit"],
        "Document Admin": [
            "read",
            "create",
            "update",
            "delete",
            "archive",
            "submit",
            "configure",
            "manage_readings",
            "manage_index_snapshots",
        ],
        "Document Archivist": ["read", "archive"],
        # The internal reader can also AUTHOR a revision of an SOP they can
        # see. `submit` is the authoring verb, and everything behind it is
        # additionally scoped to the version's OWNER, so a reader can only
        # create, edit and submit their own draft — never touch someone else's.
        # Creating one is row-scoped to documents they can already open.
        # Approval is unchanged: the document owner (or a SOP Approver) decides.
        "Document Reader Internal": ["read_internal_only", "submit"],
        # The external reader only reads, as Odoo's Non Employee SOP Reviewer
        # did: the documents they were invited to, their readings, the activity
        # log. They held `submit` too until 2026-11-24, when management asked
        # for it back out: somebody outside the company is not to start or
        # submit a revision. A draft one of them had already started is handed
        # to a member of staff with Update Submitter on the version panel.
        "Document Reader External": ["read_external"],
        # ── Add-ons — stack on top of a base group, or stand alone ───────────
        # Each add-on carries whatever it needs to be USABLE on its own. Giving
        # `manage_readings` alone did not work: a reading group is a set of
        # documents, so the picker on the reading-group screen reads
        # /documents/ — which returns nothing without `read`, because the row
        # rule is fail-closed. The holder could open the screen and attach
        # nothing.
        "Reading Admin": ["read", "manage_readings"],
        # `configure` is document types + word exceptions, which reference no
        # documents, so this one genuinely does not need `read`.
        "SOP Configuration Admin": ["configure"],
        # Odoo's SOP Approver: decides versions and unarchive requests it does
        # not own. Needs `read` to see what it is deciding on.
        "SOP Approver": ["read", "approve"],
        # Odoo's SOP Reviewer: signs off a version awaiting review before it
        # reaches an approver. Needs `read` to see what it is reviewing.
        # Only meaningful where FEATURE_SOP_REVIEWER is on.
        "SOP Reviewer": ["read", "review"],
    },
}

# Companion groups (core/permissions.py): owner and reader pickers list
# employees.
COMPANION_GROUPS = [
    ("hr_employees", "Employee User"),
]
