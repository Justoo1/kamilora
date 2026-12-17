"""The two-line opt-in a domain model uses to gain a Chatter thread.

Usage on any ``BaseModel`` subclass::

    class Partner(Chattered, BaseModel):
        __chatter_model__ = "partners"
        __chatter_track__ = {"is_active": "Active", "is_customer": "Customer"}
        ...

    register_chatter_model(Partner, app_name="partners", title_field="name")

``__chatter_labels__`` gives the on-screen words for a tracked column that stores a
code (``{"state": {"confirm": "Confirmed"}}``); an enum code without one is shown in
words. ``__chatter_model__`` is the ``res_model`` key used in chatter URLs and stored on every
``Message``. ``__chatter_track__`` maps column name → human label; whenever one of those
columns changes, the tracking listener (``tracking.py``) auto-posts a ``tracking``
message authored by the acting user. A model with no ``__chatter_track__`` still gets a
thread and followers — it just has no automatic field tracking.

The mixin itself holds no columns and adds no relationship (the link is polymorphic, by
``res_model``/``res_id`` string, so it works for any record without a back-reference);
it exists to document the contract and provide the class-level defaults.
"""

from typing import ClassVar


class Chattered:
    # The res_model key — every Chattered model overrides this.
    __chatter_model__: ClassVar[str | None] = None
    # Tracked columns: {column_name: human_label}. Empty = thread only, no tracking.
    __chatter_track__: ClassVar[dict[str, str]] = {}
    # Words for a tracked column that stores a code: {column_name: {code: label}},
    # the labels the screens show. An enum code with none here is shown in words
    # ("on_leave" → "On leave"), never as the code (tracking.value_labels).
    __chatter_labels__: ClassVar[dict[str, dict]] = {}
