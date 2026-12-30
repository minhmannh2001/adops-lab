"""Executor: claims approved actions from Postgres and applies them on the platform. Runs as its own process."""
import logging

import httpx
from opentelemetry import metrics, propagate, trace
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from adops_ingest.resilient_http import ApiError, ResilientHttp
from adops_rules import guardrail
from adops_rules.engine import AdState

tracer = trace.get_tracer(__name__)
log = logging.getLogger(__name__)
# Exported as adops_action_latency_seconds_bucket{status=...}: Approve click to final state, queue wait included.
_latency = metrics.get_meter(__name__).create_histogram(
    "adops.action.latency", unit="s", description="Time from approval to DONE / FAILED / BLOCKED")
LEASE = "30 seconds"
MAX_ATTEMPTS = 3
CLAIM = """
UPDATE actions SET status = 'EXECUTING', claimed_by = %(worker)s, actor = 'executor:' || %(worker)s, error = NULL, lease_until = now() + %(lease)s::interval,
                   attempts = attempts + 1, updated_at = now()
WHERE id = (SELECT id FROM actions WHERE status = 'APPROVED' AND coalesce(retry_at, '-infinity') <= now()
            ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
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


def claim(conn, worker: str, lease: str = LEASE) -> dict | None:
    """Take one APPROVED action. SKIP LOCKED: concurrent executors never get the same row.
    EXECUTING is committed before the platform call, so a crash leaves a trace of the attempt."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(CLAIM, {"worker": worker, "lease": lease}).fetchone()


def _change(action: str, after: str) -> dict:
    """Always absolute: "status PAUSED", "budget 12000", never "+20%"."""
    if action == "pause":
        return {"status": "PAUSED"}
    return {"daily_budget": int(after)}


def _live(http: ResilientHttp, base_url: str, action: dict) -> dict | None:
    ads = http.get(f"{base_url}/_state/ads", params={"account_id": action["account_id"]}).json()
    return next((a for a in ads if a["ad_id"] == action["ad_id"]), None)


def _guard(conn, live: dict, action: dict) -> guardrail.Decision:
    """Check against the ad's live state on the platform, not the state when the rule proposed it."""
    ad_history, account_today = conn.execute(HISTORY, {"ad": action["ad_id"], "account": action["account_id"],
                                                       "id": action["id"], "platform": action["platform"]}).fetchone()
    return guardrail.check(action, AdState(live["status"], live["daily_budget"]), ad_history, account_today,
                           now=conn.execute("SELECT now()").fetchone()[0])


def _update(conn, action_id: int, sql: str, **params) -> dict:
    """actions.actor is left as set when this turn began (claim: executor, reconcile grab: reconcile),
    so the audit trigger records who made each later change too."""
    # ponytail: a manual span instead of psycopg auto-instrumentation, which would add a root trace per idle poll.
    with tracer.start_as_current_span("postgres UPDATE actions", attributes={"db.system": "postgresql"}), \
            conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(f"UPDATE actions SET updated_at = now(), {sql} WHERE id = %(id)s RETURNING *",
                           {"id": action_id, **params}).fetchone()


def _finish(conn, action: dict, status: str, error: str | None = None) -> dict:
    row = _update(conn, action["id"], "status = %(status)s, error = %(error)s, lease_until = NULL, retry_at = NULL, "
                  "executed_at = CASE WHEN %(status)s = 'DONE' THEN now() END", status=status, error=error)
    if row["approved_at"]:
        _latency.record((row["updated_at"] - row["approved_at"]).total_seconds(), {"status": status})
    return row


def _retry_or_fail(conn, action: dict, error: str) -> dict:
    """Temporary error: back to APPROVED, claimable again after 10 s x attempts; FAILED after MAX_ATTEMPTS."""
    if action["attempts"] >= MAX_ATTEMPTS:
        return _finish(conn, action, "FAILED", f"gave up after {action['attempts']} attempts: {error}")
    return _update(conn, action["id"], "status = 'APPROVED', error = %(error)s, lease_until = NULL, "
                   "retry_at = now() + %(wait)s * interval '1 second'", error=error, wait=10 * action["attempts"])


def _on_error(conn, action: dict, e: ApiError, sent: bool) -> dict:
    if e.status == 0 and sent and isinstance(e.__cause__, (httpx.ReadTimeout, httpx.WriteTimeout)):
        # The request went out but no answer came back: it may or may not have been applied. Do not guess.
        return _update(conn, action["id"], "status = 'UNKNOWN', error = %(error)s, lease_until = NULL", error=str(e))
    if e.status == 0 or e.status == 429 or e.status >= 500:
        return _retry_or_fail(conn, action, str(e))
    return _finish(conn, action, "FAILED", str(e))  # other 4xx: the request itself is wrong, retrying cannot help


def run_once(conn, http: ResilientHttp, worker: str, base_url: str = "", lease: str = LEASE) -> dict | None:
    """Claim and execute one action. Returns it in its final state, or None if there was nothing to do.
    http should not retry by itself (max_attempts=1): retries go through the queue, and a timed-out write
    must become UNKNOWN instead of being sent again blindly."""
    action = claim(conn, worker, lease)
    if action is None:
        return None
    # Continue the trace of the Approve click: one trace from UI to platform, across the queue.
    with tracer.start_as_current_span("execute action", context=_parent(action), attributes={
            "action.id": action["id"], "action.type": action["action"], "ad.id": action["ad_id"], "worker": worker}) as span:
        return _logged("executed", _execute(conn, http, base_url, action, span))


def _logged(step: str, action: dict) -> dict:
    """Logged inside the action's span, so the line carries its trace_id (Tempo -> Loki link)."""
    log.info(f"action {step}", extra={k: action[k] for k in ("id", "action", "ad_id", "status", "attempts")})
    return action


def _execute(conn, http: ResilientHttp, base_url: str, action: dict, span) -> dict:
    try:
        live = _live(http, base_url, action)
    except ApiError as e:
        return _on_error(conn, action, e, sent=False)
    if live is None:
        return _finish(conn, action, "FAILED", f"ad {action['ad_id']} not found on the platform")
    decision = _guard(conn, live, action)
    span.set_attribute("guardrail.verdict", decision.verdict)
    # Written before the call: if we die or time out, reconcile knows exactly what we meant to set.
    action = _update(conn, action["id"], "after_value = %(after)s, guardrail = %(g)s", after=decision.after,
                     g=Jsonb({"verdict": decision.verdict, "reason": decision.reason,
                              "requested": action["after_value"]}))
    if decision.verdict == "deny":
        return _finish(conn, action, "BLOCKED")
    try:
        http.post(f"{base_url}/_state/ads/{action['ad_id']}", json=_change(action["action"], decision.after),
                  headers={"Idempotency-Key": action["idempotency_key"]})
    except ApiError as e:
        span.set_status(trace.StatusCode.ERROR, str(e))
        return _on_error(conn, action, e, sent=True)
    return _finish(conn, action, "DONE")


def _parent(action: dict):
    return propagate.extract({"traceparent": action["traceparent"]} if action["traceparent"] else {})


RECONCILE = """
UPDATE actions SET lease_until = now() + %(lease)s::interval, updated_at = now(), actor = 'reconcile'
WHERE id = (SELECT id FROM actions
            WHERE status IN ('UNKNOWN', 'EXECUTING') AND coalesce(lease_until, '-infinity') < now()
            ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING *"""


def reconcile_once(conn, http: ResilientHttp, base_url: str = "") -> dict | None:
    """Settle one action we are unsure about: UNKNOWN (timed out), or EXECUTING whose executor died
    (lease expired). Look at the ad on the platform: already as intended -> DONE, otherwise -> run it again."""
    with conn.cursor(row_factory=dict_row) as cur:
        action = cur.execute(RECONCILE, {"lease": LEASE}).fetchone()  # the lease keeps other reconcilers off it
    if action is None:
        return None
    with tracer.start_as_current_span("reconcile action", context=_parent(action),
                                      attributes={"action.id": action["id"], "action.status": action["status"]}):
        try:
            live = _live(http, base_url, action)
        except ApiError:
            return action  # platform unreachable: try again when this lease runs out
        if live and live == {**live, **_change(action["action"], action["after_value"])}:
            return _logged("reconciled", _finish(conn, action, "DONE"))
        return _logged("reconciled", _retry_or_fail(conn, action, f"reconcile: ad not in the intended state ({action['status']})"))


def main():
    """Poll forever: settle one uncertain action, execute one approved action; sleep 1s when both had nothing."""
    import os
    import socket
    import sys
    import time

    import httpx
    import psycopg
    from adops_ingest.telemetry import setup_telemetry

    env = os.environ.get
    setup_telemetry("adops-executor", otlp_endpoint=env("OTLP_ENDPOINT"), log_stream=sys.stdout)
    worker = f"{socket.gethostname()}-{os.getpid()}"
    http = ResilientHttp(httpx.Client(timeout=10), max_attempts=1)  # retries go through the queue
    base_url = env("FAKE_ADS_URL")
    with psycopg.connect(env("PG_DSN"), autocommit=True) as conn:
        log.info("executor started", extra={"worker": worker})
        while True:
            settled = reconcile_once(conn, http, base_url)
            action = run_once(conn, http, worker, base_url)
            if not settled and not action:
                time.sleep(1)


if __name__ == "__main__":
    main()
