from datetime import date

import pytest
from fastapi.testclient import TestClient

import app as fake_ads
from adops_ingest.resilient_http import ResilientHttp
from adops_rules import store
from adops_rules.engine import AdDay, AdState, evaluate
from adops_rules.executor import run_once

pytestmark = pytest.mark.integration
AD = "act_7778889999-c1-a1"
END = date(2026, 12, 7)
PAUSE = {"name": "dừng", "metric": "cpa", "op": ">", "threshold": 8000, "window_days": 7,
         "action": {"type": "pause"}}


@pytest.fixture
def platform():
    """fake-ads in-process with a clean ad state and write log."""
    fake_ads.app.state.ads, fake_ads.app.state.writes = {}, []
    return ResilientHttp(TestClient(fake_ads.app), base_delay=0)


def propose(db, spec=PAUSE, ad_id=AD, budget=10000, platform="meta", account="act_7778889999") -> int:
    rule = store.create_rule(db, spec)
    days = [AdDay(platform, account, ad_id, END, 60000, 4)]
    store.save_proposals(db, evaluate([rule], days, {ad_id: AdState("ACTIVE", budget)}, END))
    return store.list_actions(db)[0]["id"]


def test_approved_pause_is_executed_once_on_the_platform_and_marked_done(db, platform):
    action_id = propose(db)
    store.approve(db, action_id)

    done = run_once(db, platform, worker="w1")

    assert (done["id"], done["status"]) == (action_id, "DONE")
    assert [(w["ad_id"], w["change"]) for w in fake_ads.app.state.writes] == [(AD, {"status": "PAUSED"})]
    assert run_once(db, platform, worker="w1") is None   # nothing left to do


def test_budget_change_is_sent_as_an_absolute_amount(db, platform):
    raise20 = {**PAUSE, "op": "<", "threshold": 99999, "action": {"type": "set_budget", "change_pct": 20}}
    fake_ads.app.state.ads[AD] = {"daily_budget": 10000}
    store.approve(db, propose(db, raise20, budget=10000))

    run_once(db, platform, worker="w1")

    [write] = fake_ads.app.state.writes
    assert write["change"] == {"daily_budget": 12000}


def test_rejected_action_is_never_executed_and_cannot_be_approved_afterwards(db, platform):
    action_id = propose(db)
    store.reject(db, action_id)

    assert run_once(db, platform, worker="w1") is None
    with pytest.raises(store.Conflict):
        store.approve(db, action_id)
    assert fake_ads.app.state.writes == []


def test_approving_twice_executes_once(db, platform):
    action_id = propose(db)
    store.approve(db, action_id)
    store.approve(db, action_id)                      # double click
    run_once(db, platform, worker="w1")
    assert store.approve(db, action_id)["status"] == "DONE"   # late retry of the click: still harmless
    run_once(db, platform, worker="w1")

    assert len(fake_ads.app.state.writes) == 1


def test_two_executors_in_parallel_never_take_the_same_action(db, platform):
    import threading

    import psycopg
    # 20 different ads over 3 accounts: no cooldown, every account under its daily limit of 10.
    accounts = sorted({a.account_id for a in fake_ads.catalog()})
    ads = [a for acc in accounts for a in [x for x in fake_ads.catalog() if x.account_id == acc][:7]][:20]
    for a in ads:
        store.approve(db, propose(db, ad_id=a.ad_id, platform=a.platform, account=a.account_id))
    done = {"w1": [], "w2": []}

    def executor(worker):
        with psycopg.connect(f"postgresql://adops:adops@localhost:5432/{db.info.dbname}", autocommit=True) as conn:
            http = ResilientHttp(TestClient(fake_ads.app), base_delay=0)
            while (action := run_once(conn, http, worker)) is not None:
                done[worker].append(action["id"])

    threads = [threading.Thread(target=executor, args=(w,)) for w in done]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert sorted(done["w1"] + done["w2"]) == sorted(a["id"] for a in store.list_actions(db))
    assert len(fake_ads.app.state.writes) == 20
    assert {a["status"] for a in store.list_actions(db)} == {"DONE"}


def test_execution_continues_the_trace_of_the_approve_click(db, platform):
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    spans = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(spans))
    trace.set_tracer_provider(provider)
    click_trace = "0af7651916cd43dd8448eb211c80319c"
    store.approve(db, propose(db), traceparent=f"00-{click_trace}-b7ad6b7169203331-01")

    run_once(db, platform, worker="w1")

    [span] = [s for s in spans.get_finished_spans() if s.name == "execute action"]
    assert format(span.context.trace_id, "032x") == click_trace
    assert format(span.parent.span_id, "016x") == "b7ad6b7169203331"


def test_kill_switch_pauses_execution_and_releasing_it_resumes(db, platform):
    action_id = propose(db)
    store.approve(db, action_id)

    store.set_kill_switch(db, True)
    assert run_once(db, platform, worker="w1") is None
    assert fake_ads.app.state.writes == []
    assert store.list_actions(db)[0]["status"] == "APPROVED"     # waiting, not blocked

    store.set_kill_switch(db, False)
    assert run_once(db, platform, worker="w1")["status"] == "DONE"
    assert store.kill_switch(db) is False


DOUBLE = {**PAUSE, "op": "<", "threshold": 99999, "action": {"type": "set_budget", "change_pct": 100}}


def test_budget_beyond_20_percent_of_the_live_budget_is_clamped_before_sending(db, platform):
    fake_ads.app.state.ads[AD] = {"daily_budget": 10000}          # live budget on the platform
    store.approve(db, propose(db, DOUBLE, budget=10000))          # rule asks for 20,000

    done = run_once(db, platform, worker="w1")

    assert [w["change"] for w in fake_ads.app.state.writes] == [{"daily_budget": 12000}]
    assert (done["status"], done["after_value"]) == ("DONE", "12000")
    assert done["guardrail"]["verdict"] == "clamp" and done["guardrail"]["requested"] == "20000"


def test_second_action_on_an_ad_within_cooldown_is_blocked_without_calling_the_platform(db, platform):
    store.approve(db, propose(db))
    run_once(db, platform, worker="w1")                            # paused the ad just now
    raise_budget = {**DOUBLE, "action": {"type": "set_budget", "change_pct": 10}}
    store.approve(db, propose(db, raise_budget))

    blocked = run_once(db, platform, worker="w1")

    assert blocked["status"] == "BLOCKED" and "cooldown" in blocked["guardrail"]["reason"]
    assert len(fake_ads.app.state.writes) == 1


def test_eleventh_action_of_the_day_on_one_account_is_blocked(db, platform):
    ads = [a.ad_id for a in fake_ads.catalog() if a.account_id == "act_7778889999"][:11]
    for ad_id in ads:
        store.approve(db, propose(db, ad_id=ad_id))

    results = [run_once(db, platform, worker="w1") for _ in ads]

    assert [r["status"] for r in results] == ["DONE"] * 10 + ["BLOCKED"]
    assert "daily limit" in results[-1]["guardrail"]["reason"]
    assert len(fake_ads.app.state.writes) == 10
