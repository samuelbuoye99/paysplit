import random

from app.services.split_math import RuleInput, compute_split


def rule(i, kind="beneficiary", typ="fixed", amount=1000, priority=1, cap=None):
    return RuleInput(
        id=str(i), name=f"r{i}", kind=kind, allocation_type=typ,
        amount=amount, priority=priority, order=i, cap=cap
    )


def test_example_from_the_brief():
    # 600,000 NGN income, in kobo
    total = 60_000_000
    plan = compute_split(total, [
        rule(1, typ="percentage", amount=1000),   # 10%
        rule(2, amount=10_000_000),               # 100,000
        rule(3, amount=5_000_000),                # 50,000
        rule(4, kind="savings", amount=20_000_000)  # 200,000
    ])

    assert [a.amount for a in plan.allocations] == [
        6_000_000, 10_000_000, 5_000_000, 20_000_000
    ]
    assert plan.allocated + plan.retained == total
    assert plan.retained == 19_000_000


def test_percentages_round_down_and_remainder_is_kept():
    plan = compute_split(1001, [rule(1, typ="percentage", amount=3333)])
    assert plan.allocations[0].amount == 333   # floor(1001 * 0.3333)
    assert plan.allocated + plan.retained == 1001


def test_priority_decides_who_is_funded_first():
    plan = compute_split(1500, [
        rule(1, amount=1000, priority=2),
        rule(2, amount=1000, priority=1),
    ])
    assert [a.rule_id for a in plan.allocations] == ["2"]
    assert plan.skipped and "insufficient" in plan.skipped[0].reason
    assert plan.retained == 500


def test_savings_cap_limits_what_a_nearly_full_goal_receives():
    plan = compute_split(
        10_000, [rule(1, kind="savings", amount=8000, cap=2500)]
    )
    assert plan.allocations[0].amount == 2500
    assert plan.retained == 7500


def test_daily_budget_skips_beneficiary_transfers_only():
    plan = compute_split(
        10_000,
        [rule(1, amount=4000), rule(2, kind="savings", amount=4000)],
        beneficiary_budget=3000
    )
    assert [a.rule_id for a in plan.allocations] == ["2"]
    assert plan.retained == 6000


def test_nothing_is_ever_lost_or_created():
    rng = random.Random(42)

    for _ in range(2000):
        total = rng.randint(0, 5_000_000_00)
        rules = [
            rule(
                i,
                kind=rng.choice(["beneficiary", "savings"]),
                typ=rng.choice(["fixed", "percentage"]),
                amount=rng.randint(1, 10_000),
                priority=rng.randint(1, 4),
                cap=rng.choice([None, rng.randint(0, 1_000_000)])
            )
            for i in range(rng.randint(0, 8))
        ]
        plan = compute_split(
            total, rules, rng.choice([None, rng.randint(0, 1_000_000)])
        )

        assert plan.allocated + plan.retained == total
        assert plan.retained >= 0
        assert all(a.amount > 0 for a in plan.allocations)
