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
