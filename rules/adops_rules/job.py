"""evaluate_rules: the I/O around the pure engine. Clients are passed in, so the DAG stays a thin caller."""
from collections.abc import Callable
from datetime import date, timedelta

from opentelemetry import trace

from adops_rules import store
from adops_rules.engine import AdDay, AdState, evaluate

tracer = trace.get_tracer(__name__)


def evaluate_rules(ch, pg, ad_states: Callable[[str], dict[str, AdState]], window_end: date,
                   database: str = "adops") -> int:
    """Proposals for every enabled rule over the window ending at window_end. Returns how many were new."""
    with tracer.start_as_current_span("evaluate_rules", attributes={"rules.window_end": window_end.isoformat()}) as span:
        rules = [r for r in store.list_rules(pg) if r.enabled]
        if not rules:
            return 0
        start = window_end - timedelta(days=max(r.window_days for r in rules) - 1)
        rows = ch.query(f"SELECT platform, account_id, ad_id, day, cost, cv FROM {database}.fct_ad_daily "
                        "WHERE day BETWEEN %(start)s AND %(end)s", parameters={"start": start, "end": window_end})
        days = [AdDay(*r) for r in rows.result_rows]
        states = {}
        for account in {d.account_id for d in days}:
            states |= ad_states(account)
        new = store.save_proposals(pg, evaluate(rules, days, states, window_end))
        span.set_attributes({"rules.count": len(rules), "rules.ad_days": len(days), "rules.new_proposals": new})
        return new
