"""Column sorting for list endpoints (the ``?sort=`` query param).

Every list page lets the user click a column heading to sort by it, ascending
on the first click and descending on the next. The endpoint receives that as
``sort=<key>`` or ``sort=-<key>`` and resolves the key against a per-module
whitelist — never against arbitrary attribute names — so a crafted value can't
reach a column the page doesn't expose.

    TICKET_SORT_COLUMNS = {"number": Ticket.number, "title": func.lower(Ticket.title)}
    query = apply_sort(query, sort, TICKET_SORT_COLUMNS,
                       default=Ticket.created_at.desc(), tiebreak=Ticket.id)

Sort text columns by ``func.lower(col)`` in the map: a plain ORDER BY on a
``varchar`` puts every capitalised title before every lower-case one, which QA
reported as "sort by title is case-sensitive" (SR-BUG-27).
"""

from typing import Any


def parse_sort(sort: str | None) -> tuple[str | None, bool]:
    """``"-name"`` → ``("name", True)``; blank → ``(None, False)``."""
    if not sort or not sort.strip():
        return None, False
    raw = sort.strip()
    descending = raw.startswith("-")
    return raw.lstrip("-+") or None, descending


def apply_sort(
    query,
    sort: str | None,
    columns: dict[str, Any],
    *,
    default: Any | list[Any],
    tiebreak: Any,
):
    """Order ``query`` by the requested column, falling back to ``default``.

    An unknown key falls back to the default order rather than erroring, so an
    old bookmarked link with a since-removed sort key still loads. ``tiebreak``
    (the primary key) is always appended so rows with equal sort values keep a
    stable order and a page boundary never duplicates or hides a row.
    """
    key, descending = parse_sort(sort)
    column = columns.get(key) if key else None
    if column is None:
        defaults = default if isinstance(default, list) else [default]
        return query.order_by(*defaults, tiebreak)
    direction = column.desc() if descending else column.asc()
    return query.order_by(direction.nulls_last(), tiebreak)
