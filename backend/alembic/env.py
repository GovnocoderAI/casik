"""Run migrations on the connection provided by the storage layer."""

from alembic import context

from backend.app.schema import metadata

connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=metadata)
with context.begin_transaction():
    context.run_migrations()
