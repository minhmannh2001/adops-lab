from datetime import date, timedelta

import pytest

import app as fake_ads
from generator import generate
from adops_ingest.google import GoogleAdapter
from adops_ingest.pipeline import ingest, reparse

pytestmark = pytest.mark.integration
ACCOUNT, DAY = "1112223333", date(2026, 12, 1)
OFFLINE = GoogleAdapter(None, base_url="")  # no HTTP client at all: any API call would crash


def test_reparse_reloads_from_raw_without_calling_the_platform(deps):
    adapter, raw, wh = deps
    days = [DAY, DAY + timedelta(days=1)]
    for d in days:
        ingest(ACCOUNT, d, adapter=adapter, raw=raw, wh=wh)

    rows = [reparse(ACCOUNT, d, adapter=OFFLINE, raw=raw, wh=wh) for d in days]

    assert rows == [18, 18]
    for d in days:
        assert wh.count("google", ACCOUNT, d) == 18
        assert wh.total_cost_jpy("google", ACCOUNT, d) == sum(s.cost_jpy for s in generate(fake_ads.SEED, ACCOUNT, d))


def test_fixing_a_normalize_bug_and_reparsing_corrects_the_numbers_without_duplicates(deps):
    import dataclasses
    adapter, raw, wh = deps

    class DoubleCostBug(GoogleAdapter):  # the "bug" shipped on the day of the first load
        def normalize(self, pages):
            return [dataclasses.replace(s, cost_jpy=s.cost_jpy * 2) for s in super().normalize(pages)]

    ingest(ACCOUNT, DAY, adapter=DoubleCostBug(adapter.http, base_url=""), raw=raw, wh=wh)
    right = sum(s.cost_jpy for s in generate(fake_ads.SEED, ACCOUNT, DAY))
    assert wh.total_cost_jpy("google", ACCOUNT, DAY) == 2 * right

    reparse(ACCOUNT, DAY, adapter=OFFLINE, raw=raw, wh=wh)       # bug fixed

    assert wh.total_cost_jpy("google", ACCOUNT, DAY) == right
    assert wh.count("google", ACCOUNT, DAY) == 18


def test_reparse_uses_the_newest_fetch_of_the_day(deps):
    adapter, raw, wh = deps
    fake_ads.app.state.fake_today = DAY + timedelta(days=1)       # first fetch: most conversions not in yet
    ingest(ACCOUNT, DAY, adapter=adapter, raw=raw, wh=wh)
    early = wh.total_conversions("google", ACCOUNT, DAY)
    fake_ads.app.state.fake_today = date(2030, 1, 1)              # refetch: all in
    ingest(ACCOUNT, DAY, adapter=adapter, raw=raw, wh=wh)
    full = wh.total_conversions("google", ACCOUNT, DAY)

    reparse(ACCOUNT, DAY, adapter=OFFLINE, raw=raw, wh=wh)

    assert early < full == wh.total_conversions("google", ACCOUNT, DAY)


def test_partition_without_raw_is_reported_not_skipped(deps):
    adapter, raw, wh = deps
    assert reparse(ACCOUNT, DAY, adapter=OFFLINE, raw=raw, wh=wh) is None


def test_cli_reparses_every_partition_it_can_and_lists_the_missing_ones(deps):
    from adops_ingest.reparse import run
    adapter, raw, wh = deps
    ingest(ACCOUNT, DAY, adapter=adapter, raw=raw, wh=wh)          # DAY + 1 was never fetched

    loaded, missing = run(DAY, DAY + timedelta(days=1), account_id=ACCOUNT, raw=raw, wh=wh)

    assert loaded == {("google", ACCOUNT, DAY): 18}
    assert missing == [("google", ACCOUNT, DAY + timedelta(days=1))]
