"""The tool layer. Domain tools are NOT imported here — they live in each
module's ``api/v1/<module>/ai_tools.py`` and are discovered lazily by
``discovery.collect_ai_tools`` before the first ``build_registry`` /
``execute_tool`` call. Only the assistant's own core meta-tools register at
import time."""

from . import (
    auto,  # noqa: F401  — registers list_records / get_record (auto catalog)
    core,  # noqa: F401  — registers list_apps / open_app / search_records
    documents,  # noqa: F401  — registers search_documents
    generic,  # noqa: F401  — registers the generic mutation trio
    history,  # noqa: F401  — registers get_record_history
)
from .registry import build_registry, execute_tool

__all__ = ["build_registry", "execute_tool"]
