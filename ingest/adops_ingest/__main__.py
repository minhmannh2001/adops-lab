"""CLI: python -m adops_ingest <google|meta> <account_id> <YYYY-MM-DD>"""
import argparse
from datetime import date

from adops_ingest.pipeline import ingest
from adops_ingest.platforms import ADAPTERS
from adops_ingest.runtime import connect


def main():
    ap = argparse.ArgumentParser(prog="adops_ingest")
    ap.add_argument("platform", choices=ADAPTERS)
    ap.add_argument("account_id")
    ap.add_argument("day", type=date.fromisoformat)
    args = ap.parse_args()
    with connect(args.platform) as (adapter, raw, wh):
        ingest(args.account_id, args.day, adapter=adapter, raw=raw, wh=wh)


if __name__ == "__main__":
    main()
