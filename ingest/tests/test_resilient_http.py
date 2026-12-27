from datetime import date

import pytest
from fastapi.testclient import TestClient

import app as fake_ads
from generator import generate
from adops_ingest.google import GoogleAdapter
from adops_ingest.resilient_http import ApiError, ResilientHttp

ACCOUNT, DAY = "1112223333", date(2026, 12, 1)


@pytest.fixture
def faults():
    """Fault settings of the in-process fake-ads, restored after each test."""
    before = fake_ads.app.state.faults
    yield lambda **kw: setattr(fake_ads.app.state, "faults", fake_ads.Faults(**kw))
    fake_ads.app.state.faults = before


class FakeClock:
    """Shared by client and fake-ads: the client's sleep moves server time forward."""
    def __init__(self):
        self.t, self.sleeps = 1000.0, []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.t += seconds


def resilient(sleeps=None, **kw):
    sleeps = [] if sleeps is None else sleeps
    return ResilientHttp(TestClient(fake_ads.app, raise_server_exceptions=False),
                         sleep=sleeps.append, **kw)


def test_fetch_still_gets_every_row_when_30_percent_of_calls_fail(faults):
    faults(fail_rate=0.3, seed=7)
    a = GoogleAdapter(resilient(), base_url="", page_size=3)
    stats = a.normalize(a.fetch_raw(ACCOUNT, DAY))
    assert sorted(s.ad_id for s in stats) == sorted(s.ad_id for s in generate(fake_ads.SEED, ACCOUNT, DAY))


def test_gives_up_after_max_attempts_with_a_clear_error(faults):
    faults(fail_rate=1.0)
    sleeps = []
    a = GoogleAdapter(resilient(sleeps, max_attempts=4), base_url="")
    with pytest.raises(ApiError) as e:
        a.fetch_raw(ACCOUNT, DAY)
    assert (e.value.status, e.value.attempts) == (500, 4)
    assert len(sleeps) == 3  # waits between attempts, not after the last one


def test_client_errors_are_not_retried():
    sleeps = []
    a = GoogleAdapter(resilient(sleeps), base_url="")
    with pytest.raises(ApiError) as e:
        a.fetch_raw("0000000000", DAY)  # unknown customer
    assert (e.value.status, e.value.attempts) == (404, 1)
    assert sleeps == []


def test_rate_limited_calls_wait_for_retry_after_then_succeed(faults):
    clock = FakeClock()
    faults(rate_limit=2, clock=clock.now)  # 2 calls per second per account
    a = GoogleAdapter(ResilientHttp(TestClient(fake_ads.app), sleep=clock.sleep), base_url="", page_size=3)
    stats = a.normalize(a.fetch_raw(ACCOUNT, DAY))
    assert len(stats) == 18
    assert max(clock.sleeps) >= 1  # honoured Retry-After: 1


@pytest.mark.parametrize("jitter, want", [
    (1.0, [0.5, 1.0, 2.0, 2.0, 2.0]),   # top of the range: doubles, then capped at max_delay
    (0.5, [0.25, 0.5, 1.0, 1.0, 1.0]),  # jitter spreads retries of many workers apart
])
def test_backoff_doubles_up_to_a_cap_with_jitter(faults, jitter, want):
    faults(fail_rate=1.0)
    sleeps = []
    a = GoogleAdapter(resilient(sleeps, max_attempts=6, base_delay=0.5, max_delay=2.0, rng=lambda: jitter),
                      base_url="")
    with pytest.raises(ApiError):
        a.fetch_raw(ACCOUNT, DAY)
    assert sleeps == want


def test_client_side_rate_limit_avoids_429_entirely(faults):
    clock = FakeClock()
    faults(rate_limit=2, clock=clock.now)
    # Client limit sits below the server's: a token bucket at the same 2/s still lets a
    # third call land in the server's one-second window (calls at t, t, t+0.5).
    http = ResilientHttp(TestClient(fake_ads.app), sleep=clock.sleep, clock=clock.now,
                         rate=1.5, burst=1, max_attempts=1,  # any 429 would raise
                         quota_threshold=999)  # isolate the bucket from the quota pause
    a = GoogleAdapter(http, base_url="", page_size=3)
    assert len(a.normalize(a.fetch_raw(ACCOUNT, DAY))) == 18
    assert clock.sleeps and all(s < 1 for s in clock.sleeps)  # only short bucket waits


def test_slows_down_when_quota_header_says_almost_used_up(faults):
    clock = FakeClock()
    faults(rate_limit=5, clock=clock.now)  # 6 pages: the 6th call in one window would get 429
    http = ResilientHttp(TestClient(fake_ads.app), sleep=clock.sleep, clock=clock.now, max_attempts=1)
    a = GoogleAdapter(http, base_url="", page_size=3)
    assert len(a.normalize(a.fetch_raw(ACCOUNT, DAY))) == 18
    assert clock.sleeps  # backed off before hitting the limit


def test_timeouts_are_retried_like_server_errors():
    import httpx
    calls = []

    def flaky(request):  # network boundary: first call times out, second answers
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, json={"results": []})

    sleeps = []
    http = ResilientHttp(httpx.Client(transport=httpx.MockTransport(flaky)), sleep=sleeps.append)
    assert http.post("http://ads.test/x", json={}).status_code == 200
    assert len(calls) == 2 and len(sleeps) == 1
