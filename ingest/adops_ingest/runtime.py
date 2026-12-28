"""Builds real clients from env vars. Shared by the CLI and the Airflow DAG."""
import os
import sys
from contextlib import contextmanager

import boto3
import clickhouse_connect
import httpx

from adops_ingest.platforms import ADAPTERS
from adops_ingest.raw_store import RawStore
from adops_ingest.resilient_http import ResilientHttp
from adops_ingest.telemetry import setup_telemetry
from adops_ingest.warehouse import Warehouse


@contextmanager
def connect(platform: str, service: str = "adops-ingest", log_stream=sys.stderr):
    """Yields (adapter, raw, wh); flushes spans and metrics on exit."""
    env = os.environ.get
    providers = setup_telemetry(service, otlp_endpoint=env("OTLP_ENDPOINT", "http://localhost:4318"),
                                log_stream=log_stream)
    ch = clickhouse_connect.get_client(host=env("CLICKHOUSE_HOST", "localhost"), port=int(env("CLICKHOUSE_PORT", "8123")),
                                       username=env("CLICKHOUSE_USER", "adops"), password=env("CLICKHOUSE_PASSWORD", "adops"))
    s3 = boto3.client("s3", endpoint_url=env("S3_ENDPOINT", "http://localhost:8333"), region_name="us-east-1",
                      aws_access_key_id="any", aws_secret_access_key="any")  # SeaweedFS dev: no auth
    wh = Warehouse(ch, env("CLICKHOUSE_DB", "adops"))
    wh.create_schema()
    try:
        with httpx.Client(timeout=30) as http:
            # Client limit kept below the platform's so the token bucket, not 429s, paces us.
            resilient = ResilientHttp(http, rate=float(env("API_RATE_PER_ACCOUNT", "2")), burst=2)
            extra = {"page_size": int(env("PAGE_SIZE"))} if env("PAGE_SIZE") else {}  # else each adapter's default
            adapter = ADAPTERS[platform](resilient, base_url=env("FAKE_ADS_URL", "http://localhost:8080"), **extra)
            yield adapter, RawStore(s3, env("S3_BUCKET", "raw")), wh
    finally:
        for p in providers:
            p.shutdown()
