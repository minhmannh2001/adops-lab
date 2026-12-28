"""Meta Marketing API adapter: async insights report job, rows normalized to DailyAdStat."""
import time
from datetime import date

from opentelemetry import trace

from adops_ingest.stats import DailyAdStat

tracer = trace.get_tracer(__name__)

API_VERSION = "v21.0"
FIELDS = ["campaign_id", "ad_id", "impressions", "clicks", "spend", "actions"]


class ReportJobError(Exception):
    """The async report job ended without data (failed, skipped, or took too long)."""


class MetaAdapter:
    platform = "meta"

    def __init__(self, http, base_url: str, page_size: int = 500, poll_interval: float = 2.0,
                 max_wait: float = 300.0, sleep=time.sleep, clock=time.monotonic):
        """http: a ResilientHttp. account ids look like act_<digits>.
        max_wait: seconds to wait for one report job before giving up."""
        self.http, self.base_url, self.page_size = http, base_url, page_size
        self.poll_interval, self.max_wait = poll_interval, max_wait
        self.sleep, self.clock = sleep, clock

    def fetch_raw(self, account_id: str, day: date) -> list[dict]:
        """Every result page as returned, tagged with the account."""
        api = f"{self.base_url}/{API_VERSION}"
        body = {"level": "ad", "fields": FIELDS, "time_range": {"since": day.isoformat(), "until": day.isoformat()}}
        run_id = self.http.post(f"{api}/{account_id}/insights", json=body, limit_key=account_id).json()["report_run_id"]
        self._wait_for_job(api, run_id, account_id)
        pages, params = [], {"limit": self.page_size}
        while True:
            page = self.http.get(f"{api}/{run_id}/insights", params=params, limit_key=account_id).json()
            pages.append({"account_id": account_id, **page})
            if "next" not in page.get("paging", {}):  # no "next" means last page
                return pages
            params["after"] = page["paging"]["cursors"]["after"]

    def _wait_for_job(self, api: str, run_id: str, account_id: str) -> None:
        with tracer.start_as_current_span("meta report job", attributes={"meta.report_run_id": run_id}) as span:
            deadline, polls = self.clock() + self.max_wait, 0
            while True:
                status = self.http.get(f"{api}/{run_id}", limit_key=account_id).json()["async_status"]
                polls += 1
                span.set_attribute("meta.polls", polls)
                if status == "Job Completed":
                    return
                if status in ("Job Failed", "Job Skipped"):
                    raise ReportJobError(f"report {run_id} for {account_id}: {status}")
                if self.clock() >= deadline:
                    raise ReportJobError(f"report {run_id} for {account_id} not done after {self.max_wait:g}s")
                self.sleep(self.poll_interval)

    def normalize(self, pages: list[dict]) -> list[DailyAdStat]:
        return [
            DailyAdStat(
                platform=self.platform,
                account_id=page["account_id"],
                campaign_id=r["campaign_id"],
                ad_id=r["ad_id"],
                day=date.fromisoformat(r["date_start"]),
                impressions=int(r["impressions"]),
                clicks=int(r["clicks"]),
                cost_jpy=round(float(r["spend"])),  # yen has no minor unit
                # No purchases means no "purchase" action at all, so the default must be 0.0.
                conversions=sum((float(a["value"]) for a in r.get("actions", [])
                                 if a["action_type"] == "purchase"), 0.0),
            )
            for page in pages
            for r in page.get("data", [])
        ]
