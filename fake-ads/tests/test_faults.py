import pytest
from fastapi.testclient import TestClient

import app as fake_ads

URL = "/v18/customers/1112223333/googleAds:search"
BODY = {"query": "WHERE segments.date BETWEEN '2026-12-01' AND '2026-12-01'", "pageSize": 1}


@pytest.fixture
def client():
    before = fake_ads.app.state.faults
    yield TestClient(fake_ads.app)
    fake_ads.app.state.faults = before


def test_calls_over_the_limit_get_429_with_retry_after_and_quota_usage(client):
    t = [1000.25]
    fake_ads.app.state.faults = fake_ads.Faults(rate_limit=2, clock=lambda: t[0])
    first, second, third = (client.post(URL, json=BODY) for _ in range(3))

    assert [r.status_code for r in (first, second, third)] == [200, 200, 429]
    assert [r.headers["X-Quota-Usage"] for r in (first, second, third)] == ["50", "100", "150"]
    assert third.headers["Retry-After"] == "1"

    t[0] = 1001.0  # next window
    assert client.post(URL, json=BODY).status_code == 200
