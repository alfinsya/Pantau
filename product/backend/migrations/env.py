from alembic import context
from sqlalchemy import create_engine, pool

from pantau.settings import migration_url


def run_migrations():
    engine = create_engine(migration_url(), poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
