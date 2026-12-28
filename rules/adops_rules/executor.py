"""Executor: claims approved actions from Postgres and applies them on the platform. Runs as its own process."""
from opentelemetry import propagate, trace
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from adops_ingest.resilient_http import ApiError, ResilientHttp
from adops_rules import guardrail
from adops_rules.engine import AdState

tracer = trace.get_tracer(__name__)
LEASE = "30 seconds"
CLAIM = """
UPDATE actions SET status = 'EXECUTING', claimed_by = %(worker)s, lease_until = now() + %(lease)s::interval,
                   attempts = attempts + 1, updated_at = now()
WHERE id = (SELECT id FROM actions WHERE status = 'APPROVED' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
  -- Kill switch on: claim nothing. Checked in the same statement, so no action slips through after it is set.
  AND NOT (SELECT value FROM system_flags WHERE name = 'kill_switch')
RETURNING *"""
# What the guardrail needs from history: this ad's recent changes and the account's count today (JST day).
HISTORY = """
SELECT coalesce(array_agg(coalesce(executed_at, updated_at)) FILTER (WHERE ad_id = %(ad)s), '{}'),
       count(*) FILTER (WHERE account_id = %(account)s
                          AND coalesce(executed_at, updated_at) >= date_trunc('day', now() AT TIME ZONE 'Asia/Tokyo')
                                                                   AT TIME ZONE 'Asia/Tokyo')
FROM actions
WHERE status IN ('DONE', 'EXECUTING') AND id <> %(id)s AND platform = %(platform)s
  AND coalesce(executed_at, updated_at) > now() - interval '2 days'
"""


def claim(conn, worker: str) -> dict | None:
    """Take one APPROVED action. SKIP LOCKED: concurrent executors never get the same row.
    EXECUTING is committed before the platform call, so a crash leaves a trace of the attempt."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(CLAIM, {"worker": worker, "lease": LEASE}).fetchone()


def _change(action: str, after: str) -> dict:
    """Always absolute: "status PAUSED", "budget 12000", never "+20%"."""
    if action == "pause":
        return {"status": "PAUSED"}
    return {"daily_budget": int(after)}


def _guard(conn, http: ResilientHttp, base_url: str, action: dict) -> guardrail.Decision:
    """Check against the ad's live state on the platform, not the state when the rule proposed it."""
    ads = http.get(f"{base_url}/_state/ads", params={"account_id": action["account_id"]}).json()
    live = next(a for a in ads if a["ad_id"] == action["ad_id"])
    ad_history, account_today = conn.execute(HISTORY, {"ad": action["ad_id"], "account": action["account_id"],
                                                       "id": action["id"], "platform": action["platform"]}).fetchone()
    return guardrail.check(action, AdState(live["status"], live["daily_budget"]), ad_history, account_today,
                           now=conn.execute("SELECT now()").fetchone()[0])


def _finish(conn, action: dict, status: str, decision: guardrail.Decision | None = None, error: str | None = None) -> dict:
    record = decision and {"verdict": decision.verdict, "reason": decision.reason, "requested": action["after_value"]}
    # ponytail: a manual span instead of psycopg auto-instrumentation, which would add a root trace per idle poll.
    with tracer.start_as_current_span("postgres UPDATE actions", attributes={"db.system": "postgresql"}), conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "UPDATE actions SET status = %(status)s, error = %(error)s, lease_until = NULL, updated_at = now(), "
            "after_value = %(after)s, guardrail = %(guardrail)s, "
            "executed_at = CASE WHEN %(status)s = 'DONE' THEN now() END WHERE id = %(id)s RETURNING *",
            {"status": status, "error": error, "id": action["id"], "guardrail": Jsonb(record) if record else None,
             "after": decision.after if decision else action["after_value"]}).fetchone()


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
            decision = _guard(conn, http, base_url, action)
            span.set_attribute("guardrail.verdict", decision.verdict)
            if decision.verdict == "deny":
                return _finish(conn, action, "BLOCKED", decision)
            http.post(f"{base_url}/_state/ads/{action['ad_id']}", json=_change(action["action"], decision.after),
                      headers={"Idempotency-Key": action["idempotency_key"]})
        except ApiError as e:  # ponytail: any failure is final; retry / UNKNOWN / reconcile come in #14
            span.set_status(trace.StatusCode.ERROR, str(e))
            return _finish(conn, action, "FAILED", error=str(e))
        return _finish(conn, action, "DONE", decision)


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
