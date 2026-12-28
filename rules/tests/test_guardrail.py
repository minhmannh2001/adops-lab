from datetime import datetime, timedelta, timezone

import pytest

from adops_rules.engine import AdState
from adops_rules.guardrail import check

NOW = datetime(2026, 12, 28, 3, 0, tzinfo=timezone.utc)
ACTIVE_10K = AdState("ACTIVE", 10000)


def budget(after: int) -> dict:
    return {"action": "set_budget", "after_value": str(after)}


@pytest.mark.parametrize("asked, sent, verdict", [
    (50000, "12000", "clamp"),   # +400% from 10,000: at most +20%
    (11000, "11000", "allow"),
    (5000, "8000", "clamp"),     # -50%: at most -20%
])
def test_budget_changes_are_held_within_20_percent_of_the_current_budget(asked, sent, verdict):
    d = check(budget(asked), ACTIVE_10K, ad_history=[], account_today=0, now=NOW)

    assert (d.verdict, d.after) == (verdict, sent)
    assert (d.reason is None) == (verdict == "allow")


PAUSE = {"action": "pause", "after_value": "PAUSED"}


def test_second_action_on_the_same_ad_within_24_hours_is_denied_by_cooldown():
    recent = check(PAUSE, ACTIVE_10K, ad_history=[NOW - timedelta(hours=23)], account_today=1, now=NOW)
    old = check(PAUSE, ACTIVE_10K, ad_history=[NOW - timedelta(hours=25)], account_today=1, now=NOW)

    assert recent.verdict == "deny" and "cooldown" in recent.reason
    assert old.verdict == "allow"


def test_account_over_its_daily_action_limit_is_denied():
    at_limit = check(PAUSE, ACTIVE_10K, ad_history=[], account_today=10, now=NOW)
    below = check(PAUSE, ACTIVE_10K, ad_history=[], account_today=9, now=NOW)

    assert at_limit.verdict == "deny" and "daily limit" in at_limit.reason
    assert below.verdict == "allow"
