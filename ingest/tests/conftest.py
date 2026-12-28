"""Integration fixtures: a throwaway ClickHouse database and S3 bucket per test."""
import uuid

import boto3
import clickhouse_connect
import pytest
from fastapi.testclient import TestClient

import app as fake_ads
from adops_ingest.google import GoogleAdapter
from adops_ingest.resilient_http import ResilientHttp
from adops_ingest.raw_store import RawStore
from adops_ingest.warehouse import Warehouse


@pytest.fixture
def ch():
    try:
        client = clickhouse_connect.get_client(host="localhost", port=8123, username="adops", password="adops")
    except Exception as e:  # stack not running
        pytest.skip(f"ClickHouse not reachable, run `make up`: {e}")
    db = f"test_{uuid.uuid4().hex[:8]}"
    client.command(f"CREATE DATABASE {db}")
    yield client, db
    client.command(f"DROP DATABASE {db}")


@pytest.fixture
def s3():
    client = boto3.client("s3", endpoint_url="http://localhost:8333", region_name="us-east-1",
                          aws_access_key_id="any", aws_secret_access_key="any")
    bucket = f"test-{uuid.uuid4().hex[:8]}"
    client.create_bucket(Bucket=bucket)
    yield client, bucket
    for obj in client.list_objects_v2(Bucket=bucket).get("Contents", []):
        client.delete_object(Bucket=bucket, Key=obj["Key"])
    client.delete_bucket(Bucket=bucket)


@pytest.fixture
def deps(ch, s3):
    wh = Warehouse(*ch)
    wh.create_schema()
    return GoogleAdapter(ResilientHttp(TestClient(fake_ads.app)), base_url=""), RawStore(*s3), wh


@pytest.fixture(autouse=True)
def all_conversions_in():
    """Pin fake-ads' "today" long after the test days, or Meta numbers would depend on the run date."""
    from datetime import date
    fake_ads.app.state.fake_today = date(2030, 1, 1)
    yield
    fake_ads.app.state.fake_today = None
