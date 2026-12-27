"""One fetch: API -> raw S3 object -> normalized rows -> ClickHouse."""
import logging
from datetime import date

from opentelemetry import trace

tracer = trace.get_tracer(__name__)
log = logging.getLogger(__name__)


def ingest(account_id: str, day: date, *, adapter, raw, wh) -> dict:
    with tracer.start_as_current_span("ingest", attributes={
            "ads.platform": adapter.platform, "ads.account_id": account_id, "ads.day": day.isoformat()}):
        pages = adapter.fetch_raw(account_id, day)
        key = raw.put(adapter.platform, account_id, day, pages)  # raw first: parse bugs stay fixable
        stats = adapter.normalize(pages)
        wh.upsert(stats)
        log.info("ingested", extra={"platform": adapter.platform, "account_id": account_id,
                                    "day": day.isoformat(), "rows": len(stats), "pages": len(pages), "raw_key": key})
        return {"raw_key": key, "rows": len(stats)}
