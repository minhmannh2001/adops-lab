"""Daily ingest: plan -> fetch raw (one task per account x day) -> load warehouse.

Thin layer: all logic lives in adops_ingest. The day comes from data_interval_start,
never now(), so reruns, retries and backfills each process their own day.
"""
import logging
import sys
from contextlib import contextmanager
from datetime import date, timedelta

import pendulum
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
        "lookback_days": Param(0, type="integer", minimum=0, description="Also refetch the N previous days"),
    },
    tags=["adops"],
)
def adops_daily():
    @task
    def plan(data_interval_start=None, params=None) -> list[dict]:
        jobs = plan_jobs(data_interval_start, params["account_id"], params["lookback_days"])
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

    load.expand(fetched=fetch.expand(job=plan()))


adops_daily()
