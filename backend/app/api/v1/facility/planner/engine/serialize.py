"""Study model <-> JSON (what Kamilora stores), and the procedure library from rows.

``model_to_dict`` / ``model_from_dict`` round-trip exactly: dict keys that are
numbers in the model (group numbers, days) come back as ints, nested
dataclasses come back as dataclasses.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from typing import Any

from . import model as M
from .library import DEFAULT, Entry, Library

_HINTS: dict[type, dict[str, Any]] = {}


def _hints(cls: type) -> dict[str, Any]:
    if cls not in _HINTS:
        _HINTS[cls] = typing.get_type_hints(cls, vars(M))
    return _HINTS[cls]


def _build(tp: Any, value: Any) -> Any:
    if value is None:
        return None
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin in (typing.Union, types.UnionType):
        inner = [a for a in args if a is not type(None)]
        for a in inner:
            try:
                return _build(a, value)
            except (TypeError, ValueError, KeyError):
                continue
        return value
    if dataclasses.is_dataclass(tp):
        if not isinstance(value, dict):
            raise TypeError(f"{tp.__name__} needs an object")
        kw = {}
        hints = _hints(tp)
        for f in dataclasses.fields(tp):
            if f.name in value:
                kw[f.name] = _build(hints[f.name], value[f.name])
        return tp(**kw)
    if origin is list:
        (item,) = args or (Any,)
        return [_build(item, v) for v in value]
    if origin is dict:
        kt, vt = args or (Any, Any)
        out = {}
        for k, v in value.items():
            if kt is int:
                k = int(k)
            out[k] = _build(vt, v)
        return out
    if tp is float and isinstance(value, int):
        return float(value)
    return value


def model_to_dict(m: M.StudyModel) -> dict[str, Any]:
    return dataclasses.asdict(m)


def model_from_dict(data: dict[str, Any]) -> M.StudyModel:
    return _build(M.StudyModel, data)


def entry_to_dict(e: Entry) -> dict[str, Any]:
    return dataclasses.asdict(e)


def library_from_rows(rows: list[dict[str, Any]] | None) -> Library:
    """The company's library: stored entries replace the defaults with the same key;
    new keys are added; defaults not stored stay."""
    if not rows:
        return Library()
    by_key = {e.key: e for e in DEFAULT}
    known = {f.name for f in dataclasses.fields(Entry)}
    for row in rows:
        # A field the stored entry doesn't have yet (added to the library later, e.g. ``restrain``)
        # keeps the built-in entry's value.
        base = (
            dataclasses.asdict(by_key[row["key"]]) if row.get("key") in by_key else {}
        )
        e = Entry(**{**base, **{k: v for k, v in row.items() if k in known}})
        by_key[e.key] = e
    return Library(list(by_key.values()))


__all__ = ["model_to_dict", "model_from_dict", "entry_to_dict", "library_from_rows"]
