"""Executor: claims approved actions from Postgres and applies them on the platform. Runs as its own process."""
from opentelemetry import propagate, trace
from psycopg.rows import dict_row

from adops_ingest.resilient_http import ApiError, ResilientHttp

tracer = trace.get_tracer(__name__)
LEASE = "30 seconds"
CLAIM = """
UPDATE actions SET status = 'EXECUTING', claimed_by = %(worker)s, lease_until = now() + %(lease)s::interval,
                   attempts = attempts + 1, updated_at = now()
WHERE id = (SELECT id FROM actions WHERE status = 'APPROVED' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING *"""


def claim(conn, worker: str) -> dict | None:
    """Take one APPROVED action. SKIP LOCKED: concurrent executors never get the same row.
    EXECUTING is committed before the platform call, so a crash leaves a trace of the attempt."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(CLAIM, {"worker": worker, "lease": LEASE}).fetchone()


def _change(action: dict) -> dict:
    """Always absolute: "status PAUSED", "budget 12000", never "+20%"."""
    if action["action"] == "pause":
        return {"status": "PAUSED"}
    return {"daily_budget": int(action["after_value"])}


def _finish(conn, action_id: int, status: str, error: str | None = None) -> dict:
    # ponytail: a manual span instead of psycopg auto-instrumentation, which would add a root trace per idle poll.
    with tracer.start_as_current_span("postgres UPDATE actions", attributes={"db.system": "postgresql"}), conn.cursor(row_factory=dict_row) as cur:
        return cur.execute("UPDATE actions SET status = %s, error = %s, lease_until = NULL, updated_at = now(), "
                           "executed_at = CASE WHEN %s = 'DONE' THEN now() END WHERE id = %s RETURNING *",
                           (status, error, status, action_id)).fetchone()


def run_once(conn, http: ResilientHttp, worker: str, base_url: str = "") -> dict | None:
    """Claim and execute one action. Returns it in its final state, or None if there was nothing to do."""
    action = claim(conn, worker)
    if action is None:
        return None
    # Continue the trace of the Approve click: one trace from UI to platform, across the queue.
    parent = propagate.extract({"traceparent": action["traceparent"]} if action["traceparent"] else {})
    with tracer.start_as_current_span("execute action", context=parent, attributes={
            "action.id": action["id"], "action.type": action["action"], "ad.id": action["ad_id"], "worker": worker}) as span:
        try:
            http.post(f"{base_url}/_state/ads/{action['ad_id']}", json=_change(action),
                      headers={"Idempotency-Key": action["idempotency_key"]})
        except ApiError as e:  # ponytail: any failure is final; retry / UNKNOWN / reconcile come in #14
            span.set_status(trace.StatusCode.ERROR, str(e))
            return _finish(conn, action["id"], "FAILED", str(e))
        return _finish(conn, action["id"], "DONE")


def main():
    """Poll forever: execute approved actions one by one, sleep 1s when there is nothing to do."""
    import logging
    import os
    import socket
    import sys
    import time

    import httpx
    import psycopg
    from adops_ingest.telemetry import setup_telemetry

    env = os.environ.get
    setup_telemetry("adops-executor", otlp_endpoint=env("OTLP_ENDPOINT"), log_stream=sys.stdout)
    log = logging.getLogger("executor")
    worker = f"{socket.gethostname()}-{os.getpid()}"
    http = ResilientHttp(httpx.Client(timeout=10))
    with psycopg.connect(env("PG_DSN"), autocommit=True) as conn:
        log.info("executor started", extra={"worker": worker})
        while True:
            if (action := run_once(conn, http, worker, base_url=env("FAKE_ADS_URL"))) is None:
                time.sleep(1)
            else:
                log.info("action executed", extra={k: action[k] for k in ("id", "action", "ad_id", "status")})


if __name__ == "__main__":
    main()
