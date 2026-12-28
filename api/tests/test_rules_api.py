from datetime import date

from adops_rules.engine import AdDay, AdState, evaluate
from adops_rules.store import save_proposals

CPA_RULE = {"name": "CPA 7 ngày > 8,000 thì dừng", "metric": "cpa", "op": ">", "threshold": 8000,
            "window_days": 7, "action": {"type": "pause"}}


def test_create_rule_rejects_unknown_metric_with_422_and_stores_a_valid_one(ops_api):
    bad = ops_api.post("/api/rules", json={**CPA_RULE, "metric": "__import__('os')"})
    good = ops_api.post("/api/rules", json=CPA_RULE)

    assert bad.status_code == 422
    assert good.status_code == 201
    assert [r["name"] for r in ops_api.get("/api/rules").json()] == [CPA_RULE["name"]]


def test_rule_can_be_switched_off(ops_api):
    rule_id = ops_api.post("/api/rules", json=CPA_RULE).json()["id"]

    assert ops_api.patch(f"/api/rules/{rule_id}", json={"enabled": False}).json()["enabled"] is False
    assert ops_api.patch("/api/rules/999", json={"enabled": False}).status_code == 404


def test_proposals_list_shows_reason_and_before_after(ops_api, pg):
    from adops_rules.store import list_rules
    ops_api.post("/api/rules", json=CPA_RULE)
    days = [AdDay("google", "hana", "G1", date(2026, 12, 7), 60000, 4)]
    save_proposals(pg, evaluate(list_rules(pg), days, {"G1": AdState("ACTIVE", 10000)}, date(2026, 12, 7)))

    [p] = ops_api.get("/api/proposals", params={"status": "PROPOSED"}).json()
    assert (p["ad_id"], p["before_value"], p["after_value"], p["reason"]["actual"]) == ("G1", "ACTIVE", "PAUSED", 15000)
    assert ops_api.get("/api/proposals", params={"status": "DONE"}).json() == []


def _proposal(ops_api, pg) -> int:
    from adops_rules.store import list_actions, list_rules
    ops_api.post("/api/rules", json=CPA_RULE)
    days = [AdDay("google", "hana", "G1", date(2026, 12, 7), 60000, 4)]
    save_proposals(pg, evaluate(list_rules(pg), days, {"G1": AdState("ACTIVE", 10000)}, date(2026, 12, 7)))
    return list_actions(pg)[0]["id"]


def test_approve_is_repeatable_and_stores_the_trace_of_the_click(ops_api, pg):
    action_id = _proposal(ops_api, pg)
    tp = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"

    first = ops_api.post(f"/api/proposals/{action_id}/approve", headers={"traceparent": tp})
    again = ops_api.post(f"/api/proposals/{action_id}/approve")

    assert (first.status_code, first.json()["status"]) == (200, "APPROVED")
    assert (again.status_code, again.json()["status"]) == (200, "APPROVED")
    assert first.json()["traceparent"].startswith("00-0af7651916cd43dd8448eb211c80319c-")  # same trace
    assert ops_api.post(f"/api/proposals/{action_id}/reject").status_code == 409
    assert ops_api.post("/api/proposals/999/approve").status_code == 404


def test_kill_switch_can_be_turned_on_and_off(ops_api):
    assert ops_api.get("/api/kill-switch").json() == {"on": False}
    assert ops_api.put("/api/kill-switch", json={"on": True}).json() == {"on": True}
    assert ops_api.get("/api/kill-switch").json() == {"on": True}
    assert ops_api.put("/api/kill-switch", json={"on": "maybe"}).status_code == 422


def test_audit_is_readable_per_action_and_cannot_be_changed_through_the_api(ops_api, pg):
    action_id = _proposal(ops_api, pg)
    ops_api.post(f"/api/proposals/{action_id}/approve")

    rows = ops_api.get("/api/audit", params={"action_id": action_id}).json()

    assert [(r["to_status"], r["actor"]) for r in rows] == [("PROPOSED", "rule:1"), ("APPROVED", "operator")]
    for method in ("post", "put", "patch", "delete"):
        assert getattr(ops_api, method)("/api/audit").status_code == 405
