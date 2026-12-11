"""Provider class registry.

Lives in its own module (not factory.py) so provider modules can import
``register`` without a circular import: factory → providers/__init__ →
provider modules → here.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..base import LLMProvider

PROVIDER_CLASSES: dict[str, type["LLMProvider"]] = {}


def register(cls: type["LLMProvider"]) -> type["LLMProvider"]:
    PROVIDER_CLASSES[cls.name] = cls
    return cls
