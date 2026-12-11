"""Chatter registration for the products module (§11 item 4).

DONE in PROD-204a: ``ProductTemplate`` declares ``__chatter_model__ =
"product.template"`` and registers via ``register_chatter_model(...)`` at the
bottom of ``models.py`` (the hr precedent — models.py is always imported by
``auto_import_models``, so the registration cannot be skipped).

``ProductVariant`` intentionally does NOT register: Odoo's variant thread
delegates to the template via ``_inherits``, which D-1 collapses into the
template-side thread.
"""
