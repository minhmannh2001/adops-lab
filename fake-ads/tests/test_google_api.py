from datetime import date, timedelta

from fastapi.testclient import TestClient

from app import SEED, app
from generator import generate

client = TestClient(app)
CUSTOMER = "1112223333"
URL = f"/v18/customers/{CUSTOMER}/googleAds:search"
QUERY = ("SELECT campaign.id, ad_group_ad.ad.id, segments.date, metrics.impressions, "
         "metrics.clicks, metrics.cost_micros, metrics.conversions FROM ad_group_ad "
         "WHERE segments.date BETWEEN '2026-12-01' AND '2026-12-07'")


def search_all(page_size=7):
    rows, token, pages = [], None, 0
    while True:
        body = {"query": QUERY, "pageSize": page_size}
        if token:
            body["pageToken"] = token
        res = client.post(URL, json=body)
        assert res.status_code == 200, res.text
        data = res.json()
        rows += data["results"]
        pages += 1
        token = data.get("nextPageToken")
        if not token:
            return rows, pages


def test_paging_returns_every_row_exactly_once():
    rows, pages = search_all(page_size=7)
    got = [(r["adGroupAd"]["ad"]["id"], r["segments"]["date"]) for r in rows]
    want = [(s.ad_id, s.day.isoformat())
            for i in range(7) for s in generate(SEED, CUSTOMER, date(2026, 12, 1) + timedelta(days=i))]
    assert len(got) == len(set(got))
    assert sorted(got) == sorted(want)
    assert pages > 1


def test_cost_is_in_micros_as_int64_string():
    rows, _ = search_all(page_size=1000)
    stats = {(s.ad_id, s.day.isoformat()): s
             for i in range(7) for s in generate(SEED, CUSTOMER, date(2026, 12, 1) + timedelta(days=i))}
    for r in rows:
        s = stats[(r["adGroupAd"]["ad"]["id"], r["segments"]["date"])]
        assert r["metrics"]["costMicros"] == str(s.cost_jpy * 1_000_000)


def test_query_without_date_range_is_rejected():
    res = client.post(URL, json={"query": "SELECT metrics.clicks FROM ad_group_ad"})
    assert res.status_code == 400


def test_unknown_customer_is_not_found():
    res = client.post("/v18/customers/0000000000/googleAds:search", json={"query": QUERY})
    assert res.status_code == 404
