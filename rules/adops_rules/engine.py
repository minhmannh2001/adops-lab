"""Rule engine: pure function from rules + daily ad stats + ad state to proposals. No I/O."""
import operator
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

# The only metrics and comparisons a rule may use. Looked up, never eval'd.
OPS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}


class Pause(BaseModel):
    type: Literal["pause"]


class SetBudget(BaseModel):
    type: Literal["set_budget"]
    change_pct: float = Field(gt=-100, le=100)  # +20 raises 20%; guardrail (#13) caps what really runs


class Rule(BaseModel):
    id: int
    name: str
    metric: Literal["cpa", "cost", "cv"]
    op: Literal[">", ">=", "<", "<="]
    threshold: float
    window_days: int = Field(ge=1, le=90)
    min_cost: int = 0     # too little data: no decision
    min_cv: float = 0
    action: Pause | SetBudget
    enabled: bool = True
    dry_run: bool = False  # proposals are recorded as DRY_RUN and never executed
    auto: bool = False     # proposals are approved by the rule itself; the guardrail still applies


@dataclass(frozen=True)
class AdDay:
    platform: str
    account_id: str
    ad_id: str
    day: date
    cost: int
    cv: float


@dataclass(frozen=True)
class AdState:
    status: str
    daily_budget: int


@dataclass(frozen=True)
class Proposal:
    rule_id: int
    platform: str
    account_id: str
    ad_id: str
    action: str
    before: str
    after: str
    reason: dict
    status: str
    idempotency_key: str
    auto: bool = False     # approve right after saving (never for a dry run)


def evaluate(rules: list[Rule], days: list[AdDay], state: dict[str, AdState], window_end: date) -> list[Proposal]:
    out = []
    for rule in rules:
        if not rule.enabled:
            continue
        start = window_end - timedelta(days=rule.window_days - 1)
        totals = defaultdict(lambda: [0, 0.0])
        for d in days:
            if start <= d.day <= window_end:
                totals[(d.platform, d.account_id, d.ad_id)][0] += d.cost
                totals[(d.platform, d.account_id, d.ad_id)][1] += d.cv
        for (platform, account_id, ad_id), (cost, cv) in sorted(totals.items()):
            if cost < rule.min_cost or cv < rule.min_cv:
                continue
            if rule.metric == "cpa" and not cv:
                continue  # CPA unknown: never act on it as if it were a number
            actual = {"cpa": round(cost / cv) if cv else None, "cost": cost, "cv": cv}[rule.metric]
            if not OPS[rule.op](actual, rule.threshold):
                continue
            before, after = _change(rule.action, state[ad_id])
            out.append(Proposal(
                rule.id, platform, account_id, ad_id, rule.action.type, before, after,
                {"metric": rule.metric, "actual": actual, "op": rule.op, "threshold": rule.threshold,
                 "window_days": rule.window_days, "window_end": window_end.isoformat()},
                "DRY_RUN" if rule.dry_run else "PROPOSED", f"{rule.id}:{platform}:{ad_id}:{window_end.isoformat()}",
                rule.auto and not rule.dry_run))
    return out


def _change(action: Pause | SetBudget, state: AdState) -> tuple[str, str]:
    """Before and after as absolute values: a retried command must land on the same result."""
    if isinstance(action, Pause):
        return state.status, "PAUSED"
    return str(state.daily_budget), str(round(state.daily_budget * (1 + action.change_pct / 100)))
