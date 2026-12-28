"""ClickHouse daily ad stats. ReplacingMergeTree keyed on (platform, account, ad, day):
re-loading a day adds newer versions, and reads with FINAL see only the latest one."""
from dataclasses import astuple, fields
from datetime import date, datetime, timezone

from opentelemetry import trace

from adops_ingest.stats import DailyAdStat

tracer = trace.get_tracer(__name__)

_COLUMNS = [f.name for f in fields(DailyAdStat)] + ["loaded_at"]


class Warehouse:
    def __init__(self, ch, database: str = "adops"):
        self.ch, self.db = ch, database

    def create_schema(self) -> None:
        self.ch.command(f"""
            CREATE TABLE IF NOT EXISTS {self.db}.ad_stats_daily (
                platform LowCardinality(String),
                account_id String,
                campaign_id String,
                ad_id String,
                day Date,
                impressions UInt64,
                clicks UInt64,
                cost_jpy Int64,
                conversions Float64,
                loaded_at DateTime64(3, 'UTC')
            )
            ENGINE = ReplacingMergeTree(loaded_at)
            PARTITION BY toYYYYMM(day)
            ORDER BY (platform, account_id, ad_id, day)""")

    def upsert(self, stats: list[DailyAdStat]) -> None:
        now = datetime.now(timezone.utc)
        # clickhouse-connect has no OTel instrumentation, so spans are made by hand.
        with tracer.start_as_current_span("clickhouse insert ad_stats_daily",
                                          attributes={"db.system": "clickhouse", "db.rows": len(stats)}):
            self.ch.insert(f"{self.db}.ad_stats_daily", [(*astuple(s), now) for s in stats],
                           column_names=_COLUMNS)

    def count(self, platform: str, account_id: str, day: date) -> int:
        return self._scalar("count()", platform, account_id, day)

    def total_cost_jpy(self, platform: str, account_id: str, day: date) -> int:
        return self._scalar("sum(cost_jpy)", platform, account_id, day)

    def total_conversions(self, platform: str, account_id: str, day: date) -> float:
        return self._scalar("sum(conversions)", platform, account_id, day)

    def _scalar(self, expr, platform, account_id, day):
        return self.ch.query(
            f"SELECT {expr} FROM {self.db}.ad_stats_daily FINAL "
            "WHERE platform = %(p)s AND account_id = %(a)s AND day = %(d)s",
            parameters={"p": platform, "a": account_id, "d": day}).result_rows[0][0]
