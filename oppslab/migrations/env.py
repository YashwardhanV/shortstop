from alembic import context
from sqlalchemy import create_engine, pool

from oppslab.config import Settings
from oppslab.models import Base

url = context.config.attributes.get("url") or Settings().database_url
engine = create_engine(url, poolclass=pool.NullPool)

with engine.connect() as connection:
    context.configure(
        connection=connection, target_metadata=Base.metadata, include_schemas=True
    )
    with context.begin_transaction():
        context.run_migrations()
