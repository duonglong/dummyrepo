# Sales and POS Incentive Contests

Time-bound contests on top of the base incentive plans: a contest has dates, a scope, a measure,
milestones, prizes and a budget, and ranks employees on a leaderboard without changing anyone's
base plan.

## Scope

This stage holds the data structures: contest, milestone, prize, participant, excluded-sale entry
and award, plus two extensions of the main app (`contest_award_id` on the earning adjustment and
seven contest audit actions). Lifecycle, leaderboard refresh, awards and screens follow in later
tasks.

## Dependency

Depends on `sales_and_pos_commission_first_end_to_end_slice` (the main incentive app), which owns
credits, regions, attribution roles, adjustments and the audit trail. Contests only read its
credits and write approved recognition adjustments.
