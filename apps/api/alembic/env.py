"""Alembic migration environment for FROSTLINE PostgreSQL + PostGIS."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from frostline.agent import models as _agent_models  # noqa: F401
from frostline.community import models as _community_models  # noqa: F401
from frostline.core.config import get_settings
from frostline.db import models as _models  # noqa: F401
from frostline.db.base import Base
from frostline.digital_twin import models as _twin_models  # noqa: F401
from frostline.events import models as _events_models  # noqa: F401
from frostline.geospatial import models as _geo_models  # noqa: F401
from frostline.isolation import models as _iso_models  # noqa: F401
from frostline.operations import models as _ops_models  # noqa: F401
from frostline.resources import models as _res_models  # noqa: F401
from frostline.vision import models as _vision_models  # noqa: F401
from frostline.weather import models as _weather_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_sync_url() -> str:
    return get_settings().database_url_sync


def include_object(obj, name, type_, reflected, compare_to):
    # Exclude PostGIS internal spatial_ref_sys table from autogenerate diffs.
    if type_ == "table" and name in {"spatial_ref_sys", "geometry_columns", "geography_columns"}:
        return False
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=_get_sync_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _get_sync_url()
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
