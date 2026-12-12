"""The policy: what may happen to an invoice's money (PLAN.md, Part 4.6)."""

from invoiceguard.policy.actions import Decision, decide, paid_so_far

__all__ = ["Decision", "decide", "paid_so_far"]
