"""Route guards for Chemical Inventory."""

from __future__ import annotations

from api.v1.auth.dependencies import require_permission

from .permissions import CHEM_INVENTORY_VERBS

APP_NAME = "chem_inventory"


def _guard(*verbs: str):
    """Bind a guard, failing at import if a verb is not one this module
    defines. A mistyped verb would otherwise be indistinguishable from a
    legitimately unheld one: every caller would get a 403 that no group
    could ever satisfy."""
    unknown = set(verbs) - CHEM_INVENTORY_VERBS
    if unknown:
        raise RuntimeError(
            f"chem_inventory: unknown permission verb(s) {sorted(unknown)}. "
            f"Add them to APP_PERMISSIONS before binding a guard."
        )
    return require_permission(APP_NAME, list(verbs))


require_chem_read = _guard("read")
require_chem_create = _guard("create")
require_chem_update = _guard("update")
require_chem_delete = _guard("delete")
require_chem_configure = _guard("configure")
