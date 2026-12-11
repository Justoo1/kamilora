"""Document Library — one place to keep, version and find files, in folders.

QA staff used to upload a file to an outside tool and paste its link into a
QADM record, so the file lived outside this platform's access control and
audit trail. This module is the in-platform replacement, modelled on Odoo's
Documents app (v17's folder-and-group access, not v18/19's per-file
Drive-style sharing): folders and sub-folders, documents with immutable
versions, tags, lock, trash with a retention rule, a log of every download
and preview, and links from a document to any record. Design and the team's
decisions: ``docs/DOCUMENT_LIBRARY_DESIGN.md``.

Access is two layers, both enforced here on the API:

* the app verb — ``read`` opens the library at all; ``configure`` (tags,
  top-level folders, every folder's access), ``view_access_log`` and
  ``purge`` are Document Manager/Admin verbs;
* the folder's level — ``read``/``write``/``manage``, granted to existing
  security groups on a folder and inherited down the tree until a sub-folder
  sets its own (``services/access.py``).

Write rights come from the folder level rather than from an app verb on
purpose: a companion group is read-only by platform rule
(``core/permissions.py``), so a QADM grant can open the library with a plain
``Document Reader`` companion, and the Quality Assurance folder's access
decides who may upload there.

A document is linked to a record by ``(res_model, res_id)``, the same
polymorphic address Chatter and ``attachments`` use, and only to a record
type that registers itself as a link target (``registry.py``) — an explicit
allow-list, as Chatter's is. Anyone who can read a linked record can read
(never change) the documents linked to it.

One-way dependency: this module imports ``chatter`` (registry, notes),
``security_groups``, ``attachments`` (only to move a record type's old
attachments in, ``services/attachment_migration.py``) and ``core``; no
business module is imported from here.
Modules that link documents call into this one (``registry.register_link_target``).
"""
