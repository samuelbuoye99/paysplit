"""Prepare the database for a local run.

* SQLite (the default, a single file): create the schema directly. Alembic's
  migrations target PostgreSQL, which is what production runs; SQLite exists
  for a zero-setup local demo and for CI.
* PostgreSQL (Neon, docker compose): run ``alembic upgrade head``, exactly
  what the Docker image does on boot.

    python scripts/dev_setup.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from alembic import command
from alembic.config import Config

import app.models  # noqa: F401  (register every table)
from app.database import Base, engine


def main() -> None:
    if engine.url.get_backend_name() == "sqlite":
        Base.metadata.create_all(engine)
        print(f"SQLite schema ready at {engine.url.database}")
        return

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    print(f"Migrations applied to {engine.url.get_backend_name()} database")


if __name__ == "__main__":
    main()
