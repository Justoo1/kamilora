import importlib
import pkgutil
from pathlib import Path

from fastapi import Depends

from core.config import config as settings

from .loggers import logger


def auto_register_modules(app):
    # Always resolve relative to this file's location
    modules_path = Path(__file__).parent.parent / "api" / "v1"

    # Check if the modules directory exists before proceeding
    if not modules_path.exists():
        raise FileNotFoundError(f"Modules directory not found at {modules_path}")

    for module in pkgutil.iter_modules([str(modules_path)]):
        module_name = module.name
        logger.info(f"Attempting to load module: {module_name}")

        try:
            logger.info(f"Found module: {module_name}")

            # If the module package declares ENABLED_REGIONS, only mount it
            # when the current region is in that set.
            module_pkg = importlib.import_module(f"api.v1.{module_name}")
            enabled_regions = getattr(module_pkg, "ENABLED_REGIONS", None)
            if enabled_regions is not None and settings.REGION not in enabled_regions:
                logger.info(
                    f"⊘ Skipped {module_name}: ENABLED_REGIONS={enabled_regions}, "
                    f"current region='{settings.REGION}'"
                )
                continue

            # this finds from the root of the package,
            # so it should work regardless of where this file is located
            controller_module = importlib.import_module(
                f"api.v1.{module_name}.controllers"
            )

            logger.info(f"Imported controller: {controller_module}")
            logger.info(f"Has router: {hasattr(controller_module, 'router')}")

            if hasattr(controller_module, "router"):
                # Off the office network, a user with a sign-in IP list only
                # reaches the apps available to them from home
                # (auth/remote_access.py). Here, not in require_permission,
                # so routes that name no app are covered too.
                from api.v1.auth.remote_access import network_guard

                # The school's state (Phase 15): read-only, switched off, or
                # a support session (api/v1/tenants/guard.py).
                from api.v1.tenants.guard import tenant_guard

                app.include_router(
                    controller_module.router,
                    prefix=f"/{module_name}",
                    tags=[module_name],
                    dependencies=[
                        Depends(network_guard(module_name)),
                        Depends(tenant_guard(module_name)),
                    ],
                )
                logger.info(f"✓ Registered: {module_name}")

        except ModuleNotFoundError:
            logger.exception(f"✗ No controller found for module: {module_name}")
            continue
