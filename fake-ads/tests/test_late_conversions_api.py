from datetime import date, timedelta

from fastapi.testclient import TestClient

from app import SEED, app
from generator import generate

client = TestClient(app)
DAY = date(2026, 12, 1)
URL = "/v18/customers/1112223333/googleAds:search"
BODY = {"query": "WHERE segments.date BETWEEN '2026-12-01' AND '2026-12-01'", "pageSize": 100}


def google_cv():
    return sum(float(r["metrics"]["conversions"]) for r in client.post(URL, json=BODY).json()["results"])


def test_conversions_follow_the_fake_today_and_null_restores_the_real_date():
    assert client.put("/_fake/today", json={"date": "2026-12-04"}).json() == {"today": "2026-12-04"}
    early = google_cv()
    client.put("/_fake/today", json={"date": "2026-12-20"})
    settled = google_cv()

    assert early == sum(s.conversions for s in generate(SEED, "1112223333", DAY, as_of=DAY + timedelta(days=3)))
    assert settled == sum(s.conversions for s in generate(SEED, "1112223333", DAY))
    assert early < settled
    assert client.put("/_fake/today", json={"date": None}).json()["today"] != "2026-12-20"
