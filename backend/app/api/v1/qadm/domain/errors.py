"""The one exception type the pure domain layer raises.

Nothing under ``domain/`` imports FastAPI, so it cannot raise ``HTTPException``.
Services catch ``DomainError`` at their boundary and translate it — see
``services/findings.py::transition_finding`` for the canonical example. ``code`` is a stable,
machine-readable slug so the translation is a lookup rather than string matching.

Same shape as ``study_radar/domain/errors.py`` — kept as a small per-module
copy rather than a shared import, matching this codebase's existing
convention that the pure domain layer stays free of cross-module imports.
"""

from __future__ import annotations


class DomainError(Exception):
    """A business rule said no.

    ``status_hint`` is advisory only: it lets a service translate the common
    cases (409 for a rejected transition, 422 for a missing prerequisite)
    without a per-error mapping table, while leaving the service free to
    override it.
    """

    def __init__(
        self, code: str, message: str, *, status_hint: int = 409, **details: object
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_hint = status_hint
        self.details = details

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<DomainError {self.code}: {self.message}>"
