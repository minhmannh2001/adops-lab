from datetime import date

import pytest
from fastapi.testclient import TestClient

import app as fake_ads
from generator import NEVER_CONVERTS_SUFFIX, generate
from adops_ingest.meta import MetaAdapter, ReportJobError
from adops_ingest.resilient_http import ResilientHttp

ACCOUNT, DAY = "act_7778889999", date(2026, 12, 1)


@pytest.fixture
def faults():
    before = fake_ads.app.state.faults
    yield lambda **kw: setattr(fake_ads.app.state, "faults", fake_ads.Faults(**kw))
    fake_ads.app.state.faults = before


def meta(sleeps=None, **kw):
    sleeps = [] if sleeps is None else sleeps
    return MetaAdapter(ResilientHttp(TestClient(fake_ads.app)), base_url="", sleep=sleeps.append, **kw)


def test_fetch_and_normalize_counts_only_purchases_as_conversions():
    a = meta()
    stats = {s.ad_id: s for s in a.normalize(a.fetch_raw(ACCOUNT, DAY))}
    want = {s.ad_id: s for s in generate(fake_ads.SEED, ACCOUNT, DAY)}
    assert stats.keys() == want.keys()
    for ad_id, s in stats.items():
        w = want[ad_id]
        assert (s.platform, s.account_id, s.campaign_id, s.day) == ("meta", ACCOUNT, w.campaign_id, DAY)
        assert (s.impressions, s.clicks, s.cost_jpy, s.conversions) == (w.impressions, w.clicks, w.cost_jpy, w.conversions)
        assert isinstance(s.cost_jpy, int)
    dud = next(s for ad_id, s in stats.items() if ad_id.endswith(NEVER_CONVERTS_SUFFIX))
    assert dud.conversions == 0.0 and isinstance(dud.conversions, float)


def test_polls_the_report_job_until_it_completes(faults):
    faults(job_polls=3)  # "Job Running" for the first 3 status checks
    sleeps = []
    a = meta(sleeps, poll_interval=2.0)
    assert len(a.normalize(a.fetch_raw(ACCOUNT, DAY))) == 12
    assert sleeps == [2.0, 2.0, 2.0]


def test_failed_report_job_raises(faults):
    faults(job_polls=1, job_fail=True)
    with pytest.raises(ReportJobError, match="Job Failed"):
        meta().fetch_raw(ACCOUNT, DAY)


def test_gives_up_when_the_job_runs_longer_than_max_wait(faults):
    faults(job_polls=10_000)  # effectively never finishes
    t = [0.0]

    def sleep(seconds):
        t[0] += seconds

    a = MetaAdapter(ResilientHttp(TestClient(fake_ads.app)), base_url="", poll_interval=5.0, max_wait=60.0,
                    sleep=sleep, clock=lambda: t[0])
    with pytest.raises(ReportJobError, match="60"):
        a.fetch_raw(ACCOUNT, DAY)
    assert 60.0 <= t[0] < 70.0  # stopped right after the deadline, not 10,000 polls later


def test_follows_after_cursors_across_result_pages():
    a = meta(page_size=5)
    pages = a.fetch_raw(ACCOUNT, DAY)
    assert len(pages) == 3  # 12 ads, 5 per page
    ads = [s.ad_id for s in a.normalize(pages)]
    assert len(ads) == len(set(ads)) == 12
