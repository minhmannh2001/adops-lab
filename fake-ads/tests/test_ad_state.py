from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_ad_state_lists_every_ad_of_the_account_active_with_a_stable_daily_budget():
    first = client.get("/_state/ads", params={"account_id": "act_7778889999"}).json()
    again = client.get("/_state/ads", params={"account_id": "act_7778889999"}).json()

    assert len(first) == 12 and first == again
    assert {a["status"] for a in first} == {"ACTIVE"}
    assert all(isinstance(a["daily_budget"], int) and a["daily_budget"] % 1000 == 0 for a in first)
    assert client.get("/_state/ads", params={"account_id": "nope"}).status_code == 404


def test_writes_change_the_ad_state_and_every_write_is_logged():
    app.state.ads, app.state.writes = {}, []
    ad = client.get("/_state/ads", params={"account_id": "act_7778889999"}).json()[0]["ad_id"]

    client.post(f"/_state/ads/{ad}", json={"status": "PAUSED"})
    client.post(f"/_state/ads/{ad}", json={"daily_budget": 12000}, headers={"Idempotency-Key": "k1"})

    now = {a["ad_id"]: a for a in client.get("/_state/ads", params={"account_id": "act_7778889999"}).json()}[ad]
    assert (now["status"], now["daily_budget"]) == ("PAUSED", 12000)
    log = client.get("/_state/writes").json()
    assert [(w["ad_id"], w["change"], w["idempotency_key"]) for w in log] == [
        (ad, {"status": "PAUSED"}, None), (ad, {"daily_budget": 12000}, "k1")]


def test_writes_reject_unknown_ads_and_relative_or_empty_changes():
    assert client.post("/_state/ads/nope", json={"status": "PAUSED"}).status_code == 404
    ad = client.get("/_state/ads", params={"account_id": "act_7778889999"}).json()[0]["ad_id"]
    for bad in [{}, {"daily_budget_pct": 20}, {"status": "DELETED"}, {"daily_budget": 0}]:
        assert client.post(f"/_state/ads/{ad}", json=bad).status_code == 422, bad
