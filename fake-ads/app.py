"""fake-ads: imitates the shape of ad platform APIs, backed by generator.py."""
import base64
import json
import math
import os
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from generator import catalog, generate

SEED = int(os.environ.get("FAKE_ADS_SEED", "42"))
app = FastAPI(title="fake-ads")
# "Today" decides how many late conversions are reported. A fixed date lets a demo move time forward.
app.state.fake_today = date.fromisoformat(os.environ["FAKE_TODAY"]) if os.environ.get("FAKE_TODAY") else None


def today() -> date:
    return app.state.fake_today or datetime.now(ZoneInfo("Asia/Tokyo")).date()


class FakeToday(BaseModel):
    date: date | None


# Ad changes made through the write endpoint, in memory: ad_id -> {"status": ..., "daily_budget": ...}.
app.state.ads = {}
app.state.writes = []  # every write received, in order, so tests and demos can count real calls
app.state.write_faults = {"status": None, "delay": 0}
# A real platform never forgets a paused ad. With STATE_FILE set (compose: a volume), ad changes and the
# write log are saved after each write and read back at start, so rebuilding the container keeps them.
app.state.state_file = Path(os.environ["STATE_FILE"]) if os.environ.get("STATE_FILE") else None


def load_state() -> None:
    f = app.state.state_file
    if f and f.exists():
        saved = json.loads(f.read_text())
        app.state.ads, app.state.writes = saved["ads"], saved["writes"]


def _save_state() -> None:
    if f := app.state.state_file:
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"ads": app.state.ads, "writes": app.state.writes}))
        tmp.replace(f)  # atomic: a crash mid-write never leaves a half file


load_state()


class WriteFaults(BaseModel):
    status: int | None = Field(None, ge=400, le=599)  # answer writes with this error, without writing
    delay: float = Field(0, ge=0, le=120)             # write, then wait this long before answering


@app.put("/_fake/write-faults")
def set_write_faults(body: WriteFaults):
    """Not a real platform endpoint. delay > client timeout = "the write landed but the caller timed out"."""
    app.state.write_faults = body.model_dump()
    return app.state.write_faults


def _initial(ad_id: str) -> dict:
    # ponytail: budgets live on ads here; Google puts them on campaigns, Meta on ad sets.
    return {"status": "ACTIVE", "daily_budget": random.Random(f"{SEED}:{ad_id}:budget").randint(5, 50) * 1000}


@app.get("/_state/ads")
def ad_state(account_id: str):
    """Current status and daily budget per ad."""
    ads = [ad for ad in catalog() if ad.account_id == account_id]
    if not ads:
        raise HTTPException(404, f"account {account_id} not found")
    return [{"ad_id": ad.ad_id, **_initial(ad.ad_id), **app.state.ads.get(ad.ad_id, {})} for ad in ads]


class AdChange(BaseModel):
    """Absolute values only ("set budget to 12,000"): a retried call lands on the same state."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["ACTIVE", "PAUSED"] | None = None
    daily_budget: int | None = Field(None, gt=0)

    @model_validator(mode="after")
    def not_empty(self):
        if self.status is None and self.daily_budget is None:
            raise ValueError("nothing to change")
        return self


@app.post("/_state/ads/{ad_id}")
def change_ad(ad_id: str, change: AdChange, idempotency_key: str | None = Header(None)):
    """One write endpoint for both platforms; real Google and Meta each have their own shape."""
    if ad_id not in {ad.ad_id for ad in catalog()}:
        raise HTTPException(404, f"ad {ad_id} not found")
    if status := app.state.write_faults["status"]:
        raise HTTPException(status, "injected write fault")
    diff = change.model_dump(exclude_none=True)
    app.state.ads[ad_id] = {**app.state.ads.get(ad_id, {}), **diff}
    app.state.writes.append({"ad_id": ad_id, "change": diff, "idempotency_key": idempotency_key,
                             "at": datetime.now(ZoneInfo("UTC")).isoformat()})
    _save_state()
    time.sleep(app.state.write_faults["delay"])  # sync endpoint: runs in a worker thread, server stays up
    return {"ad_id": ad_id, **_initial(ad_id), **app.state.ads[ad_id]}


@app.get("/_state/writes")
def writes():
    return app.state.writes


@app.put("/_fake/today")
def set_fake_today(body: FakeToday):
    """Not a real platform endpoint: pretend it is another day. null goes back to the real date."""
    app.state.fake_today = body.date
    return {"today": today()}


@dataclass
class Faults:
    """Injected failures. Set from env at start; tests swap app.state.faults."""
    fail_rate: float = 0.0  # share of calls answered with HTTP 500
    rate_limit: int = 0     # calls per second per path (path holds the account); 0 = unlimited
    job_polls: int = 0      # Meta report jobs answer "Job Running" this many times before finishing
    job_fail: bool = False  # ...and then finish as "Job Failed" instead of "Job Completed"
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
                          rate_limit=int(os.environ.get("RATE_LIMIT", "0")),
                          job_polls=int(os.environ.get("JOB_POLLS", "0")))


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
             for s in generate(SEED, customer_id, start + timedelta(days=i), as_of=today())]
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


# --- Meta: async insights report jobs --------------------------------------------------

app.state.jobs = {}  # report_run_id -> {"account_id", "since", "until"}


class TimeRange(BaseModel):
    since: date
    until: date


class InsightsRequest(BaseModel):
    level: str = "ad"
    time_range: TimeRange
    fields: list[str] = []


@app.post("/v21.0/{account_id}/insights")
def meta_create_report(account_id: str, req: InsightsRequest):
    if account_id not in {ad.account_id for ad in catalog() if ad.platform == "meta"}:
        raise HTTPException(404, f"ad account {account_id} not found")
    run_id = str(len(app.state.jobs) + 1_000_000)
    app.state.jobs[run_id] = {"account_id": account_id, "since": req.time_range.since,
                              "until": req.time_range.until, "polls": 0}
    return {"report_run_id": run_id}


def _job(run_id: str) -> dict:
    if run_id not in app.state.jobs:
        raise HTTPException(404, f"report run {run_id} not found")
    return app.state.jobs[run_id]


@app.get("/v21.0/{run_id}")
def meta_report_status(run_id: str):
    job = _job(run_id)
    job["polls"] += 1
    needed = app.state.faults.job_polls
    if job["polls"] <= needed:
        return {"id": run_id, "async_status": "Job Running",
                "async_percent_completion": round(100 * (job["polls"] - 1) / needed)}
    if app.state.faults.job_fail:
        return {"id": run_id, "async_status": "Job Failed", "async_percent_completion": 0}
    return {"id": run_id, "async_status": "Job Completed", "async_percent_completion": 100}


@app.get("/v21.0/{run_id}/insights")
def meta_report_results(run_id: str, limit: int = 500, after: str | None = None):
    job = _job(run_id)
    days = (job["until"] - job["since"]).days + 1
    stats = [s for i in range(days) for s in generate(SEED, job["account_id"], job["since"] + timedelta(days=i), as_of=today())]
    # Cursors are opaque to clients; here they just encode an offset.
    offset = int(base64.urlsafe_b64decode(after)) if after else 0
    body = {"data": [_meta_row(s) for s in stats[offset:offset + limit]]}
    if offset + limit < len(stats):
        cursor = base64.urlsafe_b64encode(str(offset + limit).encode()).decode()
        body["paging"] = {"cursors": {"after": cursor},
                          "next": f"/v21.0/{run_id}/insights?limit={limit}&after={cursor}"}
    return body


def _meta_row(s):
    # Meta sends every number as a string; spend is in account currency (yen), not micros.
    actions = []
    if s.clicks:
        actions.append({"action_type": "link_click", "value": str(s.clicks)})
    if s.conversions:  # no purchases means no "purchase" entry at all, not value "0"
        actions.append({"action_type": "purchase", "value": f"{s.conversions:g}"})
    row = {"campaign_id": s.campaign_id, "ad_id": s.ad_id,
           "date_start": s.day.isoformat(), "date_stop": s.day.isoformat(),
           "impressions": str(s.impressions), "clicks": str(s.clicks), "spend": str(s.cost_jpy)}
    if actions:
        row["actions"] = actions
    return row
