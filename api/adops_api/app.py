"""Dashboard API: CPA per ad for one account and a date range, read from dbt's fct_ad_daily."""
from datetime import date, timezone

from fastapi import FastAPI, HTTPException
from opentelemetry import trace

tracer = trace.get_tracer(__name__)


def cpa(cost: int, cv: float) -> int | None:
    """Yen per conversion. No conversions means unknown, never 0. The one place CPA is divided."""
    return round(cost / cv) if cv else None


def create_app(ch, database: str = "adops") -> FastAPI:
    app = FastAPI(title="Ad Ops Lab API")

    def query(name: str, sql: str, **params):
        with tracer.start_as_current_span(f"clickhouse {name}", attributes={"db.system": "clickhouse", "db.statement": sql}):
            return ch.query(sql, parameters=params)

    @app.get("/api/accounts")
    def accounts():
        return list(query("accounts", f"SELECT DISTINCT account_id, platform FROM {database}.fct_ad_daily ORDER BY account_id")
                    .named_results())

    @app.get("/api/accounts/{account_id}/cpa")
    def account_cpa(account_id: str, start: date, end: date):
        if start > end:
            raise HTTPException(400, f"start ({start}) is after end ({end})")
        # maxOrNull: plain max() over no rows gives 1970-01-01 in ClickHouse, not NULL.
        as_of = query("data_as_of", f"SELECT maxOrNull(loaded_at) FROM {database}.fct_ad_daily WHERE account_id = %(account)s",
                      account=account_id).first_row[0]
        if as_of is None:
            raise HTTPException(404, f"account {account_id!r} not found")
        as_of = as_of.replace(tzinfo=timezone.utc)  # driver returns naive UTC; without a zone browsers read local time
        rows = query("cpa_by_ad", f"""
            SELECT platform, campaign_id, ad_id,
                   sum(impressions) AS impressions, sum(clicks) AS clicks, sum(cost) AS cost, sum(cv) AS cv
            FROM {database}.fct_ad_daily
            WHERE account_id = %(account)s AND day BETWEEN %(start)s AND %(end)s
            GROUP BY platform, campaign_id, ad_id
            ORDER BY platform, campaign_id, ad_id""",
            account=account_id, start=start, end=end).named_results()
        ads = [{**r, "cost": int(r["cost"]), "cpa": cpa(r["cost"], r["cv"])} for r in rows]
        totals = {k: sum(a[k] for a in ads) for k in ("impressions", "clicks", "cost", "cv")}
        return {"account_id": account_id, "start": start, "end": end, "data_as_of": as_of,
                "totals": {**totals, "cpa": cpa(totals["cost"], totals["cv"])}, "ads": ads}

    return app
