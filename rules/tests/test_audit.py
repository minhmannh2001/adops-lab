import pytest

import app as fake_ads
from adops_rules import store
from adops_rules.executor import run_once
from tests.test_executor import AD, PAUSE, platform, propose  # noqa: F401  (platform is a fixture)

pytestmark = pytest.mark.integration


def chain(db, action_id):
    return [(a["from_status"], a["to_status"], a["actor"]) for a in store.list_audit(db, action_id)]


def test_done_action_has_the_full_audit_chain_with_who_did_each_step(db, platform):
    action_id = propose(db)
    store.approve(db, action_id)

    run_once(db, platform, worker="w1")

    rule_id = store.list_actions(db)[0]["rule_id"]
    assert chain(db, action_id) == [(None, "PROPOSED", f"rule:{rule_id}"), ("PROPOSED", "APPROVED", "operator"),
                                    ("APPROVED", "EXECUTING", "executor:w1"), ("EXECUTING", "DONE", "executor:w1")]
    done = store.list_audit(db, action_id)[-1]
    assert (done["before_value"], done["after_value"], done["at"] is not None) == ("ACTIVE", "PAUSED", True)


@pytest.mark.parametrize("sql", ["UPDATE audit SET actor = 'someone else'", "DELETE FROM audit", "TRUNCATE audit"])
def test_audit_rows_can_never_be_changed_or_removed(db, sql):
    import psycopg
    propose(db)

    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        db.execute(sql)
    assert len(store.list_audit(db)) == 1


AUTO = {**PAUSE, "auto": True}


def test_auto_rule_gets_executed_without_a_click_and_the_audit_names_the_rule_as_approver(db, platform):
    action_id = propose(db, AUTO)

    done = run_once(db, platform, worker="w1")

    assert (done["id"], done["status"]) == (action_id, "DONE")
    assert [(a["to_status"], a["actor"]) for a in store.list_audit(db, action_id)][1] == ("APPROVED", "rule")


def test_auto_rule_still_goes_through_the_guardrail(db, platform):
    store.approve(db, propose(db))
    run_once(db, platform, worker="w1")                     # the ad was just changed
    action_id = propose(db, {**AUTO, "action": {"type": "set_budget", "change_pct": 10}, "op": "<", "threshold": 99999})

    blocked = run_once(db, platform, worker="w1")

    assert (blocked["id"], blocked["status"]) == (action_id, "BLOCKED")
    assert "cooldown" in store.list_audit(db, action_id)[-1]["detail"]
    assert len(fake_ads.app.state.writes) == 1


def test_auto_and_dry_run_together_stay_a_dry_run(db, platform):
    action_id = propose(db, {**AUTO, "dry_run": True})

    assert run_once(db, platform, worker="w1") is None
    assert [a["to_status"] for a in store.list_audit(db, action_id)] == ["DRY_RUN"]


def test_timeout_then_reconcile_is_told_step_by_step(db, platform):
    from adops_rules.executor import claim, reconcile_once
    action_id = propose(db)
    store.approve(db, action_id)
    claim(db, "dead-worker", lease="0 seconds")
    platform.post(f"/_state/ads/{AD}", json={"status": "PAUSED"})    # its write landed, then it died

    reconcile_once(db, platform)

    assert chain(db, action_id)[2:] == [("APPROVED", "EXECUTING", "executor:dead-worker"),
                                        ("EXECUTING", "DONE", "reconcile")]
