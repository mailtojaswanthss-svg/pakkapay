"""Deterministic matcher: purchase register vs GSTR-2B (PLAN.md, Part 4.3)."""

from invoiceguard.matcher.match import match_batch
from invoiceguard.matcher.models import BatchMatch, Candidate, MatchResult, Reason

__all__ = ["BatchMatch", "Candidate", "MatchResult", "Reason", "match_batch"]
