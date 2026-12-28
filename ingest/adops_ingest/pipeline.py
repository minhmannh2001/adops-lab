"""API -> raw S3 object -> normalized rows -> ClickHouse, as two steps so each can be retried alone."""
import logging
from datetime import date

from opentelemetry import trace

tracer = trace.get_tracer(__name__)
log = logging.getLogger(__name__)


def fetch_to_raw(account_id: str, day: date, *, adapter, raw) -> str:
    with tracer.start_as_current_span("fetch raw", attributes={
            "ads.platform": adapter.platform, "ads.account_id": account_id, "ads.day": day.isoformat()}):
        pages = adapter.fetch_raw(account_id, day)
        key = raw.put(adapter.platform, account_id, day, pages)  # raw first: parse bugs stay fixable
        log.info("fetched", extra={"platform": adapter.platform, "account_id": account_id,
                                   "day": day.isoformat(), "pages": len(pages), "raw_key": key})
        return key


def load_from_raw(raw_key: str, *, adapter, raw, wh) -> int:
    with tracer.start_as_current_span("load raw", attributes={"ads.platform": adapter.platform, "s3.key": raw_key}):
        stats = adapter.normalize(raw.get(raw_key))
        wh.upsert(stats)
        log.info("loaded", extra={"platform": adapter.platform, "rows": len(stats), "raw_key": raw_key})
        return len(stats)


def ingest(account_id: str, day: date, *, adapter, raw, wh) -> dict:
    with tracer.start_as_current_span("ingest"):
        key = fetch_to_raw(account_id, day, adapter=adapter, raw=raw)
        return {"raw_key": key, "rows": load_from_raw(key, adapter=adapter, raw=raw, wh=wh)}


def reparse(account_id: str, day: date, *, adapter, raw, wh) -> int | None:
    """Load the newest raw object of (account, day) again, with today's normalize. No API call.
    None if the partition has no raw object: the caller must report it, not skip it silently."""
    with tracer.start_as_current_span("reparse", attributes={"ads.platform": adapter.platform, "ads.account_id": account_id,
                                                             "ads.day": day.isoformat()}):
        key = raw.latest(adapter.platform, account_id, day)
        if key is None:
            log.warning("no raw object", extra={"platform": adapter.platform, "account_id": account_id,
                                                "day": day.isoformat()})
            return None
        return load_from_raw(key, adapter=adapter, raw=raw, wh=wh)
