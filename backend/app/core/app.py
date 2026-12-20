import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi_pagination import add_pagination

from .config import UPLOAD_DIR, config
from .db import SessionLocal, init_database
from .exception_handlers import register_exception_handlers
from .middlewares import (
    IPRestrictionMiddleware,
    SecurityHeadersMiddleware,
    add_actor_context_middleware,
    add_cors_middleware,
    add_csrf_middleware,
    add_rate_limit_middleware,
)
from .module_loader import auto_register_modules as register_modules
from .observability import init_error_reporting, init_metrics
from .permissions import sync_security_groups

# Lazy import to avoid circular dependency at module load time.
PUBLIC_UPLOAD_FOLDERS = (
    "company/",
    "products/",
    "website/",
    "profile_pics/",
    "support_attachments/",
    "stock_origin_docs/",
)


class PublicUploads(StaticFiles):
    """`StaticFiles` limited to `PUBLIC_UPLOAD_FOLDERS`; anything else 404s."""

    async def get_response(self, path, scope):
        from starlette.exceptions import HTTPException as StarletteHTTPException

        clean = path.replace("\\", "/").lstrip("/")
        if ".." in clean.split("/") or not clean.startswith(PUBLIC_UPLOAD_FOLDERS):
            raise StarletteHTTPException(status_code=404)
        return await super().get_response(path, scope)


def _seed_sequences(db) -> None:
    try:
        from api.v1.sequences.seed import seed_sequence_defaults

        seed_sequence_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Sequences seed skipped (module may not be loaded yet)", exc_info=True
        )


def _seed_accounting(db) -> None:
    try:
        from api.v1.accounting.seed import seed_accounting_defaults

        seed_accounting_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Accounting seed skipped (module may not be loaded yet)", exc_info=True
        )


def _seed_products(db) -> None:
    try:
        from api.v1.products.seed import seed_products_defaults

        seed_products_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Products seed skipped (module may not be loaded yet)", exc_info=True
        )


def _seed_inventory(db) -> None:
    try:
        from api.v1.inventory.seed import seed_inventory_defaults

        seed_inventory_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Inventory seed skipped (module may not be loaded yet)", exc_info=True
        )


def _seed_study_radar(db) -> None:
    try:
        from api.v1.study_radar.seed import seed_study_radar_defaults

        seed_study_radar_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Study Radar seed skipped (module may not be loaded yet)", exc_info=True
        )


def _seed_test_management(db) -> None:
    try:
        from api.v1.test_management.seed import seed_test_management_defaults

        seed_test_management_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Test Management seed skipped (module may not be loaded yet)", exc_info=True
        )


def _seed_substance_tracker(db) -> None:
    try:
        from api.v1.substance_tracker.seed import seed_substance_tracker_defaults

        seed_substance_tracker_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Substance Tracker seed skipped (module may not be loaded yet)",
            exc_info=True,
        )


def _seed_qadm(db) -> None:
    try:
        from api.v1.qadm.document_links import (
            migrate_qadm_attachments,
            seed_quality_assurance_folders,
        )
        from api.v1.qadm.services.audit_types import seed_audit_type_defaults

        seed_audit_type_defaults(db)
        # After the security groups are synced (earlier in startup), so the
        # Quality Assurance folder's access can name them.
        seed_quality_assurance_folders(db)
        # Files attached to QADM records before the Document Library: moved
        # into it on the first start of this release (the page no longer
        # shows Attachments), skipped on every start after.
        migrate_qadm_attachments(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "QADM seed skipped (module may not be loaded yet)", exc_info=True
        )


def _seed_deviation_tracker(db) -> None:
    try:
        from api.v1.deviation_tracker.services.lookups import (
            seed_glp_subsection_defaults,
        )

        seed_glp_subsection_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Deviation Tracker seed skipped (module may not be loaded yet)",
            exc_info=True,
        )


def _seed_environmental(db) -> None:
    try:
        from api.v1.environmental.seed import seed_environmental_defaults

        seed_environmental_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Environmental seed skipped (module may not be loaded yet)",
            exc_info=True,
        )


def _seed_sales(db) -> None:
    try:
        from api.v1.sales.seed import seed_sales_defaults

        seed_sales_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Sales seed skipped (module may not be loaded yet)",
            exc_info=True,
        )


def _seed_chatter(db) -> None:
    try:
        from api.v1.chatter.seed import seed_chatter_defaults

        seed_chatter_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Chatter seed skipped (module may not be loaded yet)",
            exc_info=True,
        )


def _seed_crm(db) -> None:
    try:
        from api.v1.crm.seed import seed_crm_defaults

        seed_crm_defaults(db)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "CRM seed skipped (module may not be loaded yet)",
            exc_info=True,
        )


def create_app() -> FastAPI:
    # Before the app exists, so an error during startup is reported too.
    init_error_reporting("backend")

    app = FastAPI(
        title=f"{config.APP_NAME} API",
        debug=config.DEBUG,
        version="1.0.0",
        docs_url=None,  # served via custom template at /docs
        redoc_url=None,  # served via custom template at /redoc
        root_path=config.API_ROOT_PATH,
        # root_path alone only affects internal ASGI URL handling — it does NOT
        # populate the OpenAPI schema's `servers` field, which is what Swagger
        # UI actually reads to construct "Try it out" request URLs. That's a
        # separate constructor argument. Omit it entirely (rather than an empty
        # list) when API_ROOT_PATH is unset, so local dev keeps FastAPI's
        # default relative-to-origin behavior — matching that the backend is
        # hit directly there, with no proxy prefix at all.
        servers=[{"url": config.API_ROOT_PATH}] if config.API_ROOT_PATH else None,
    )

    # add Pagination
    add_pagination(app)

    # Stored files on local disk (R2 unset). Only the folders whose files the
    # app hands out as plain links answer here, as R2's public bucket would
    # (logos, product and website images, profile pictures, support and
    # stock-document links). Everything else (attachments, student photos,
    # exports, ...) is served only through its own signed-in route, so with
    # many schools on one server a stored key alone opens nothing (Phase 15).
    app.mount(
        "/uploads",
        PublicUploads(directory=os.path.join(UPLOAD_DIR)),
        name="uploads",
    )

    # Import all models so SQLAlchemy relationships are registered.
    # create_all() only runs for SQLite (tests); PostgreSQL uses Alembic migrations.
    init_database()

    # Security Headers Middleware (innermost — added first)
    app.add_middleware(SecurityHeadersMiddleware)

    # Actor context — best-effort decode of the bearer token into a ContextVar so
    # the Chatter field-tracking listener knows who triggered a change. Added right
    # after SecurityHeaders so it runs close to the endpoint; never rejects.
    add_actor_context_middleware(app)

    # CSRF Middleware — runs between CORS and SecurityHeaders in execution order:
    # rate_limit → ip_restriction → cors → csrf → security_headers → handler
    add_csrf_middleware(app)

    # CORS Middleware — validates Origin, handles OPTIONS preflight
    add_cors_middleware(app)

    # IP Restriction Middleware
    app.add_middleware(IPRestrictionMiddleware)

    # Rate limiting (SlowAPIMiddleware runs outermost — added after CORS)
    add_rate_limit_middleware(app)

    # Request metrics (outermost, so a rate-limited request is counted too).
    # No-op unless METRICS_PORT is set; see core/observability.py.
    init_metrics(app)

    # Global exception handlers — registered after rate-limit so our handler
    # overrides slowapi's default RateLimitExceeded handler.
    register_exception_handlers(app)

    # Register API routes from modules
    register_modules(app)

    # Register Chatter's SQLAlchemy field-tracking listeners (importing the module
    # is what attaches the before/after-flush events to the Session class).
    import api.v1.chatter.tracking  # noqa: F401

    # `@shared_task` binds to whichever Celery app is "current" at call time.
    # Only the worker/beat containers invoke `celery -A app.celery_app`, which
    # configures that app (real broker URL, task_always_eager in tests) — the
    # FastAPI process never did, since nothing here called `.delay()` before
    # the Support module. Importing it is what makes `.delay()` calls issued
    # from a request handler dispatch through the correctly configured app.
    # (`from app import celery_app`, not `import app.celery_app` — the latter
    # binds the name `app` in this scope, clobbering the FastAPI instance below.)
    from app import celery_app  # noqa: F401

    # Sync permissions/roles into the database at startup.
    # Note: get_db() is a generator used for FastAPI dependency injection.
    db = SessionLocal()
    try:
        sync_security_groups(db)

        from api.v1.security_groups.services import (
            backfill_companion_group_memberships,
            backfill_default_group_memberships,
        )

        backfill_default_group_memberships(db)
        backfill_companion_group_memberships(db)

        _seed_sequences(db)
        _seed_accounting(db)
        _seed_products(db)
        _seed_inventory(db)
        _seed_study_radar(db)
        _seed_substance_tracker(db)
        _seed_test_management(db)
        _seed_qadm(db)
        _seed_deviation_tracker(db)
        _seed_environmental(db)
        _seed_sales(db)
        _seed_crm(db)
        _seed_chatter(db)
    finally:
        db.close()

    return app
