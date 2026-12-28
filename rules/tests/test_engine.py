from datetime import date

from adops_rules.engine import AdDay, AdState, Rule, evaluate

END = date(2026, 12, 7)
CPA_OVER_8000_PAUSE = Rule.model_validate({
    "id": 1, "name": "CPA 7 ngày > 8,000 thì dừng", "metric": "cpa", "op": ">", "threshold": 8000,
    "window_days": 7, "action": {"type": "pause"}})


def day(ad_id, cost, cv, *, d=END, platform="google"):
    return AdDay(platform=platform, account_id="hana", ad_id=ad_id, day=d, cost=cost, cv=cv)


def states(*ad_ids, budget=10000):
    return {a: AdState(status="ACTIVE", daily_budget=budget) for a in ad_ids}


HANA = [day("G1", 60000, 4), day("G2", 20000, 10), day("M1", 12000, 0, platform="meta")]


def test_cpa_rule_picks_only_the_ad_over_target_and_never_one_without_conversions():
    proposals = evaluate([CPA_OVER_8000_PAUSE], HANA, states("G1", "G2", "M1"), window_end=END)

    assert [p.ad_id for p in proposals] == ["G1"]
    g1 = proposals[0]
    assert (g1.action, g1.before, g1.after, g1.status) == ("pause", "ACTIVE", "PAUSED", "PROPOSED")
    assert g1.reason == {"metric": "cpa", "actual": 15000, "op": ">", "threshold": 8000,
                         "window_days": 7, "window_end": "2026-12-07"}
    assert g1.idempotency_key == "1:google:G1:2026-12-07"


import pytest
from pydantic import ValidationError


@pytest.mark.parametrize("bad", [{"metric": "__import__('os').system('rm -rf /')"}, {"op": "!="},
                                 {"metric": "roas"}, {"action": {"type": "delete_campaign"}},
                                 {"window_days": 0}])
def test_rules_outside_the_allowed_metrics_ops_and_actions_are_rejected(bad):
    rule = {"id": 1, "name": "x", "metric": "cpa", "op": ">", "threshold": 1, "window_days": 7,
            "action": {"type": "pause"}} | bad
    with pytest.raises(ValidationError):
        Rule.model_validate(rule)


def test_minimums_skip_ads_with_too_little_data_and_days_outside_the_window_do_not_count():
    rule = CPA_OVER_8000_PAUSE.model_copy(update={"min_cost": 30000, "min_cv": 2})
    data = [day("G1", 60000, 4),                                   # passes both minimums
            day("G3", 20000, 1),                                   # CPA 20,000 but cost 20,000 < 30,000
            day("G4", 45000, 1),                                   # CPA 45,000 but only 1 CV < 2
            day("G5", 9000, 1, d=date(2026, 11, 30)), day("G5", 40000, 5)]  # 8,000 in window; 8,167 if Nov 30 leaked in

    assert [p.ad_id for p in evaluate([rule], data, states("G1", "G3", "G4", "G5"), window_end=END)] == ["G1"]


def test_cost_metric_compares_total_cost_not_cpa():
    rule = CPA_OVER_8000_PAUSE.model_copy(update={"metric": "cost", "threshold": 50000})
    [p] = evaluate([rule], HANA, states("G1", "G2", "M1"), window_end=END)
    assert (p.ad_id, p.reason["actual"]) == ("G1", 60000)


def test_budget_raise_for_a_good_cpa_is_proposed_as_an_absolute_amount():
    raise_good = Rule.model_validate({"id": 2, "name": "CPA tốt thì tăng 20%", "metric": "cpa", "op": "<",
                                      "threshold": 5000, "window_days": 7,
                                      "action": {"type": "set_budget", "change_pct": 20}})

    [g2] = evaluate([raise_good], HANA, states("G1", "G2", "M1", budget=10000), window_end=END)

    # "Set the budget to 12,000", never "add 20%": a retried absolute command lands on the same value.
    assert (g2.ad_id, g2.action, g2.before, g2.after) == ("G2", "set_budget", "10000", "12000")


def test_disabled_rules_propose_nothing_and_dry_run_rules_propose_dry_run():
    off = CPA_OVER_8000_PAUSE.model_copy(update={"enabled": False})
    dry = CPA_OVER_8000_PAUSE.model_copy(update={"dry_run": True})
    data = states("G1", "G2", "M1")

    assert evaluate([off], HANA, data, window_end=END) == []
    assert [p.status for p in evaluate([dry], HANA, data, window_end=END)] == ["DRY_RUN"]
