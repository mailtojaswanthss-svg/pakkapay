"""Run the exact rules on one invoice (PLAN_v1.md, Part E3)."""

import datetime as dt

from invoiceguard.config import load_rate_table, load_settings, load_state_codes
from invoiceguard.rules.checks import WEEK3_CHECKS
from invoiceguard.rules.types import Finding, RuleContext, RuleInvoice

SEVERITY_ORDER = {"error": 0, "warn": 1, "info": 2}


def run_rules(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    findings = [f for check in WEEK3_CHECKS for f in check(inv, ctx)]
    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f.severity], f.code))


def default_context(as_of_date: dt.date, b2c: bool = False) -> RuleContext:
    """A context built from the project config files."""
    return RuleContext(
        rates=load_rate_table(),
        settings=load_settings().rules,
        state_codes=load_state_codes(),
        as_of_date=as_of_date,
        b2c=b2c,
    )
