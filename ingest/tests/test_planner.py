from datetime import date, datetime, timezone

import pytest

from adops_ingest.planner import plan_jobs

# Airflow hands data_interval_start in UTC. 00:00 JST on Dec 1 is 15:00 UTC on Nov 30.
DEC1_JST_IN_UTC = datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)


def test_the_day_is_the_jst_calendar_day_not_the_utc_one():
    jobs = plan_jobs(DEC1_JST_IN_UTC)
    assert {j["day"] for j in jobs} == {date(2026, 12, 1)}


def test_all_accounts_by_default_or_only_the_one_asked_for():
    assert {j["account_id"] for j in plan_jobs(DEC1_JST_IN_UTC)} == {"1112223333", "4445556666", "act_7778889999"}
    assert plan_jobs(DEC1_JST_IN_UTC, account_id="act_7778889999") == [
        {"platform": "meta", "account_id": "act_7778889999", "day": date(2026, 12, 1)}]


def test_unknown_account_fails_before_any_api_call():
    with pytest.raises(ValueError, match="act_typo"):
        plan_jobs(DEC1_JST_IN_UTC, account_id="act_typo")


def test_lookback_refetches_the_previous_days_for_each_account():
    jobs = plan_jobs(DEC1_JST_IN_UTC, account_id="1112223333", lookback_days=2)
    assert [j["day"] for j in jobs] == [date(2026, 12, 1), date(2026, 11, 30), date(2026, 11, 29)]
