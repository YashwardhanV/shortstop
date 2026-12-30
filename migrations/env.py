from alembic import context
from sqlalchemy import create_engine, pool

import oppslab.models  # noqa: F401  Adds its tables to Base.
from shortstop.config import Settings
from shortstop.models import Base

url = context.config.attributes.get("url") or Settings().database_url
engine = create_engine(url, poolclass=pool.NullPool)

with engine.connect() as connection:
    context.configure(
        connection=connection, target_metadata=Base.metadata, include_schemas=True
    )
    with context.begin_transaction():
        context.run_migrations()
