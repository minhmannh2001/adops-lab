"""Which (platform, account, day) fetches one DAG run does. Pure: no I/O, no clock."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
ACCOUNTS = {"1112223333": "google", "4445556666": "google", "act_7778889999": "meta"}


def plan_jobs(data_interval_start: datetime, account_id: str | None = None,
              lookback_days: int = 0) -> list[dict]:
    day = data_interval_start.astimezone(JST).date()  # .date() on the UTC value would be a day early
    if account_id and account_id not in ACCOUNTS:
        raise ValueError(f"unknown account_id {account_id!r}, known: {sorted(ACCOUNTS)}")
    accounts = [account_id] if account_id else list(ACCOUNTS)
    days = [day - timedelta(days=n) for n in range(lookback_days + 1)]
    return [{"platform": ACCOUNTS[a], "account_id": a, "day": d} for a in accounts for d in days]
