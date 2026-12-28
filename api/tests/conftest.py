"""A throwaway ClickHouse database with a fct_ad_daily shaped like the dbt model."""
import uuid
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from adops_api.app import clickhouse_client, create_app

COLUMNS = ["platform", "account_id", "campaign_id", "ad_id", "day", "impressions", "clicks", "cost", "cv", "loaded_at"]


@pytest.fixture
def ch():
    try:
        client = clickhouse_client()
    except Exception as e:
        pytest.skip(f"ClickHouse not reachable, run `make up`: {e}")
    db = f"test_{uuid.uuid4().hex[:8]}"
    client.command(f"CREATE DATABASE {db}")
    client.command(f"""CREATE TABLE {db}.fct_ad_daily (
        platform String, account_id String, campaign_id String, ad_id String, day Date,
        impressions UInt64, clicks UInt64, cost Int64, cv Float64, loaded_at DateTime64(3, 'UTC')
    ) ENGINE = MergeTree ORDER BY (account_id, ad_id, day)""")
    yield client, db
    client.command(f"DROP DATABASE {db}")


@pytest.fixture
def add_rows(ch):
    client, db = ch

    def add(*rows):
        client.insert(f"{db}.fct_ad_daily", [list(r) for r in rows], column_names=COLUMNS)
    return add


@pytest.fixture
def api(ch):
    return TestClient(create_app(*ch))


def row(ad_id, day, cost, cv, *, account="hana", campaign="c1", platform="google", loaded_at=None):
    return (platform, account, campaign, ad_id, day, 1000, 50, cost, cv,
            loaded_at or datetime(2026, 12, 8, 1, 0, tzinfo=timezone.utc))


D1 = date(2026, 12, 1)


@pytest.fixture
def pg():
    """A throwaway, migrated Postgres database."""
    import psycopg
    from adops_rules.store import migrate
    try:
        admin = psycopg.connect("postgresql://adops:adops@localhost:5432/adops", autocommit=True)
    except psycopg.OperationalError as e:
        pytest.skip(f"Postgres not reachable, run `make up`: {e}")
    name = f"test_{uuid.uuid4().hex[:8]}"
    admin.execute(f"CREATE DATABASE {name}")
    conn = psycopg.connect(f"postgresql://adops:adops@localhost:5432/{name}", autocommit=True)
    migrate(conn)
    yield conn
    conn.close()
    admin.execute(f"DROP DATABASE {name}")


@pytest.fixture
def ops_api(ch, pg):
    return TestClient(create_app(*ch, pg=pg))


@pytest.fixture(scope="session", autouse=True)
def tracing():
    """A real (exporter-less) tracer provider, so request spans have trace ids to store."""
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    trace.set_tracer_provider(TracerProvider())
