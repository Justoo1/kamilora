"""Which record types documents may be linked to, and what the library needs
to know about each.

An explicit allow-list, as Chatter's registry is: a ``res_model`` that is not
registered here cannot hold a link, so a client cannot attach documents to an
arbitrary string. The record type must also be Chatter-registered — the
library reuses Chatter's registry for "which app's permissions govern this
record" (read access through a link) and for the record's display title.

The owning module registers at import time (its ``models.py`` or a small
``document_links.py``), so the dependency runs one way: the module imports
this file, never the reverse.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID


@dataclass(frozen=True)
class FolderSegment:
    """One step of the path to a record's folder, root first.

    ``kind`` says how the library finds the folder again:

    * ``"name"`` — the child of the previous segment with this name (created
      as a system folder if missing): "Quality Assurance", "Studies", "Audits";
    * ``"study"`` — the child holding ``study_id``, named ``name`` (renamed
      if the study's number changes);
    * ``"record"`` — the folder of ``(res_model, res_id)`` wherever it is,
      named ``name``; moved under the previous segment if it is elsewhere.

    The first segment must be a ``"name"``: a top-level folder the owning
    module seeds with its access (``integration.seed_root_folder``).
    """

    kind: str
    name: str
    study_id: UUID | None = None
    res_model: str | None = None
    res_id: UUID | None = None


@dataclass(frozen=True)
class LinkTarget:
    res_model: str
    #: Any ONE of these verbs on the record's app (Chatter's ``app_name`` or
    #: one of its ``also_apps``) lets a user link, unlink and upload to it.
    edit_actions: tuple[str, ...]
    #: ``(db, res_id) -> study id or None`` — the record's study, so a
    #: document linked to it is study-related (retention).
    study_of: Callable[..., UUID | None] | None = field(default=None, compare=False)
    #: ``(db, res_id) -> reason or None`` — a non-empty reason ("closed",
    #: "signed") freezes the record's links: none may be removed and the
    #: linked documents may not be trashed.
    locked_reason: Callable[..., str | None] | None = field(default=None, compare=False)
    #: ``(db, res_id) -> [FolderSegment, ...]`` — where a file uploaded from
    #: the record's panel is filed. None: the record takes no uploads, only
    #: links to existing documents.
    folder_path: Callable[..., list[FolderSegment]] | None = field(
        default=None, compare=False
    )


LINK_TARGETS: dict[str, LinkTarget] = {}


def register_link_target(
    res_model: str,
    *,
    edit_actions: tuple[str, ...],
    study_of: Callable[..., UUID | None] | None = None,
    locked_reason: Callable[..., str | None] | None = None,
    folder_path: Callable[..., list[FolderSegment]] | None = None,
) -> None:
    if not edit_actions:
        raise ValueError(f"{res_model}: edit_actions must name at least one verb")
    LINK_TARGETS[res_model] = LinkTarget(
        res_model=res_model,
        edit_actions=edit_actions,
        study_of=study_of,
        locked_reason=locked_reason,
        folder_path=folder_path,
    )


def get_link_target(res_model: str) -> LinkTarget | None:
    return LINK_TARGETS.get(res_model)
