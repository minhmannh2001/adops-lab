from datetime import date

import pytest

import app as fake_ads
from generator import generate
from adops_ingest.pipeline import ingest

pytestmark = pytest.mark.integration
ACCOUNT, DAY = "1112223333", date(2026, 12, 1)


def test_ingesting_the_same_day_twice_keeps_one_row_per_ad(deps):
    adapter, raw, wh = deps
    ingest(ACCOUNT, DAY, adapter=adapter, raw=raw, wh=wh)
    ingest(ACCOUNT, DAY, adapter=adapter, raw=raw, wh=wh)

    want = generate(fake_ads.SEED, ACCOUNT, DAY)
    assert wh.count("google", ACCOUNT, DAY) == len(want)
    assert wh.total_cost_jpy("google", ACCOUNT, DAY) == sum(s.cost_jpy for s in want)


def test_every_run_keeps_its_own_raw_object(deps, s3):
    adapter, raw, wh = deps
    first = ingest(ACCOUNT, DAY, adapter=adapter, raw=raw, wh=wh)["raw_key"]
    second = ingest(ACCOUNT, DAY, adapter=adapter, raw=raw, wh=wh)["raw_key"]

    client, bucket = s3
    prefix = f"google/acc={ACCOUNT}/date={DAY.isoformat()}/"
    keys = {o["Key"] for o in client.list_objects_v2(Bucket=bucket, Prefix=prefix)["Contents"]}
    assert first != second
    assert keys == {first, second}


def test_meta_and_google_land_in_the_same_table(ch, s3):
    from fastapi.testclient import TestClient

    from adops_ingest.platforms import ADAPTERS
    from adops_ingest.raw_store import RawStore
    from adops_ingest.resilient_http import ResilientHttp
    from adops_ingest.warehouse import Warehouse

    wh = Warehouse(*ch)
    wh.create_schema()
    raw = RawStore(*s3)
    http = ResilientHttp(TestClient(fake_ads.app))
    for platform, account in [("google", ACCOUNT), ("meta", "act_7778889999")]:
        ingest(account, DAY, adapter=ADAPTERS[platform](http, base_url=""), raw=raw, wh=wh)

    assert wh.count("google", ACCOUNT, DAY) == 18
    assert wh.count("meta", "act_7778889999", DAY) == 12
    meta_cost = sum(s.cost_jpy for s in generate(fake_ads.SEED, "act_7778889999", DAY))
    assert wh.total_cost_jpy("meta", "act_7778889999", DAY) == meta_cost


def test_fetch_then_load_from_raw_matches_ingest_and_reloading_adds_no_rows(deps):
    from adops_ingest.pipeline import fetch_to_raw, load_from_raw

    adapter, raw, wh = deps
    key = fetch_to_raw(ACCOUNT, DAY, adapter=adapter, raw=raw)
    load_from_raw(key, adapter=adapter, raw=raw, wh=wh)
    load_from_raw(key, adapter=adapter, raw=raw, wh=wh)  # a retried load task

    want = generate(fake_ads.SEED, ACCOUNT, DAY)
    assert wh.count("google", ACCOUNT, DAY) == len(want)
    assert wh.total_cost_jpy("google", ACCOUNT, DAY) == sum(s.cost_jpy for s in want)


def test_refetching_a_recent_day_a_day_later_raises_its_conversions_without_new_rows(deps):
    adapter, raw, wh = deps
    d3 = date(2026, 12, 10)   # "D-3" seen from Dec 13, then refetched on Dec 14
    fake_ads.app.state.fake_today = date(2026, 12, 13)
    ingest(ACCOUNT, d3, adapter=adapter, raw=raw, wh=wh)
    cv_first = wh.total_conversions("google", ACCOUNT, d3)
    fake_ads.app.state.fake_today = date(2026, 12, 14)
    ingest(ACCOUNT, d3, adapter=adapter, raw=raw, wh=wh)

    assert wh.total_conversions("google", ACCOUNT, d3) > cv_first
    assert wh.count("google", ACCOUNT, d3) == 18
