"""Daily pipeline: plan -> fetch raw (one task per account x day) -> load -> dbt run -> dbt test -> evaluate_rules.

Thin layer: all logic lives in adops_ingest. The day comes from data_interval_start,
never now(), so reruns, retries and backfills each process their own day.
"""
import logging
import sys
from contextlib import contextmanager
from datetime import date, timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import Param, dag, get_current_context, task
from airflow.timetables.interval import CronDataIntervalTimetable
from opentelemetry import trace

from adops_ingest.pipeline import fetch_to_raw, load_from_raw
from adops_ingest.planner import plan_jobs
from adops_ingest.runtime import connect


@contextmanager
def task_scope(platform: str):
    """Real clients for one task; every log line and span inside carries dag_run_id.
    Logs go to stdout: Airflow files stderr lines as level=error."""
    ctx = get_current_context()
    run_id, task_id = ctx["dag_run"].run_id, ctx["ti"].task_id
    old = logging.getLogRecordFactory()

    def factory(*a, **k):
        record = old(*a, **k)
        record.dag_run_id = run_id
        return record

    logging.setLogRecordFactory(factory)
    try:
        with connect(platform, service="adops-airflow", log_stream=sys.stdout) as deps, trace.get_tracer(__name__).start_as_current_span(
                f"airflow {task_id}", attributes={"airflow.dag_run_id": run_id, "airflow.task_id": task_id}):
            yield deps
    finally:
        logging.setLogRecordFactory(old)


@dag(
    schedule=CronDataIntervalTimetable("0 0 * * *", timezone="Asia/Tokyo"),  # interval = one JST day
    start_date=pendulum.datetime(2026, 12, 20, tz="Asia/Tokyo"),
    catchup=True,
    max_active_runs=2,  # backfills must not blow the API quota
    default_args={"retries": 2, "retry_delay": timedelta(seconds=30)},
    params={
        "account_id": Param(None, type=["null", "string"], description="Only this account (onboarding)"),
        # null: each platform's window (Meta 28, Google 14) for late conversions. Backfills should pass 0.
        "lookback_days": Param(None, type=["null", "integer"], minimum=0, description="Also refetch the N previous days"),
    },
    tags=["adops"],
)
def adops_daily():
    @task
    def plan(data_interval_start=None, dag_run=None, params=None) -> list[dict]:
        # Airflow 3: a manual trigger without --logical-date has no data interval. Then take the last
        # finished day before the trigger. run_after is stored on the run, so retries get the same day.
        start = data_interval_start or dag_run.run_after - timedelta(days=1)
        jobs = plan_jobs(start, params["account_id"], params["lookback_days"])
        return [{**j, "day": j["day"].isoformat()} for j in jobs]  # XCom stays plain JSON

    @task(map_index_template="{{ job.platform }} {{ job.account_id }} {{ job.day }}")
    def fetch(job: dict) -> dict:
        with task_scope(job["platform"]) as (adapter, raw, _):
            key = fetch_to_raw(job["account_id"], date.fromisoformat(job["day"]), adapter=adapter, raw=raw)
        return {"platform": job["platform"], "raw_key": key}

    @task(map_index_template="{{ fetched.raw_key }}")
    def load(fetched: dict) -> int:
        with task_scope(fetched["platform"]) as (adapter, raw, wh):
            return load_from_raw(fetched["raw_key"], adapter=adapter, raw=raw, wh=wh)

    # dbt rebuilds whole tables: two runs at once (backfill) would race on the same table.
    dbt = "cd /opt/adops/dbt && /home/airflow/dbt-venv/bin/dbt {} --profiles-dir . --target-path /tmp/dbt-target --log-path /tmp/dbt-logs"
    dbt_run = BashOperator(task_id="dbt_run", bash_command=dbt.format("run"), max_active_tis_per_dag=1)
    # Unit tests ran in CI (`make test`); here only data tests on real rows. Bad data stays bad: no retry.
    dbt_test = BashOperator(task_id="dbt_test", bash_command=dbt.format("test --exclude-resource-type unit_test"),
                            max_active_tis_per_dag=1, retries=0)

    @task
    def evaluate_rules(data_interval_start=None, dag_run=None) -> int:
        """Runs only if dbt_test passed: rules never act on data that failed its checks."""
        import os

        import clickhouse_connect
        import httpx
        import psycopg
        from adops_rules.engine import AdState
        from adops_rules.job import evaluate_rules as run
        from adops_ingest.planner import JST
        from adops_ingest.resilient_http import ResilientHttp
        from adops_ingest.telemetry import setup_telemetry

        env = os.environ.get
        providers = setup_telemetry("adops-airflow", otlp_endpoint=env("OTLP_ENDPOINT"), log_stream=sys.stdout)
        start = data_interval_start or dag_run.run_after - timedelta(days=1)
        window_end = start.astimezone(JST).date()  # same day the fetches of this run were for
        ch = clickhouse_connect.get_client(host=env("CLICKHOUSE_HOST", "localhost"), username="adops", password="adops")

        # Same retries as the fetches: one 500 from the platform must not fail the whole task.
        api = ResilientHttp(httpx.Client(timeout=30))

        def ad_states(account_id: str) -> dict:
            res = api.get(f"{env('FAKE_ADS_URL')}/_state/ads", params={"account_id": account_id}, limit_key=account_id)
            return {a["ad_id"]: AdState(a["status"], a["daily_budget"]) for a in res.json()}

        try:
            with psycopg.connect(env("PG_DSN"), autocommit=True) as pg:
                new = run(ch, pg, ad_states, window_end)
            logging.getLogger(__name__).info("rules evaluated", extra={"window_end": str(window_end), "new_proposals": new})
            return new
        finally:
            for p in providers:
                p.shutdown()

    load.expand(fetched=fetch.expand(job=plan())) >> dbt_run >> dbt_test >> evaluate_rules()


adops_daily()
