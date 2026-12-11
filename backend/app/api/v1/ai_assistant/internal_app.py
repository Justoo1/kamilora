"""The FastAPI app the assistant builds inside its own worker process.

``main.app`` cannot be imported by a worker: ``core.app.create_app()`` syncs
security groups, backfills memberships and runs every module's seeder — DB
writes on import — and stacks browser-facing middleware (CSRF, CORS, rate
limit, IP allowlist) that has no meaning for an in-process call.

This builds the SAME routers through the same ``core.module_loader`` (so a
module mounts here exactly when it mounts in the web process, region gating
included) with none of that. What it does add:

- the platform exception handlers, so an in-process error has the same JSON
  shape a browser would see;
- the actor-context middleware, so Chatter field tracking attributes a change
  to the user the assistant acts for;
- ``state.accept_internal_tokens = True`` — one of the two conditions under
  which ``get_current_user`` accepts an internal token (see
  ``core/internal_calls.py``). The web app never sets it.

CSRF, CORS, rate limiting and the IP allowlist are deliberately absent: they
defend browser sessions arriving over the network, and nothing reaches this
app over the network — only ``inprocess.call_route``.
"""

import contextlib
import io

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi_pagination import add_pagination

from core.exception_handlers import register_exception_handlers
from core.loggers import logger
from core.middlewares import add_actor_context_middleware, limiter
from core.module_loader import auto_register_modules

_app: FastAPI | None = None

# Modules that ship a controllers.py (and are enabled for this region) but did
# not mount — module_loader logs and skips a controller that fails to import.
# The catalog snapshot test asserts this is empty, so a missing dependency
# fails loudly instead of silently shrinking what the assistant can reach.
UNMOUNTED_MODULES: dict[str, str] = {}

# A worker started with the wrong PYTHONPATH imports almost no controller —
# module_loader swallows ModuleNotFoundError per module and carries on. A
# catalog built from such an app would silently show the assistant nothing,
# so fewer mounted modules than this is treated as a broken build.
MIN_EXPECTED_MODULES = 10


class InternalAppError(RuntimeError):
    pass


def build_internal_app() -> FastAPI:
    from core.config import config

    app = FastAPI(title=f"{config.APP_NAME} internal (ai_assistant)", openapi_url=None)
    app.state.accept_internal_tokens = True
    # Routes decorated with @limiter.limit look the limiter up on app.state.
    app.state.limiter = limiter
    add_actor_context_middleware(app)
    register_exception_handlers(app)
    # module_loader prints a rich banner per module; keep worker logs readable.
    with contextlib.redirect_stdout(io.StringIO()):
        auto_register_modules(app)
    # AFTER the routers: add_pagination patches the routes that exist when it
    # runs, and otherwise only again in a lifespan hook — which an in-process
    # client never triggers.
    add_pagination(app)
    mounted = {
        route.path.split("/")[1] for route in app.routes if isinstance(route, APIRoute)
    }
    UNMOUNTED_MODULES.clear()
    UNMOUNTED_MODULES.update(_unmounted(mounted))
    for module, error in UNMOUNTED_MODULES.items():
        logger.error("ai_assistant: module %s did not mount: %s", module, error)
    if len(mounted) < MIN_EXPECTED_MODULES:
        raise InternalAppError(
            f"only {len(mounted)} modules mounted ({sorted(mounted)}) — check "
            "PYTHONPATH includes both /app and /app/app"
        )
    logger.info("ai_assistant: internal app built with %d modules", len(mounted))
    return app


def _unmounted(mounted: set[str]) -> dict[str, str]:
    """Region-enabled modules with a controllers.py that are not mounted,
    each with the import error that kept it out."""
    import importlib
    from pathlib import Path

    import api.v1 as v1
    from core.config import config

    out: dict[str, str] = {}
    for path in sorted(Path(v1.__file__).parent.iterdir()):
        if path.name in mounted or not (path / "controllers.py").exists():
            continue
        try:
            pkg = importlib.import_module(f"api.v1.{path.name}")
            regions = getattr(pkg, "ENABLED_REGIONS", None)
            if regions is not None and config.REGION not in regions:
                continue
            importlib.import_module(f"api.v1.{path.name}.controllers")
            out[path.name] = "imported, but mounted no routes"
        except Exception as exc:  # noqa: BLE001 — reported, not raised
            out[path.name] = f"{type(exc).__name__}: {exc}"
    return out


def get_internal_app() -> FastAPI:
    """Built once per worker process, lazily — same lifecycle as
    ``discovery.ensure_discovered()``."""
    global _app
    if _app is None:
        _app = build_internal_app()
    return _app
