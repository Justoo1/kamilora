import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from core.model import Base
from core.model_loader import auto_import_models

# Alembic Config object — gives access to values in alembic.ini
alembic_config = context.config

if alembic_config.config_file_name is not None:
    fileConfig(alembic_config.config_file_name)

# Override sqlalchemy.url from DATABASE_URL environment variable if set
database_url = os.environ.get("DATABASE_URL")
if database_url:
    alembic_config.set_main_option("sqlalchemy.url", database_url)

# ── Region-scoped migrations ──────────────────────────────────────────────────
# ACTIVE_REGION is set from the REGION env var (matches the compose REGION).
# Use region_only() inside a migration's upgrade()/downgrade() to gate DDL that
# should only run in specific deployments:
#
#     from alembic import op
#     from app.alembic.env import region_only
#
#     def upgrade() -> None:
#         if not region_only("ke"):
#             return  # skip this migration outside Kenya
#         op.execute("ALTER TABLE ...")
ACTIVE_REGION: str = os.environ.get("REGION", "us")


def region_only(*regions: str) -> bool:
    """Return True only when the active deployment region is one of *regions*."""
    return ACTIVE_REGION in regions


# Auto-import all models so Alembic can detect schema changes
auto_import_models("api.v1")
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode (no DB connection required)."""
    url = alembic_config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode (connects to the DB)."""
    connectable = engine_from_config(
        alembic_config.get_section(alembic_config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
