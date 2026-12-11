"""Chatter model registry.

A domain model opts into Chatter by calling :func:`register_chatter_model` (usually
right after the class definition). The registry maps the public ``res_model`` key
(used in every ``/chatter/{res_model}/{res_id}/...`` URL) to:

- ``app_name``   — the permission app the chatter endpoints inherit RBAC from, so a
  user who can read a Partner can read its thread, and one who can edit it can post.
  Chatter never invents its own per-record permissions.
- ``read_actions``— which verbs on that app count as "may read this thread". ANY one
  of them is enough. Defaults to ``("read",)``. SOP names its two scoped-reader
  verbs here as well, because an invited external reviewer holds ``read_external``
  and never ``read``.
- ``visible_to`` — optional per-RECORD check, for models whose access is row-level
  rather than verb-level. Holding a verb says you may use the module; it does not
  say which rows you may see. Without this an SOP reviewer who holds
  ``read_external`` could read the thread of any document by guessing its id —
  including internal ones they cannot open — and those threads carry document
  names, rejection reasons and archive reasons.
- ``label``      — a human label for the record type (used in inbox/UI).
- ``title_field``— the attribute on the record used as its display title.
- ``related_threads`` — optional: other threads whose messages belong in this
  record's history too, each with a short label. An SOP document's Audit Trail
  shows its revisions' threads ("Rev 2"), where submit/sign/approve are posted.
  Read-only aggregation: messages stay on the thread they were posted to.

Keeping this an explicit allow-list means an arbitrary ``res_model`` string from a
client is rejected (404) rather than silently accepted.
"""

from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ChatterModelMeta:
    res_model: str
    app_name: str
    label: str
    title_field: str
    model: type
    # Any ONE of these verbs grants thread read. See the module docstring.
    read_actions: tuple[str, ...] = ("read",)
    # Other apps whose grant counts the same as app_name's, for a record
    # that module already opens to them (products: an Inventory grant).
    also_apps: tuple[str, ...] = ()
    # (db, res_id, user_id) -> bool. None means "the verb is the whole answer".
    visible_to: Callable[..., bool] | None = field(default=None, compare=False)
    # (db, res_id) -> {(res_model, res_id): label}. See the module docstring.
    related_threads: Callable[..., dict] | None = field(default=None, compare=False)


CHATTER_MODELS: dict[str, ChatterModelMeta] = {}


def register_chatter_model(
    model: type,
    *,
    app_name: str,
    title_field: str = "name",
    label: str | None = None,
    read_actions: tuple[str, ...] = ("read",),
    visible_to: Callable[..., bool] | None = None,
    also_apps: tuple[str, ...] = (),
    related_threads: Callable[..., dict] | None = None,
) -> None:
    """Register ``model`` as Chatter-enabled.

    ``model`` must declare ``__chatter_model__`` (its ``res_model`` key); the optional
    ``__chatter_track__`` dict (field → label) drives automatic field tracking.
    """
    res_model = getattr(model, "__chatter_model__", None)
    if not res_model:
        raise ValueError(
            f"{model.__name__} must set __chatter_model__ before registration"
        )
    CHATTER_MODELS[res_model] = ChatterModelMeta(
        res_model=res_model,
        app_name=app_name,
        label=label or model.__name__,
        title_field=title_field,
        model=model,
        read_actions=read_actions,
        visible_to=visible_to,
        also_apps=also_apps,
        related_threads=related_threads,
    )


def get_chatter_meta(res_model: str) -> ChatterModelMeta | None:
    return CHATTER_MODELS.get(res_model)
