"""Which (platform, account, day) fetches one DAG run does. Pure: no I/O, no clock."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
# Late conversions: each daily run refetches this many past days per platform (UC4).
LOOKBACK_DAYS = {"meta": 28, "google": 14}
ACCOUNTS = {"1112223333": "google", "4445556666": "google", "act_7778889999": "meta"}


def plan_jobs(data_interval_start: datetime, account_id: str | None = None,
              lookback_days: int | None = None) -> list[dict]:
    """lookback_days None: each platform's window. Backfills pass 0: only the run's own day."""
    day = data_interval_start.astimezone(JST).date()  # .date() on the UTC value would be a day early
    if account_id and account_id not in ACCOUNTS:
        raise ValueError(f"unknown account_id {account_id!r}, known: {sorted(ACCOUNTS)}")
    accounts = [account_id] if account_id else list(ACCOUNTS)
    jobs = []
    for a in accounts:
        back = LOOKBACK_DAYS[ACCOUNTS[a]] if lookback_days is None else lookback_days
        jobs += [{"platform": ACCOUNTS[a], "account_id": a, "day": day - timedelta(days=n)} for n in range(back + 1)]
    return jobs
