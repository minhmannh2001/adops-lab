from tests.conftest import D1, row


def test_cpa_per_ad_and_totals_with_unknown_cpa_when_no_cv(api, add_rows):
    add_rows(row("G1", D1, 60000, 4), row("G2", D1, 20000, 10), row("M1", D1, 12000, 0, platform="meta"))

    body = api.get("/api/accounts/hana/cpa", params={"start": "2026-12-01", "end": "2026-12-01"}).json()

    cpa = {a["ad_id"]: a["cpa"] for a in body["rows"]}
    assert cpa == {"G1": 15000, "G2": 2000, "M1": None}
    # Totals are total cost / total CV (92,000 / 14), not an average of ad CPAs.
    assert body["totals"] == {"impressions": 3000, "clicks": 150, "cost": 92000, "cv": 14.0, "cpa": 6571}


def test_range_sums_days_before_dividing_and_ignores_days_outside(api, add_rows):
    from datetime import date
    add_rows(row("G1", date(2026, 11, 30), 99999, 1),   # before the range
             row("G1", date(2026, 12, 1), 30000, 1),     # CPA 30,000 alone
             row("G1", date(2026, 12, 2), 30000, 3),     # CPA 10,000 alone
             row("G1", date(2026, 12, 3), 99999, 1))     # after the range

    body = api.get("/api/accounts/hana/cpa", params={"start": "2026-12-01", "end": "2026-12-02"}).json()

    # 60,000 / 4 = 15,000; the average of the daily CPAs would be 20,000.
    assert body["rows"] == [{"platform": "google", "campaign_id": "c1", "ad_id": "G1",
                            "impressions": 2000, "clicks": 100, "cost": 60000, "cv": 4.0, "cpa": 15000}]


def test_data_as_of_is_the_accounts_latest_load(api, add_rows):
    from datetime import datetime, timezone
    add_rows(row("G1", D1, 100, 1, loaded_at=datetime(2026, 12, 2, 1, 0, tzinfo=timezone.utc)),
             row("G2", D1, 100, 1, loaded_at=datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)),
             row("X1", D1, 100, 1, account="other", loaded_at=datetime(2026, 12, 9, 1, 0, tzinfo=timezone.utc)))

    body = api.get("/api/accounts/hana/cpa", params={"start": "2026-12-01", "end": "2026-12-01"}).json()

    # Must carry its timezone, or a browser in Tokyo shows it 9 hours off.
    assert datetime.fromisoformat(body["data_as_of"]) == datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)


def test_reversed_range_is_400_and_unknown_account_is_404_with_clear_messages(api, add_rows):
    add_rows(row("G1", D1, 100, 1))

    reversed_range = api.get("/api/accounts/hana/cpa", params={"start": "2026-12-07", "end": "2026-12-01"})
    unknown = api.get("/api/accounts/nobody/cpa", params={"start": "2026-12-01", "end": "2026-12-07"})

    assert reversed_range.status_code == 400
    assert reversed_range.json()["detail"] == "start (2026-12-07) is after end (2026-12-01)"
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "account 'nobody' not found"


def test_accounts_lists_each_account_once_with_its_platform(api, add_rows):
    add_rows(row("G1", D1, 100, 1), row("G2", D1, 100, 1), row("M1", D1, 100, 1, account="meta-acc", platform="meta"))

    assert api.get("/api/accounts").json() == [{"account_id": "hana", "platform": "google"},
                                               {"account_id": "meta-acc", "platform": "meta"}]


def test_group_by_campaign_sums_its_ads_and_keeps_the_same_total(api, add_rows):
    add_rows(row("G1", D1, 60000, 4, campaign="c1"), row("G2", D1, 20000, 10, campaign="c1"),
             row("G3", D1, 12000, 0, campaign="c2"))
    params = {"start": "2026-12-01", "end": "2026-12-01"}

    by_ad = api.get("/api/accounts/hana/cpa", params=params).json()
    by_campaign = api.get("/api/accounts/hana/cpa", params={**params, "group_by": "campaign"}).json()

    assert by_campaign["group_by"] == "campaign"
    assert [(r["campaign_id"], r["cost"], r["cv"], r["cpa"]) for r in by_campaign["rows"]] == [
        ("c1", 80000, 14.0, 5714), ("c2", 12000, 0.0, None)]
    assert by_campaign["totals"] == by_ad["totals"]


def test_group_by_day_returns_every_day_in_range_even_without_data(api, add_rows):
    from datetime import date
    add_rows(row("G1", date(2026, 12, 1), 30000, 2), row("G2", date(2026, 12, 1), 10000, 2),
             row("G1", date(2026, 12, 3), 5000, 0))   # Dec 2: nothing at all

    body = api.get("/api/accounts/hana/cpa",
                   params={"start": "2026-12-01", "end": "2026-12-03", "group_by": "day"}).json()

    assert [(r["day"], r["cost"], r["cv"], r["cpa"]) for r in body["rows"]] == [
        ("2026-12-01", 40000, 4.0, 10000),
        ("2026-12-02", 0, 0.0, None),       # a gap in the chart, not a zero CPA
        ("2026-12-03", 5000, 0.0, None)]


def test_unknown_grouping_is_422_and_a_range_over_a_year_is_400(api, add_rows):
    add_rows(row("G1", D1, 100, 1))

    bad_group = api.get("/api/accounts/hana/cpa", params={"start": "2026-12-01", "end": "2026-12-01", "group_by": "week"})
    too_long = api.get("/api/accounts/hana/cpa", params={"start": "2025-01-01", "end": "2026-12-01", "group_by": "day"})

    assert bad_group.status_code == 422
    assert "'ad', 'campaign' or 'day'" in bad_group.json()["detail"][0]["msg"]
    assert too_long.status_code == 400
    assert too_long.json()["detail"] == "range is 700 days, at most 366 allowed"


def test_concurrent_requests_share_one_client(api, add_rows):
    # The dashboard fires the table and the chart request at the same time.
    from concurrent.futures import ThreadPoolExecutor
    add_rows(row("G1", D1, 100, 1))
    params = {"start": "2026-12-01", "end": "2026-12-01"}

    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: api.get("/api/accounts/hana/cpa", params=params).status_code, range(40)))

    assert set(codes) == {200}
