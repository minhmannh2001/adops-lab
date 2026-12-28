"""Postgres side of rules and actions. Plain SQL; migrations are numbered files applied once."""
from dataclasses import asdict
from datetime import datetime, timezone
from importlib.resources import files

from opentelemetry import propagate
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from adops_rules.engine import Proposal, Rule


def migrate(conn) -> list[str]:
    """Apply migrations/NNN_*.sql not yet in schema_migrations, in order. Safe to call from several processes."""
    applied = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(4242)")  # API and DAG may start together
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz DEFAULT now())")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for f in sorted(files("adops_rules.migrations").iterdir(), key=lambda f: f.name):
            if f.name.endswith(".sql") and f.name not in done:
                conn.execute(f.read_text())
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
                applied.append(f.name)
    return applied


def create_rule(conn, spec: dict) -> Rule:
    """Validates before storing: a rule outside the allowed metrics/ops never reaches the table."""
    Rule.model_validate({**spec, "id": 0})
    rule_id = conn.execute("INSERT INTO rules (spec) VALUES (%s) RETURNING id", (Jsonb(spec),)).fetchone()[0]
    return Rule.model_validate({**spec, "id": rule_id})


def list_rules(conn) -> list[Rule]:
    return [Rule.model_validate({**spec, "id": i}) for i, spec in conn.execute("SELECT id, spec FROM rules ORDER BY id")]


def set_enabled(conn, rule_id: int, enabled: bool) -> Rule | None:
    row = conn.execute("UPDATE rules SET spec = spec || jsonb_build_object('enabled', %s::boolean) WHERE id = %s "
                       "RETURNING id, spec", (enabled, rule_id)).fetchone()
    return Rule.model_validate({**row[1], "id": row[0]}) if row else None


def save_proposals(conn, proposals: list[Proposal]) -> int:
    """Insert new proposals; ones already stored (same idempotency key) are skipped. Returns how many were new."""
    new = 0
    for p in proposals:
        row = asdict(p)
        row.pop("auto")
        cur = conn.execute(
            "INSERT INTO actions (idempotency_key, rule_id, platform, account_id, ad_id, action, before_value, "
            "after_value, reason, status, actor) VALUES (%(idempotency_key)s, %(rule_id)s, %(platform)s, %(account_id)s, "
            "%(ad_id)s, %(action)s, %(before)s, %(after)s, %(reason)s, %(status)s, %(actor)s) "
            "ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
            {**row, "reason": Jsonb(row["reason"]), "actor": f"rule:{p.rule_id}"})
        if (inserted := cur.fetchone()) is None:
            continue
        new += 1
        if p.auto:  # PROPOSED then APPROVED, two audit rows; the trace is the current one (the DAG task's)
            carrier = {}
            propagate.inject(carrier)
            approve(conn, inserted[0], traceparent=carrier.get("traceparent"), actor="rule")
    return new


class Conflict(Exception):
    """The action is in a state the requested transition cannot start from."""


def _transition(conn, action_id: int, to: str, done: set[str], **extra) -> dict | None:
    """PROPOSED -> `to`. Repeating it (already in `done`) changes nothing: double clicks are harmless."""
    sets = "".join(f", {k} = %({k})s" for k in extra)
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(f"UPDATE actions SET status = %(to)s, updated_at = now(){sets} "
                          "WHERE id = %(id)s AND status = 'PROPOSED' RETURNING *",
                          {"to": to, "id": action_id, **extra}).fetchone()
        if row:
            return row
        row = cur.execute("SELECT * FROM actions WHERE id = %s", (action_id,)).fetchone()
    if row and row["status"] not in done:
        raise Conflict(f"action {action_id} is {row['status']}")
    return row


def approve(conn, action_id: int, traceparent: str | None = None, actor: str = "operator") -> dict | None:
    """None if the action does not exist; Conflict if it was rejected or is a dry run.
    actor: "operator" (no login in this demo; a real system takes the signed-in user) or "rule" (auto)."""
    return _transition(conn, action_id, "APPROVED", {"APPROVED", "EXECUTING", "DONE"}, traceparent=traceparent,
                       approved_at=datetime.now(timezone.utc), actor=actor)


def reject(conn, action_id: int, actor: str = "operator") -> dict | None:
    return _transition(conn, action_id, "REJECTED", {"REJECTED"}, actor=actor)


def list_audit(conn, action_id: int | None = None, limit: int = 500) -> list[dict]:
    """Oldest first for one action (its story); newest first across all actions."""
    order = "id" if action_id is not None else "id DESC"
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(f"SELECT * FROM audit WHERE %(a)s::bigint IS NULL OR action_id = %(a)s ORDER BY {order} "
                           "LIMIT %(n)s", {"a": action_id, "n": limit}).fetchall()


def kill_switch(conn) -> bool:
    return conn.execute("SELECT value FROM system_flags WHERE name = 'kill_switch'").fetchone()[0]


def set_kill_switch(conn, on: bool) -> bool:
    conn.execute("UPDATE system_flags SET value = %s, updated_at = now() WHERE name = 'kill_switch'", (on,))
    return on


def list_actions(conn, status: str | None = None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute("SELECT * FROM actions WHERE %(s)s::text IS NULL OR status = %(s)s ORDER BY id DESC",
                           {"s": status}).fetchall()


if __name__ == "__main__":
    # The compose `migrate` service runs this once before the API and Airflow start.
    import os

    import psycopg

    with psycopg.connect(os.environ["PG_DSN"], autocommit=True) as conn:
        print("applied:", migrate(conn) or "nothing new")
