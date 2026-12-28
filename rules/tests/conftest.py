"""A throwaway Postgres database per test, migrated from scratch."""
import uuid

import psycopg
import pytest

from adops_rules.store import migrate

ADMIN = "postgresql://adops:adops@localhost:5432/adops"


@pytest.fixture
def db():
    try:
        admin = psycopg.connect(ADMIN, autocommit=True)
    except psycopg.OperationalError as e:
        pytest.skip(f"Postgres not reachable, run `make up`: {e}")
    name = f"test_{uuid.uuid4().hex[:8]}"
    admin.execute(f"CREATE DATABASE {name}")
    conn = psycopg.connect(f"postgresql://adops:adops@localhost:5432/{name}", autocommit=True)
    migrate(conn)
    yield conn
    conn.close()
    admin.execute(f"DROP DATABASE {name}")
    admin.close()
