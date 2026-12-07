"""Pure split calculation. No database, no I/O, so it is easy to test.

Rules (documented for the README):
  * All amounts are integer kobo. Percentages are basis points
    (1000 bps = 10%), computed on the TOTAL being split and rounded DOWN.
  * Rules are processed by priority (1 first), then creation order.
  * A rule is funded in full or skipped (never partially paid), except a
    savings goal that is nearly full, which only receives what it can hold.
  * A rule is skipped if funds are insufficient or the daily
    disbursement budget would be exceeded.
  * Whatever is not allocated (rounding remainders, skipped rules, rules
    that add up to under 100%) is RETAINED for the user, so
    allocated + retained == total, always.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class RuleInput:
    id: str
    name: str
    kind: str                 # "beneficiary" or "savings"
    allocation_type: str      # "fixed" or "percentage"
    amount: int               # kobo, or basis points for percentage
    priority: int = 1
    order: int = 0            # tie-breaker, e.g. creation timestamp
    cap: int | None = None    # max this destination can still accept


@dataclass(frozen=True)
class Allocation:
    rule_id: str
    amount: int


@dataclass(frozen=True)
class Skipped:
    rule_id: str
    reason: str


@dataclass
class SplitPlan:
    total: int
    allocations: list[Allocation] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)
    retained: int = 0

    @property
    def allocated(self) -> int:
        return sum(item.amount for item in self.allocations)


def compute_split(
    total: int,
    rules: list[RuleInput],
    beneficiary_budget: int | None = None
) -> SplitPlan:
    if total < 0:
        raise ValueError("Total cannot be negative")

    plan = SplitPlan(total=total)
    remaining = total
    budget = beneficiary_budget

    for rule in sorted(rules, key=lambda r: (r.priority, r.order)):
        if rule.allocation_type == "fixed":
            desired = rule.amount
        elif rule.allocation_type == "percentage":
            desired = (total * rule.amount) // 10_000
        else:
            plan.skipped.append(Skipped(rule.id, "Unknown allocation type"))
            continue

        if rule.cap is not None:
            desired = min(desired, rule.cap)

        if desired <= 0:
            plan.skipped.append(
                Skipped(rule.id, f"{rule.name}: nothing to allocate")
            )
            continue

        if desired > remaining:
            plan.skipped.append(
                Skipped(rule.id, f"{rule.name}: insufficient funds")
            )
            continue

        if (
            rule.kind == "beneficiary"
            and budget is not None
            and desired > budget
        ):
            plan.skipped.append(
                Skipped(rule.id, f"{rule.name}: daily transfer limit reached")
            )
            continue

        plan.allocations.append(Allocation(rule.id, desired))
        remaining -= desired

        if rule.kind == "beneficiary" and budget is not None:
            budget -= desired

    plan.retained = remaining

    assert plan.allocated + plan.retained == total

    return plan
