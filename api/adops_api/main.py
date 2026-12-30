"""uvicorn adops_api.main:app — real ClickHouse and telemetry from env vars."""
import os

import psycopg
from opentelemetry import metrics
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor

from adops_api.app import clickhouse_client, create_app, register_data_age
from adops_ingest.telemetry import setup_telemetry  # the shared telemetry helper (PRD module 14)

env = os.environ.get
setup_telemetry("adops-api", otlp_endpoint=env("OTLP_ENDPOINT", "http://localhost:4318"))
ch = clickhouse_client(host=env("CLICKHOUSE_HOST", "localhost"), port=int(env("CLICKHOUSE_PORT", "8123")),
                       username=env("CLICKHOUSE_USER", "adops"), password=env("CLICKHOUSE_PASSWORD", "adops"))
PsycopgInstrumentor().instrument()  # Postgres spans (UPDATE actions on Approve) inside request traces
# ponytail: one autocommit connection (psycopg serializes use across threads); a pool when traffic needs it.
pg = psycopg.connect(env("PG_DSN", "postgresql://adops:adops@localhost:5432/adops"), autocommit=True)
app = create_app(ch, env("CLICKHOUSE_DB", "adops"), pg=pg)
register_data_age(metrics.get_meter("adops_api"), ch, env("CLICKHOUSE_DB", "adops"))
