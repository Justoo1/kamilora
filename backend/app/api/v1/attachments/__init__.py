"""Attachments — a generic file attached to any Chatter-registered record.

Odoo's ``ir_attachment`` links a file to an arbitrary row via a
``(res_model, res_id)`` pair with no database foreign key, and delegates
every access check to the target record's own ACL rather than keeping a
permission model of its own. This module is that same shape for this
platform, reusing the one registry that already maps a ``res_model`` string
to "which app's RBAC governs it" — Chatter's (``chatter.registry``) — instead
of inventing a second one. A record that already has a Chatter thread is
therefore automatically attachment-capable with zero extra registration.

One-way dependency: this module imports ``chatter.registry.get_chatter_meta``
and posts an audit note via ``chatter.services.post_message`` on every upload
and delete; nothing in ``chatter`` imports from here.

This does not replace the handful of modules that already roll their own
FK'd attachment table for a narrower, more specific need (SOP Tracker's
``SopVersionAttachment``, Study Radar's ``StudyAttachment``, Synapse's
``MessageAttachment``) — those stay as they are. This module exists for
every OTHER record that has never had a way to attach a file at all.
"""
