"""Google Ads adapter: GAQL search over REST, rows normalized to DailyAdStat."""
from datetime import date

from adops_ingest.stats import DailyAdStat

API_VERSION = "v18"
_QUERY = ("SELECT campaign.id, ad_group_ad.ad.id, segments.date, metrics.impressions, "
          "metrics.clicks, metrics.cost_micros, metrics.conversions FROM ad_group_ad "
          "WHERE segments.date BETWEEN '{day}' AND '{day}'")


class GoogleAdapter:
    platform = "google"

    def __init__(self, http, base_url: str, page_size: int = 10_000):
        """http: a ResilientHttp (retries, rate limit per account, raises ApiError)."""
        self.http, self.base_url, self.page_size = http, base_url, page_size

    def fetch_raw(self, account_id: str, day: date) -> list[dict]:
        """Every API page as returned, tagged with the account (rows do not carry it).
        `account_id` is the Google customer id."""
        url = f"{self.base_url}/{API_VERSION}/customers/{account_id}/googleAds:search"
        body = {"query": _QUERY.format(day=day.isoformat()), "pageSize": self.page_size}
        pages = []
        while True:
            res = self.http.post(url, json=body, limit_key=account_id)
            page = res.json()
            pages.append({"account_id": account_id, **page})
            if not page.get("nextPageToken"):
                return pages
            body["pageToken"] = page["nextPageToken"]

    def normalize(self, pages: list[dict]) -> list[DailyAdStat]:
        return [
            DailyAdStat(
                platform=self.platform,
                account_id=page["account_id"],
                campaign_id=r["campaign"]["id"],
                ad_id=r["adGroupAd"]["ad"]["id"],
                day=date.fromisoformat(r["segments"]["date"]),
                # int64 fields arrive as JSON strings.
                impressions=int(r["metrics"]["impressions"]),
                clicks=int(r["metrics"]["clicks"]),
                cost_jpy=round(int(r["metrics"]["costMicros"]) / 1_000_000),
                conversions=float(r["metrics"]["conversions"]),
            )
            for page in pages
            for r in page.get("results", [])
        ]
