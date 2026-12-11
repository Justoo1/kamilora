"""The one exception the pure domain layer raises — same shape as
``deviation_tracker/domain/errors.py``, kept as a per-module copy so
``domain/`` stays free of cross-module imports."""

from __future__ import annotations


class DomainError(Exception):
    def __init__(
        self, code: str, message: str, *, status_hint: int = 409, **details: object
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_hint = status_hint
        self.details = details
