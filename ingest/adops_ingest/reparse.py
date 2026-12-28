"""CLI: python -m adops_ingest.reparse START END [--account ID]

Re-normalizes the newest raw object of every (account, day) in the range and upserts it into ClickHouse.
Never calls the ad platforms. Exit code 1 if any partition has no raw object (listed at the end).
Run dbt afterwards so fct / marts see the new numbers (`make reparse` does both)."""
import argparse
import logging
import sys
from datetime import date, timedelta

from opentelemetry import trace

from adops_ingest.pipeline import reparse
from adops_ingest.planner import ACCOUNTS
from adops_ingest.platforms import ADAPTERS

log = logging.getLogger(__name__)


def run(start: date, end: date, *, account_id: str | None, raw, wh):
    """Returns ({(platform, account, day): rows}, [(platform, account, day) with no raw object])."""
    accounts = {account_id: ACCOUNTS[account_id]} if account_id else ACCOUNTS
    # No HTTP client: normalize is all a re-parse needs, so an API call cannot happen by mistake.
    adapters = {p: ADAPTERS[p](None, base_url="") for p in set(accounts.values())}
    loaded, missing = {}, []
    for account, platform in accounts.items():
        for n in range((end - start).days + 1):
            day = start + timedelta(days=n)
            rows = reparse(account, day, adapter=adapters[platform], raw=raw, wh=wh)
            if rows is None:
                missing.append((platform, account, day))
            else:
                loaded[(platform, account, day)] = rows
    return loaded, missing


def main():
    from adops_ingest.runtime import connect

    ap = argparse.ArgumentParser(prog="adops_ingest.reparse")
    ap.add_argument("start", type=date.fromisoformat)
    ap.add_argument("end", type=date.fromisoformat)
    ap.add_argument("--account", choices=ACCOUNTS)
    args = ap.parse_args()
    with connect("google", service="adops-reparse", log_stream=sys.stdout) as (_, raw, wh), \
            trace.get_tracer(__name__).start_as_current_span("reparse range", attributes={  # one trace for the run
                "reparse.start": args.start.isoformat(), "reparse.end": args.end.isoformat(),
                "ads.account_id": args.account or "all"}):
        loaded, missing = run(args.start, args.end, account_id=args.account, raw=raw, wh=wh)
        log.info("reparse done", extra={"partitions": len(loaded), "rows": sum(loaded.values()),
                                        "missing": len(missing)})
    for platform, account, day in missing:
        print(f"MISSING raw: {platform} {account} {day}", file=sys.stderr)
    sys.exit(1 if missing else 0)


if __name__ == "__main__":
    main()
