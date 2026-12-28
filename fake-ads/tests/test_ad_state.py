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
