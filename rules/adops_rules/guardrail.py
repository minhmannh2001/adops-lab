"""Guardrail: pure check of one action against safety limits, just before it runs. No I/O.
The kill switch is not here: it pauses the executor (actions stay APPROVED) instead of blocking actions."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from adops_rules.engine import AdState


@dataclass(frozen=True)
class Config:
    max_change_pct: float = 20
    cooldown: timedelta = timedelta(hours=24)   # per ad: no flip-flopping
    daily_limit: int = 10                       # actions per account per day


@dataclass(frozen=True)
class Decision:
    verdict: Literal["allow", "clamp", "deny"]
    after: str               # the value to send (clamped if needed)
    reason: str | None = None


def check(action: dict, current: AdState, ad_history: list[datetime], account_today: int, now: datetime,
          config: Config = Config()) -> Decision:
    after = action["after_value"]
    if last := max((t for t in ad_history if t > now - config.cooldown), default=None):
        return Decision("deny", after, f"cooldown: ad changed at {last:%Y-%m-%d %H:%M} UTC, "
                                       f"next change allowed after {last + config.cooldown:%Y-%m-%d %H:%M} UTC")
    if account_today >= config.daily_limit:
        return Decision("deny", after, f"daily limit: account already had {account_today} actions today "
                                       f"(limit {config.daily_limit})")
    if action["action"] == "set_budget":
        asked, base = int(after), current.daily_budget
        low, high = round(base * (1 - config.max_change_pct / 100)), round(base * (1 + config.max_change_pct / 100))
        if not low <= asked <= high:
            sent = min(max(asked, low), high)
            return Decision("clamp", str(sent), f"budget {asked:,} is beyond ±{config.max_change_pct:g}% of "
                                                f"current {base:,}: sent {sent:,}")
    return Decision("allow", after)
