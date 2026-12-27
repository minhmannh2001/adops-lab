"""fake-ads: imitates the shape of ad platform APIs, backed by generator.py."""
import math
import os
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from generator import catalog, generate

SEED = int(os.environ.get("FAKE_ADS_SEED", "42"))
app = FastAPI(title="fake-ads")


@dataclass
class Faults:
    """Injected failures. Set from env at start; tests swap app.state.faults."""
    fail_rate: float = 0.0  # share of calls answered with HTTP 500
    rate_limit: int = 0     # calls per second per path (path holds the account); 0 = unlimited
    seed: int | None = None
    clock: Callable[[], float] = time.monotonic
    rng: random.Random = field(init=False)
    windows: dict = field(init=False, default_factory=dict)  # path -> (second, calls)

    def __post_init__(self):
        self.rng = random.Random(self.seed)

    def count_call(self, key: str) -> tuple[int, float]:
        """Fixed one-second window. Returns (calls so far in this window, seconds until it ends)."""
        now = self.clock()
        second, calls = self.windows.get(key, (math.floor(now), 0))
        if second != math.floor(now):
            second, calls = math.floor(now), 0
        self.windows[key] = (second, calls + 1)
        return calls + 1, second + 1 - now


app.state.faults = Faults(fail_rate=float(os.environ.get("FAIL_RATE", "0")),
                          rate_limit=int(os.environ.get("RATE_LIMIT", "0")))


@app.middleware("http")
async def inject_faults(request: Request, call_next):
    faults: Faults = app.state.faults
    headers = {}
    if faults.rate_limit:
        calls, window_left = faults.count_call(request.url.path)
        # Share of this window's quota used, like Meta's X-Business-Use-Case-Usage.
        headers["X-Quota-Usage"] = str(round(100 * calls / faults.rate_limit))
        if calls > faults.rate_limit:
            headers["Retry-After"] = str(max(1, math.ceil(window_left)))
            return JSONResponse({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}},
                                status_code=429, headers=headers)
    if faults.rng.random() < faults.fail_rate:
        return JSONResponse({"error": {"code": 500, "status": "INTERNAL"}}, status_code=500, headers=headers)
    res = await call_next(request)
    res.headers.update(headers)
    return res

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
