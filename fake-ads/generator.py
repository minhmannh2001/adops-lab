"""Deterministic fake ad stats. Pure functions: same input, same output."""
import math
import random
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Ad:
    platform: str
    account_id: str
    campaign_id: str
    ad_id: str


@dataclass(frozen=True)
class AdStat:
    platform: str
    account_id: str
    campaign_id: str
    ad_id: str
    day: date
    impressions: int
    clicks: int
    cost_jpy: int
    conversions: float


# (platform, account_id, campaigns, ads per campaign): 3 accounts, 48 ads.
_ACCOUNTS = [
    ("google", "1112223333", 3, 6),
    ("google", "4445556666", 2, 6),
    ("meta", "act_7778889999", 3, 4),
]


# First ad of first campaign in every account spends but never converts,
# so CPA is undefined there (like ad M1 in the design doc).
NEVER_CONVERTS_SUFFIX = "-c1-a1"


# Days until a day's conversions are all reported (late conversions). Matches each platform's lookback.
ATTRIBUTION_DAYS = {"meta": 28, "google": 14}


def reported_share(platform: str, age_days: int) -> float:
    """Share of a day's final conversions visible `age_days` after it. Front-loaded: most arrive early."""
    window = ATTRIBUTION_DAYS[platform]
    return 1 - (1 - min(max(age_days, 0), window) / window) ** 2


def catalog() -> list[Ad]:
    return [
        Ad(platform, acc, f"{acc}-c{c}", f"{acc}-c{c}-a{a}")
        for platform, acc, n_campaigns, n_ads in _ACCOUNTS
        for c in range(1, n_campaigns + 1)
        for a in range(1, n_ads + 1)
    ]


def generate(seed: int, account_id: str, day: date, as_of: date | None = None) -> list[AdStat]:
    """as_of: the date the API is asked. None means long after, so every conversion is in."""
    out = []
    for ad in catalog():
        if ad.account_id != account_id:
            continue
        # Per-ad "personality", stable across days: some ads are cheap, some burn money.
        base = random.Random(f"{seed}:{ad.ad_id}")
        reach, ctr = base.randint(500, 20_000), base.uniform(0.005, 0.05)
        cpc, cvr = base.randint(30, 300), base.uniform(0.0, 0.08)
        if ad.ad_id.endswith(NEVER_CONVERTS_SUFFIX):
            cvr = 0.0
        # Daily noise.
        rng = random.Random(f"{seed}:{ad.ad_id}:{day.isoformat()}")
        impressions = int(reach * rng.uniform(0.7, 1.3))
        clicks = round(impressions * ctr * rng.uniform(0.8, 1.2))
        cost_jpy = round(clicks * cpc * rng.uniform(0.9, 1.1))
        conversions = float(round(clicks * cvr * rng.uniform(0.5, 1.5)))
        if as_of is not None:  # floor of a share that only grows: never goes down, exact once the share is 1
            conversions = float(math.floor(conversions * reported_share(ad.platform, (as_of - day).days)))
        out.append(AdStat(ad.platform, ad.account_id, ad.campaign_id, ad.ad_id, day,
                          impressions, clicks, cost_jpy, conversions))
    return out
