"""Dashboard API: CPA per ad for one account and a date range, read from dbt's fct_ad_daily."""
from datetime import date, timezone
from typing import Literal

import clickhouse_connect
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ValidationError

from adops_rules import store
from opentelemetry import metrics, propagate, trace
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

tracer = trace.get_tracer(__name__)


def clickhouse_client(host="localhost", port=8123, username="adops", password="adops"):
    """One client for the whole API. FastAPI runs sync endpoints in a thread pool, and a client with a
    session refuses concurrent queries, so sessions are off (we use no temp tables or session settings)."""
    return clickhouse_connect.get_client(host=host, port=port, username=username, password=password,
                                         autogenerate_session_id=False)


def cpa(cost: int, cv: float) -> int | None:
    """Yen per conversion. No conversions means unknown, never 0. The one place CPA is divided."""
    return round(cost / cv) if cv else None


MAX_DAYS = 366
# Columns each grouping keeps. Picked from this fixed map, never from user text, so no SQL injection.
GROUP_COLUMNS = {"ad": ["platform", "campaign_id", "ad_id"], "campaign": ["platform", "campaign_id"], "day": ["day"]}


def register_data_age(meter: metrics.Meter, ch, database: str = "adops") -> None:
    """adops_data_age_seconds: how old the newest loaded data is. Grows while the DAG is not running."""
    def observe(_: CallbackOptions):
        age = ch.query(f"SELECT dateDiff('second', maxOrNull(loaded_at), now64(3)) FROM {database}.fct_ad_daily").first_row[0]
        return [] if age is None else [Observation(age)]
    meter.create_observable_gauge("adops.data.age", callbacks=[observe], unit="s",
                                  description="Seconds since the newest row was loaded into fct_ad_daily")


class EnabledPatch(BaseModel):
    enabled: bool


class KillSwitch(BaseModel):
    on: bool


def create_app(ch, database: str = "adops", pg=None) -> FastAPI:
    """ch: ClickHouse (stats). pg: Postgres (rules, actions)."""
    app = FastAPI(title="Ad Ops Lab API")

    def query(name: str, sql: str, **params):
        with tracer.start_as_current_span(f"clickhouse {name}", attributes={"db.system": "clickhouse", "db.statement": sql}):
            return ch.query(sql, parameters=params)

    @app.get("/api/accounts")
    def accounts():
        return list(query("accounts", f"SELECT DISTINCT account_id, platform FROM {database}.fct_ad_daily ORDER BY account_id")
                    .named_results())

    @app.get("/api/accounts/{account_id}/cpa")
    def account_cpa(account_id: str, start: date, end: date, group_by: Literal["ad", "campaign", "day"] = "ad"):
        if start > end:
            raise HTTPException(400, f"start ({start}) is after end ({end})")
        if (days := (end - start).days + 1) > MAX_DAYS:  # by day, every day becomes a row
            raise HTTPException(400, f"range is {days} days, at most {MAX_DAYS} allowed")
        # maxOrNull: plain max() over no rows gives 1970-01-01 in ClickHouse, not NULL.
        as_of = query("data_as_of", f"SELECT maxOrNull(loaded_at) FROM {database}.fct_ad_daily WHERE account_id = %(account)s",
                      account=account_id).first_row[0]
        if as_of is None:
            raise HTTPException(404, f"account {account_id!r} not found")
        as_of = as_of.replace(tzinfo=timezone.utc)  # driver returns naive UTC; without a zone browsers read local time
        cols = ", ".join(GROUP_COLUMNS[group_by])
        # By day, WITH FILL adds the days that have no rows (zeros), so a chart gets one point per day.
        order = "day WITH FILL FROM toDate(%(start)s) TO toDate(%(end)s) + 1" if group_by == "day" else cols
        rows = query(f"cpa_by_{group_by}", f"""
            SELECT {cols},
                   sum(impressions) AS impressions, sum(clicks) AS clicks, sum(cost) AS cost, sum(cv) AS cv
            FROM {database}.fct_ad_daily
            WHERE account_id = %(account)s AND day BETWEEN %(start)s AND %(end)s
            GROUP BY {cols}
            ORDER BY {order}""",
            account=account_id, start=start, end=end).named_results()
        out = [{**r, "cost": int(r["cost"]), "cpa": cpa(r["cost"], r["cv"])} for r in rows]
        totals = {k: sum(r[k] for r in out) for k in ("impressions", "clicks", "cost", "cv")}
        return {"account_id": account_id, "start": start, "end": end, "data_as_of": as_of, "group_by": group_by,
                "totals": {**totals, "cpa": cpa(totals["cost"], totals["cv"])}, "rows": out}

    @app.post("/api/rules", status_code=201)
    def create_rule(spec: dict):
        try:
            return store.create_rule(pg, spec)
        except ValidationError as e:  # metric/op/action outside the allow-list
            raise HTTPException(422, e.errors(include_url=False, include_input=False))

    @app.get("/api/rules")
    def rules():
        return store.list_rules(pg)

    @app.patch("/api/rules/{rule_id}")
    def switch_rule(rule_id: int, body: EnabledPatch):
        if (rule := store.set_enabled(pg, rule_id, body.enabled)) is None:
            raise HTTPException(404, f"rule {rule_id} not found")
        return rule

    @app.get("/api/proposals")
    def proposals(status: str | None = None):
        return store.list_actions(pg, status)

    def transition(fn, action_id: int, **kw):
        try:
            row = fn(pg, action_id, **kw)
        except store.Conflict as e:  # e.g. approving a rejected action
            raise HTTPException(409, str(e))
        if row is None:
            raise HTTPException(404, f"action {action_id} not found")
        return row

    @app.post("/api/proposals/{action_id}/approve")
    def approve(action_id: int):
        carrier = {}
        propagate.inject(carrier)  # this request's trace; the executor continues it later
        return transition(store.approve, action_id, traceparent=carrier.get("traceparent"))

    @app.post("/api/proposals/{action_id}/reject")
    def reject(action_id: int):
        return transition(store.reject, action_id)

    @app.get("/api/audit")
    def audit(action_id: int | None = None):
        """Read-only on purpose: no route writes audit, and the table itself refuses UPDATE / DELETE."""
        return store.list_audit(pg, action_id)

    @app.get("/api/kill-switch")
    def get_kill_switch():
        return {"on": store.kill_switch(pg)}

    @app.put("/api/kill-switch")
    def put_kill_switch(body: KillSwitch):
        """On: the executor claims nothing; approved actions wait. Off: they run."""
        return {"on": store.set_kill_switch(pg, body.on)}

    FastAPIInstrumentor.instrument_app(app)
    return app
