"""uvicorn adops_api.main:app — real ClickHouse and telemetry from env vars."""
import os

import clickhouse_connect
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from adops_api.app import create_app
from adops_ingest.telemetry import setup_telemetry  # the shared telemetry helper (PRD module 14)

env = os.environ.get
setup_telemetry("adops-api", otlp_endpoint=env("OTLP_ENDPOINT", "http://localhost:4318"))
ch = clickhouse_connect.get_client(host=env("CLICKHOUSE_HOST", "localhost"), port=int(env("CLICKHOUSE_PORT", "8123")),
                                   username=env("CLICKHOUSE_USER", "adops"), password=env("CLICKHOUSE_PASSWORD", "adops"))
app = create_app(ch, env("CLICKHOUSE_DB", "adops"))
FastAPIInstrumentor.instrument_app(app)
