"""fake-ads: imitates the shape of ad platform APIs, backed by generator.py."""
import os
import re
from datetime import date, timedelta

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from generator import catalog, generate

SEED = int(os.environ.get("FAKE_ADS_SEED", "42"))
app = FastAPI(title="fake-ads")

_DATE_RANGE = re.compile(r"segments\.date\s+BETWEEN\s+'(\d{4}-\d{2}-\d{2})'\s+AND\s+'(\d{4}-\d{2}-\d{2})'", re.I)


class SearchRequest(BaseModel):
    query: str
    pageSize: int = Field(10_000, ge=1, le=10_000)  # 0 would make clients loop forever
    pageToken: str | None = None


@app.post("/v18/customers/{customer_id}/googleAds:search")
def google_search(customer_id: str, req: SearchRequest):
    # ponytail: only the date range of the GAQL query is read, the rest is ignored
    if customer_id not in {ad.account_id for ad in catalog() if ad.platform == "google"}:
        raise HTTPException(404, f"customer {customer_id} not found")
    m = _DATE_RANGE.search(req.query)
    if not m:
        raise HTTPException(400, "query must filter segments.date BETWEEN 'YYYY-MM-DD' AND 'YYYY-MM-DD'")
    start, end = date.fromisoformat(m[1]), date.fromisoformat(m[2])
    stats = [s for i in range((end - start).days + 1)
             for s in generate(SEED, customer_id, start + timedelta(days=i))]
    offset = int(req.pageToken or 0)
    page = stats[offset:offset + req.pageSize]
    body = {"results": [_google_row(s) for s in page]}
    if offset + req.pageSize < len(stats):
        body["nextPageToken"] = str(offset + req.pageSize)
    return body


def _google_row(s):
    # Like the real REST API, int64 fields are JSON strings.
    return {
        "campaign": {"id": s.campaign_id},
        "adGroupAd": {"ad": {"id": s.ad_id}},
        "segments": {"date": s.day.isoformat()},
        "metrics": {
            "impressions": str(s.impressions),
            "clicks": str(s.clicks),
            "costMicros": str(s.cost_jpy * 1_000_000),
            "conversions": s.conversions,
        },
    }
