from datetime import date

import pytest
from fastapi.testclient import TestClient

import app as fake_ads
from adops_ingest.resilient_http import ResilientHttp
from adops_rules import store
from adops_rules.engine import AdDay, AdState, evaluate
from adops_rules.executor import reconcile_once, run_once

pytestmark = pytest.mark.integration
AD = "act_7778889999-c1-a1"
END = date(2026, 12, 7)
PAUSE = {"name": "dừng", "metric": "cpa", "op": ">", "threshold": 8000, "window_days": 7,
         "action": {"type": "pause"}}


@pytest.fixture
def platform():
    """fake-ads in-process with a clean ad state, write log and no write faults.
    max_attempts=1 like the real executor: retries belong to the queue, not to one call."""
    fake_ads.app.state.ads, fake_ads.app.state.writes = {}, []
    fake_ads.app.state.write_faults = {"status": None, "delay": 0}
    return ResilientHttp(TestClient(fake_ads.app), max_attempts=1)


@pytest.fixture
def live_platform(platform):
    """fake-ads served by uvicorn on a free port, for client timeouts (TestClient ignores them)."""
    import threading

    import httpx
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(fake_ads.app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        pass
    port = server.servers[0].sockets[0].getsockname()[1]
    yield ResilientHttp(httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=0.5), max_attempts=1)
    server.should_exit = True
    thread.join()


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


def test_write_that_lands_but_times_out_is_unknown_until_reconcile_finds_it_done(db, live_platform):
    store.approve(db, propose(db))
    fake_ads.app.state.write_faults = {"status": None, "delay": 1.5}   # writes, then answers after 1.5 s

    unknown = run_once(db, live_platform, worker="w1")

    assert unknown["status"] == "UNKNOWN"                               # never guess success or failure
    fake_ads.app.state.write_faults = {"status": None, "delay": 0}
    assert reconcile_once(db, live_platform)["status"] == "DONE"        # the ad is PAUSED on the platform
    assert len(fake_ads.app.state.writes) == 1                          # no second write


def test_client_error_fails_at_once_without_retry(db, platform):
    store.approve(db, propose(db))
    fake_ads.app.state.write_faults = {"status": 422, "delay": 0}

    failed = run_once(db, platform, worker="w1")

    assert (failed["status"], failed["attempts"]) == ("FAILED", 1)
    assert run_once(db, platform, worker="w1") is None


def test_server_error_is_retried_later_and_gives_up_after_three_attempts(db, platform):
    def due_now():  # skip the back-off wait instead of sleeping in the test
        db.execute("UPDATE actions SET retry_at = now()")

    store.approve(db, propose(db))
    fake_ads.app.state.write_faults = {"status": 500, "delay": 0}

    first = run_once(db, platform, worker="w1")
    assert first["status"] == "APPROVED" and first["retry_at"] > first["updated_at"]
    assert run_once(db, platform, worker="w1") is None                  # not before retry_at
    due_now()
    assert run_once(db, platform, worker="w1")["status"] == "APPROVED"  # attempt 2
    due_now()
    gave_up = run_once(db, platform, worker="w1")                       # attempt 3
    assert (gave_up["status"], gave_up["attempts"]) == ("FAILED", 3) and "gave up" in gave_up["error"]


def test_server_error_that_clears_succeeds_on_retry(db, platform):
    store.approve(db, propose(db))
    fake_ads.app.state.write_faults = {"status": 503, "delay": 0}
    run_once(db, platform, worker="w1")
    fake_ads.app.state.write_faults = {"status": None, "delay": 0}
    db.execute("UPDATE actions SET retry_at = now()")

    assert run_once(db, platform, worker="w1")["status"] == "DONE"
    assert len(fake_ads.app.state.writes) == 1


def test_action_left_executing_by_a_dead_executor_is_finished_by_another_after_its_lease(db, platform):
    from adops_rules.executor import claim
    store.approve(db, propose(db))
    claim(db, "dead-worker", lease="0 seconds")              # took it, then crashed before calling the platform
    assert run_once(db, platform, worker="w2") is None        # EXECUTING is not up for normal claims

    assert reconcile_once(db, platform)["status"] == "APPROVED"   # ad not paused yet: run it again
    db.execute("UPDATE actions SET retry_at = now()")
    done = run_once(db, platform, worker="w2")

    assert (done["status"], done["claimed_by"]) == ("DONE", "w2")
    assert len(fake_ads.app.state.writes) == 1


def test_dead_executor_whose_write_landed_is_reconciled_to_done_without_writing_again(db, platform):
    from adops_rules.executor import claim
    store.approve(db, propose(db))
    claim(db, "dead-worker", lease="0 seconds")
    platform.post(f"/_state/ads/{AD}", json={"status": "PAUSED"})   # its write reached the platform, then it died

    assert reconcile_once(db, platform)["status"] == "DONE"
    assert len(fake_ads.app.state.writes) == 1


def test_lease_still_running_is_left_alone(db, platform):
    from adops_rules.executor import claim
    store.approve(db, propose(db))
    claim(db, "busy-worker")                                  # 30 s lease, still working

    assert reconcile_once(db, platform) is None
