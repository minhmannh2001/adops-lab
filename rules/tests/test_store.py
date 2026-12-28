import pytest

from adops_rules.engine import evaluate
from adops_rules.store import create_rule, list_actions, save_proposals
from tests.test_engine import END, HANA, states

pytestmark = pytest.mark.integration
CPA_RULE = {"name": "CPA 7 ngày > 8,000 thì dừng", "metric": "cpa", "op": ">", "threshold": 8000,
            "window_days": 7, "action": {"type": "pause"}}


def test_evaluating_twice_on_the_same_data_stores_each_proposal_once(db):
    rule = create_rule(db, CPA_RULE)
    proposals = evaluate([rule], HANA, states("G1", "G2", "M1"), window_end=END)

    assert save_proposals(db, proposals) == 1
    assert save_proposals(db, proposals) == 0          # same idempotency key: skipped
    [stored] = list_actions(db)
    assert (stored["ad_id"], stored["status"], stored["before_value"], stored["after_value"]) == \
        ("G1", "PROPOSED", "ACTIVE", "PAUSED")
    assert stored["reason"]["actual"] == 15000
