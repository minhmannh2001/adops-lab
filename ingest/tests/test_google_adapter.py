from datetime import date

from fastapi.testclient import TestClient

import app as fake_ads
from generator import generate
from adops_ingest.google import GoogleAdapter
from adops_ingest.resilient_http import ResilientHttp

ACCOUNT = "1112223333"
DAY = date(2026, 12, 1)


def adapter():
    return GoogleAdapter(ResilientHttp(TestClient(fake_ads.app)), base_url="")


def expected():
    return {s.ad_id: s for s in generate(fake_ads.SEED, ACCOUNT, DAY)}


def test_normalize_turns_api_rows_into_yen_stats():
    a = adapter()
    stats = a.normalize(a.fetch_raw(ACCOUNT, DAY))
    want = expected()
    assert len(stats) == len(want)
    for s in stats:
        w = want[s.ad_id]
        assert (s.platform, s.account_id, s.campaign_id, s.day) == ("google", ACCOUNT, w.campaign_id, DAY)
        assert (s.impressions, s.clicks, s.cost_jpy, s.conversions) == (w.impressions, w.clicks, w.cost_jpy, w.conversions)
        assert isinstance(s.cost_jpy, int) and isinstance(s.clicks, int)


def test_fetch_follows_every_page():
    a = GoogleAdapter(ResilientHttp(TestClient(fake_ads.app)), base_url="", page_size=5)
    pages = a.fetch_raw(ACCOUNT, DAY)
    assert len(pages) > 1
    assert sorted(s.ad_id for s in a.normalize(pages)) == sorted(expected())
