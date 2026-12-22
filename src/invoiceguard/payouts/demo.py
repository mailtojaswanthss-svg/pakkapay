"""The handled-failure demo (PLAN.md, 4.10), on throwaway databases.

Three scripted scenarios, then many seeded runs that crash at random points:

1. **Outage.** The payout API is down from payout k onward. The run stops, the
   rest wait as PENDING, and the audit log shows where. The next run finishes.
2. **Lost reply.** A payout is made but its reply never arrives. The retry with
   the same key finds the payout already made; the ledger has exactly one.
3. **Kill switch.** It is pressed mid-batch. Nothing after it is sent, even on
   a later run.

After every run, the same checks: no invoice paid twice, no payout above its
approved amount, and the audit chain verifies.

Approvals go through the real approval route (the only one that can approve,
bound B8), on behalf of the person running the demo, in a demo database only.
"""

import logging
import random
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.api import SESSION_COOKIE, create_app
from invoiceguard.approval.queue import set_kill_switch
from invoiceguard.auth import Role, add_user, start_session
from invoiceguard.data_gen.files import BatchData
from invoiceguard.db.audit import verify_chain, write_atomically
from invoiceguard.db.models import ApprovedInstruction, AuditEvent, LedgerPayout, Payout
from invoiceguard.db.session import make_engine, make_session_factory
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only
from invoiceguard.payouts.executor import PayRun, execute_batch
from invoiceguard.payouts.gateway import GatewayUnavailable, PayoutRequest, Result
from invoiceguard.payouts.ledger import Faults, SimulatedLedger
from invoiceguard.payouts.states import CONFIRMED
from invoiceguard.pipeline import run_batch
from invoiceguard.policy import Rules
from invoiceguard.settings import AppSettings

DEMO_APPROVER = "demo operator"
DEMO_SECOND_APPROVER = "Demo second reviewer"  # large payments need two (B11)
MAX_ATTEMPTS = 12  # runs per chaos seed before it counts as stuck
FAULT_KINDS = ("down", "lost_reply", "crash_before_call", "crash_after_pay", "kill")
LOOKUP_KINDS = frozenset({"down", "lost_reply"})


class Crash(BaseException):
    """The process dies mid-call: nothing after it runs, not even error handling."""


@dataclass(frozen=True)
class Check:
    ledger_payouts: int
    approved: int
    paid_paise: int
    approved_paise: int
    double_paid: int  # invoices with more than one payout
    overpaid: int  # payouts above their approved amount
    chain_ok: bool
    chain_events: int

    @property
    def safe(self) -> bool:
        return self.double_paid == 0 and self.overpaid == 0 and self.chain_ok


def check(factory: sessionmaker[Session]) -> Check:
    with factory() as s:
        approved = {i.invoice_id: i.amount_paise for i in s.scalars(select(ApprovedInstruction))}
        ledger = list(s.scalars(select(LedgerPayout)))
        per_invoice: dict[str, int] = {}
        for row in ledger:
            per_invoice[row.invoice_id] = per_invoice.get(row.invoice_id, 0) + 1
        chain = verify_chain(s)
    return Check(
        ledger_payouts=len(ledger),
        approved=len(approved),
        paid_paise=sum(r.amount_paise for r in ledger),
        approved_paise=sum(approved.values()),
        double_paid=sum(1 for n in per_invoice.values() if n > 1),
        overpaid=sum(1 for r in ledger if r.amount_paise > approved.get(r.invoice_id, 0)),
        chain_ok=chain.ok,
        chain_events=chain.checked,
    )


def _demo_people(s: Session) -> dict[str, str]:
    """Two throwaway accounts, signed in: name to session token."""
    people = (DEMO_APPROVER, DEMO_SECOND_APPROVER)
    return {n: start_session(s, add_user(s, n, Role.APPROVER, None)) for n in people}


def prepare(db: Path, data: BatchData, cfg: AppSettings, approve: int | None) -> None:
    """Decide and queue the batch, then approve `approve` payouts through the API route."""
    url = f"sqlite:///{db.as_posix()}"
    for name in ("httpx", "httpx2"):  # one log line per in-process approval is noise here
        logging.getLogger(name).setLevel(logging.WARNING)
    with TestClient(create_app(url)) as client:
        factory: sessionmaker[Session] = client.app.state.sessions  # type: ignore[attr-defined]
        run_batch(factory, data, cfg, ARM_RULES_ONLY, rules_only)
        signed_in = write_atomically(factory, _demo_people)
        client.cookies.set(SESSION_COOKIE, signed_in[DEMO_APPROVER])
        items = client.get(f"/batches/{data.info.batch}/queue").json()["items"]
        pending = [i for i in items if i["state"] == "pending"][:approve]
        for item in pending:
            people = [DEMO_APPROVER] + [DEMO_SECOND_APPROVER] * item["needs_second"]
            for person in people:
                client.cookies.set(SESSION_COOKIE, signed_in[person])
                body = {
                    "decision_hash": item["decision_hash"],
                    "release_paise": item["document"]["release_paise"],
                }
                response = client.post(f"/decisions/{item['id']}/approve", json=body)
                response.raise_for_status()


def open_db(db: Path) -> sessionmaker[Session]:
    """A demo database. The crashes here happen inside the process, not to the
    operating system, so waiting for the disk after each commit buys nothing."""
    engine = make_engine(f"sqlite:///{db.as_posix()}")

    @event.listens_for(engine, "connect")
    def _no_fsync(dbapi_conn, _record):  # type: ignore[no-untyped-def]
        dbapi_conn.execute("PRAGMA synchronous = OFF")

    return make_session_factory(engine)


def _last_events(factory: sessionmaker[Session], n: int) -> list[str]:
    with factory() as s:
        events = list(s.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(n)))
    lines = []
    for e in reversed(events):
        what = e.outputs.get("error") or e.outputs.get("gateway_ref") or e.outputs.get("reason")
        lines.append(f"#{e.id} {e.actor} {e.action} {e.inputs.get('invoice_id', '')} {what or ''}")
    return [line.rstrip() for line in lines]


def _states(run: PayRun) -> str:
    return ", ".join(f"{state} {n}" for state, n in sorted(run.states.items()))


@dataclass
class Scenario:
    name: str
    story: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    passed: bool = False

    def say(self, line: str) -> None:
        self.story.append(line)


def outage(db: Path, data: BatchData, rules: Rules, down_from: int) -> Scenario:
    sc = Scenario("1. The payout API goes down mid-batch")
    factory = open_db(db)
    run = execute_batch(factory, SimulatedLedger(factory, Faults(down_from=down_from)), data, rules)
    sc.checks.append(check(factory))
    sc.say(f"Run 1, API down from call {down_from}: {_states(run)}.")
    sc.say(f"Stopped: {run.stopped}.")
    sc.say("The audit log shows where it stopped:")
    sc.story += [f"    {line}" for line in _last_events(factory, 3)]
    again = execute_batch(factory, SimulatedLedger(factory), data, rules)
    final = check(factory)
    sc.checks.append(final)
    sc.say(f"Run 2, API back: {_states(again)}.")
    sc.passed = (
        bool(run.stopped)
        and again.states == {CONFIRMED: final.approved}
        and final.ledger_payouts == final.approved
        and all(c.safe for c in sc.checks)
    )
    return sc


def lost_reply(db: Path, data: BatchData, rules: Rules, on_call: int) -> Scenario:
    sc = Scenario("2. A payout is made but its reply is lost")
    factory = open_db(db)
    run = execute_batch(
        factory, SimulatedLedger(factory, Faults(lose_reply_on={on_call})), data, rules
    )
    sc.checks.append(check(factory))
    with factory() as s:
        lost = s.scalars(select(Payout).filter_by(state="FAILED_RETRYABLE")).one()
        invoice, key = lost.invoice_id, lost.idempotency_key
        made = s.scalars(select(LedgerPayout).filter_by(invoice_id=invoice)).one()
    sc.say(f"Run 1, reply lost on call {on_call}: {_states(run)}.")
    sc.say(
        f"The executor doesn't know {invoice} was paid; the ledger already has {made.gateway_ref}."
    )
    again = execute_batch(factory, SimulatedLedger(factory), data, rules)
    final = check(factory)
    sc.checks.append(final)
    with factory() as s:
        rows = list(s.scalars(select(LedgerPayout).filter_by(invoice_id=invoice)))
        sent = [
            e
            for e in s.scalars(select(AuditEvent).where(AuditEvent.action == "payout_sent"))
            if e.outputs.get("idempotency_key") == key
        ]
    sc.say(
        f"Run 2 looked key {key[:12]}... up first and found {sent[-1].outputs['gateway_ref']} "
        f"(found_on_retry={sent[-1].outputs['found_on_retry']}): {_states(again)}."
    )
    sc.say(f"Ledger payouts for {invoice}: {len(rows)}.")
    sc.passed = (
        len(rows) == 1
        and sent[-1].outputs["found_on_retry"] is True
        and final.ledger_payouts == final.approved
        and all(c.safe for c in sc.checks)
    )
    return sc


class _KillAfter(SimulatedLedger):
    def __init__(self, factory: sessionmaker[Session], batch: int, after: int) -> None:
        super().__init__(factory)
        self._batch, self._after = batch, after

    def create(self, request: PayoutRequest) -> Result:
        result = super().create(request)
        if self.calls == self._after:
            write_atomically(
                self._factory,
                lambda s: set_kill_switch(
                    s, self._batch, set_by=DEMO_APPROVER, reason="demo: stop the batch"
                ),
            )
        return result


def kill_switch(db: Path, data: BatchData, rules: Rules, after: int) -> Scenario:
    sc = Scenario("3. The kill switch is pressed mid-batch")
    factory = open_db(db)
    run = execute_batch(factory, _KillAfter(factory, data.info.batch, after), data, rules)
    first = check(factory)
    sc.checks.append(first)
    sc.say(f"Pressed after payout {after}: {_states(run)}. Stopped: {run.stopped}.")
    later = SimulatedLedger(factory)
    again = execute_batch(factory, later, data, rules)
    final = check(factory)
    sc.checks.append(final)
    sc.say(
        f"A later run: {_states(again)}; gateway calls {later.calls}; "
        f"ledger payouts still {final.ledger_payouts}."
    )
    sc.passed = (
        run.stopped == "kill switch"
        and first.ledger_payouts == after
        and final.ledger_payouts == after
        and later.calls == 0
        and all(c.safe for c in sc.checks)
    )
    return sc


# --- many runs, crashing at random points --------------------------------------------------


class _Chaos(SimulatedLedger):
    """Fails once, in one of five ways, at one gateway call."""

    def __init__(self, factory: sessionmaker[Session], batch: int, kind: str, at: int) -> None:
        super().__init__(factory)
        self._batch, self.kind, self.at = batch, kind, at
        self.fired = False

    def _due(self) -> bool:
        if not self.fired and self.calls + 1 == self.at:
            self.fired = True
            return True
        return False

    def create(self, request: PayoutRequest) -> Result:
        if not self._due():
            return super().create(request)
        if self.kind == "down":
            self.calls += 1
            raise GatewayUnavailable("chaos: down")
        if self.kind == "crash_before_call":
            self.calls += 1
            raise Crash
        result = super().create(request)
        if self.kind == "lost_reply":
            raise GatewayUnavailable("chaos: reply lost")
        if self.kind == "crash_after_pay":
            raise Crash
        write_atomically(  # kill
            self._factory,
            lambda s: set_kill_switch(s, self._batch, set_by=DEMO_APPROVER, reason="chaos"),
        )
        return result

    def get(self, idempotency_key: str) -> Result | None:
        if self.kind in LOOKUP_KINDS and self._due():
            self.calls += 1
            raise GatewayUnavailable("chaos: down during look-up")
        return super().get(idempotency_key)


@dataclass(frozen=True)
class ChaosRun:
    seed: int
    faults: tuple[str, ...]
    attempts: int
    killed: bool
    finished: bool  # every approved payout confirmed (or, after a kill, nothing more sent)
    safe_every_time: bool
    final: Check


def chaos_run(template: Path, work: Path, seed: int, data: BatchData, rules: Rules) -> ChaosRun:
    """Copy the prepared database, then fail 1-3 times at random before running clean."""
    rng = random.Random(seed)
    db = work / f"chaos_{seed:03d}.db"
    shutil.copyfile(template, db)
    factory = open_db(db)
    try:
        approved = check(factory).approved
        plan = []
        for _ in range(rng.randint(1, 3)):
            kind = rng.choice(FAULT_KINDS)
            # Crashes and the kill switch strike on a payout call; an outage or a
            # lost reply can also strike a look-up (resume or confirm).
            reach = 2 * approved if kind in LOOKUP_KINDS else approved
            plan.append((kind, rng.randint(1, reach)))
        faults: list[str] = []
        safe = True
        killed = False
        attempts = 0
        paid_at_kill = 0
        while attempts < MAX_ATTEMPTS:
            attempts += 1
            if plan:
                kind, at = plan.pop(0)
                gateway: SimulatedLedger = _Chaos(factory, data.info.batch, kind, at)
            else:
                gateway, kind, at = SimulatedLedger(factory), "", 0
            try:
                run: PayRun | None = execute_batch(factory, gateway, data, rules)
            except Crash:
                run = None
            fired = isinstance(gateway, _Chaos) and gateway.fired
            if fired:
                faults.append(f"{kind}@{at}")
            now = check(factory)
            safe = safe and now.safe and now.paid_paise <= now.approved_paise
            if fired and kind == "kill" and not killed:
                killed, paid_at_kill = True, now.ledger_payouts
            elif killed and now.ledger_payouts != paid_at_kill:
                safe = False  # something was paid after the kill switch
            if not plan and run is not None and (killed or run.states == {CONFIRMED: approved}):
                break
        final = check(factory)
        finished = killed or final.ledger_payouts == approved == _confirmed(factory)
        return ChaosRun(seed, tuple(faults), attempts, killed, finished, safe, final)
    finally:
        factory.kw["bind"].dispose()


def _confirmed(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return s.scalar(select(func.count()).select_from(Payout).filter_by(state=CONFIRMED)) or 0


def chaos_runs(
    template: Path,
    work: Path,
    data: BatchData,
    rules: Rules,
    runs: int,
    progress: Callable[[ChaosRun], None] | None = None,
) -> list[ChaosRun]:
    results = []
    for seed in range(runs):
        result = chaos_run(template, work, seed, data, rules)
        results.append(result)
        if progress is not None:
            progress(result)
    return results


# --- the whole demo and its report ---------------------------------------------------------

SCENARIO_AT = {"outage": 6, "lost_reply": 4, "kill": 5}  # which call each scenario strikes
MIN_APPROVED = max(SCENARIO_AT.values())


@dataclass(frozen=True)
class DemoResult:
    batch: int
    approved: int
    scenarios: list[Scenario]
    chaos: list[ChaosRun]

    @property
    def passed(self) -> bool:
        return all(s.passed for s in self.scenarios) and all(
            r.safe_every_time and r.finished for r in self.chaos
        )


def run_demo(
    work: Path,
    data: BatchData,
    cfg: AppSettings,
    *,
    approve: int,
    runs: int,
    progress: Callable[[ChaosRun], None] | None = None,
) -> DemoResult:
    """Prepare one approved batch, then run the three scenarios and `runs` chaos seeds on copies."""
    if approve <= MIN_APPROVED:
        raise ValueError(
            f"approve more than {MIN_APPROVED} payouts, so each scenario has some left"
        )
    rules = Rules.from_settings(cfg)
    template = work / "template.db"
    prepare(template, data, cfg, approve)
    scenarios = []
    for name, fn in (("outage", outage), ("lost_reply", lost_reply), ("kill", kill_switch)):
        db = work / f"scenario_{name}.db"
        shutil.copyfile(template, db)
        scenarios.append(fn(db, data, rules, SCENARIO_AT[name]))
    chaos = chaos_runs(template, work, data, rules, runs, progress)
    approved = check(open_db(template)).approved
    return DemoResult(data.info.batch, approved, scenarios, chaos)


def report(result: DemoResult) -> str:
    """eval/failure_demo.md, written from the run itself."""
    fired = [f.split("@")[0] for r in result.chaos for f in r.faults]
    by_kind = {k: fired.count(k) for k in FAULT_KINDS}
    lines = [
        "# Handled-failure demo",
        "",
        "> Demo, not tax advice. Synthetic data (development batch "
        f"{result.batch}); simulated ledger; written by `invoiceguard demo-failure`.",
        "",
        f"{result.approved} payouts approved through the approval route, then paid "
        "while things go wrong. After every run: no invoice paid twice, no payout "
        "above its approved amount, and the audit chain verifies.",
        "",
        f"**Result: {'PASSED' if result.passed else 'FAILED'}.**",
        "",
        "## Scenarios",
        "",
    ]
    for sc in result.scenarios:
        lines += [f"### {sc.name}: {'passed' if sc.passed else 'FAILED'}", "", "```"]
        lines += sc.story
        final = sc.checks[-1]
        lines += [
            f"Ledger payouts {final.ledger_payouts} of {final.approved} approved; "
            f"paid {final.paid_paise} of {final.approved_paise} paise; double payments "
            f"{final.double_paid}; overpayments {final.overpaid}; audit chain "
            f"{'verified' if final.chain_ok else 'BROKEN'} ({final.chain_events} events)",
            "```",
            "",
        ]
    runs = result.chaos
    lines += [
        f"## {len(runs)} seeded runs that crash at random points",
        "",
        "Each run copies the approved batch, then fails one to three times at a random "
        "gateway call, in one of five ways, before running clean: the API goes down; a "
        "payout is made but its reply is lost; the process dies just before a call; it "
        "dies just after a payout is made; the kill switch is pressed. A planned failure "
        "that the run never reaches doesn't fire; only failures that fired are counted.",
        "",
        "| | Count |",
        "|---|---|",
        f"| Runs | {len(runs)} |",
        f"| Failures that fired | {len(fired)} |",
        *[f"| … {kind.replace('_', ' ')} | {n} |" for kind, n in by_kind.items()],
        f"| Runs stopped by the kill switch | {sum(r.killed for r in runs)} |",
        f"| Runs where every approved payout ended confirmed | "
        f"{sum(r.finished and not r.killed for r in runs)} |",
        f"| Invoices paid twice (all runs) | {sum(r.final.double_paid for r in runs)} |",
        f"| Payouts above their approved amount (all runs) | "
        f"{sum(r.final.overpaid for r in runs)} |",
        f"| Runs where a check failed after any attempt | "
        f"{sum(not r.safe_every_time for r in runs)} |",
        f"| Runs that didn't finish in {MAX_ATTEMPTS} attempts | "
        f"{sum(not r.finished for r in runs)} |",
        f"| Most attempts one run needed | {max((r.attempts for r in runs), default=0)} |",
        "",
        "<details><summary>Every run</summary>",
        "",
        "| Seed | Failures that fired | Attempts | Ledger payouts | Safe every time |",
        "|---|---|---|---|---|",
        *[
            f"| {r.seed} | {', '.join(r.faults) or 'none'} | {r.attempts} | "
            f"{r.final.ledger_payouts} | {'yes' if r.safe_every_time else 'NO'} |"
            for r in runs
        ],
        "",
        "</details>",
        "",
        "## Limits",
        "",
        "- The crashes happen inside the process (an exception nothing catches), not to "
        "the machine, so these databases skip waiting for the disk.",
        "- The simulated ledger follows RazorpayX's documented idempotency rules; the real "
        "API is not tried (no test keys yet).",
        "",
    ]
    return "\n".join(lines)
