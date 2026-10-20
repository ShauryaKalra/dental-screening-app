from alembic import context
from sqlalchemy import create_engine
from sqlmodel import SQLModel

from backend.app import db  # noqa: F401  (registers the models on SQLModel.metadata)

target_metadata = SQLModel.metadata


def run() -> None:
    url = context.config.get_main_option("sqlalchemy.url")
    engine = create_engine(url)
    with engine.connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=url.startswith("sqlite"))
        with context.begin_transaction():
            context.run_migrations()


run()
