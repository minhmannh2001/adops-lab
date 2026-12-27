from datetime import date, timedelta

import pytest

from generator import catalog, generate

DAY = date(2026, 12, 1)


def first_account():
    return catalog()[0].account_id


def test_same_seed_same_stats():
    acc = first_account()
    assert generate(42, acc, DAY) == generate(42, acc, DAY)


def test_different_seed_different_stats():
    acc = first_account()
    assert generate(42, acc, DAY) != generate(43, acc, DAY)


def all_stats(seed=42, days=60):
    accounts = {ad.account_id for ad in catalog()}
    return [s for acc in accounts for i in range(days)
            for s in generate(seed, acc, DAY + timedelta(days=i))]


@pytest.mark.parametrize("seed", range(3))
def test_stats_are_always_plausible(seed):
    stats = all_stats(seed)
    assert stats
    for s in stats:
        assert 0 <= s.clicks <= s.impressions, s
        assert 0 <= s.conversions <= s.clicks, s
        assert s.cost_jpy >= 0, s
        assert (s.clicks == 0) <= (s.cost_jpy == 0), s  # no clicks, no spend (CPC model)


@pytest.mark.parametrize("seed", range(10))
def test_every_account_has_an_ad_that_spends_but_never_converts(seed):
    by_ad = {}
    for s in all_stats(seed):
        cost, cv = by_ad.get(s.ad_id, (0, 0.0))
        by_ad[(s.account_id, s.ad_id)] = (cost + s.cost_jpy, cv + s.conversions)
    for acc in {ad.account_id for ad in catalog()}:
        assert any(cost > 0 and cv == 0
                   for (a, _), (cost, cv) in by_ad.items() if a == acc), acc
