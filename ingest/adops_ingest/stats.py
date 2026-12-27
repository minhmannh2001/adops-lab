from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class DailyAdStat:
    """One ad, one day, any platform. Money is whole yen; conversions may be fractional."""
    platform: str
    account_id: str
    campaign_id: str
    ad_id: str
    day: date
    impressions: int
    clicks: int
    cost_jpy: int
    conversions: float
