"""A throwaway ClickHouse database with a fct_ad_daily shaped like the dbt model."""
import uuid
from datetime import date, datetime, timezone

import clickhouse_connect
import pytest
from fastapi.testclient import TestClient

from adops_api.app import create_app

COLUMNS = ["platform", "account_id", "campaign_id", "ad_id", "day", "impressions", "clicks", "cost", "cv", "loaded_at"]


@pytest.fixture
def ch():
    try:
        client = clickhouse_connect.get_client(host="localhost", port=8123, username="adops", password="adops")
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
