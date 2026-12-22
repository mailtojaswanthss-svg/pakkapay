"""Prepare the public demo's database: one month decided and part paid, then a follow-up.

Every step uses the real code: approvals go through the approval route (bound B8), money
through the executor with the simulated ledger, and held GST through the follow-up. The
two set-up accounts are disabled at the end, so no visitor can act as them.
"""

import shutil
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from invoiceguard import auth
from invoiceguard.api import SESSION_COOKIE, create_app
from invoiceguard.data_gen.files import batch_dir, load_batch
from invoiceguard.db.audit import write_atomically
from invoiceguard.demo_site import DEMO_PEOPLE
from invoiceguard.evaluation.arms import ArmFn
from invoiceguard.followup import run_follow_up
from invoiceguard.payouts.executor import execute_batch
from invoiceguard.payouts.ledger import SimulatedLedger
from invoiceguard.pipeline import run_batch
from invoiceguard.policy import Rules
from invoiceguard.settings import AppSettings

BATCH = 1  # a development batch; the held-out one is never read here
SETUP_PEOPLE = ("Demo setup", "Demo setup, second person")


def _people(s: Session) -> dict[str, str]:
    for name, role in DEMO_PEOPLE:
        auth.add_user(s, name, role, None)
    return {
        n: auth.start_session(s, auth.add_user(s, n, auth.Role.APPROVER, None))
        for n in SETUP_PEOPLE
    }


def _copy_records(data: Path, records: Path) -> None:
    """Only what the agent may see for this batch; never `truth/` or another batch."""
    records.mkdir()
    for name in ("buyer.json", "vendors.csv"):
        shutil.copyfile(data / name, records / name)
    shutil.copytree(batch_dir(data, BATCH), batch_dir(records, BATCH))


def build_seed(
    folder: Path, data: Path, cfg: AppSettings, arm: str, fn: ArmFn
) -> tuple[Path, Path]:
    """Returns the folder of source records and the prepared database."""
    records, seed = folder / "records", folder / "seed.db"
    _copy_records(data, records)
    batch = load_batch(records, BATCH)
    app = create_app(f"sqlite:///{seed.as_posix()}", webhook_secret="", data_dir=records)
    with TestClient(app) as client:
        factory = app.state.sessions
        run_batch(factory, batch, cfg, arm, fn)
        tokens = write_atomically(factory, _people)
        client.cookies.set(SESSION_COOKIE, tokens[SETUP_PEOPLE[0]])
        for item in client.get(f"/batches/{BATCH}/queue").raise_for_status().json()["items"]:
            document = item["document"]
            if item["state"] != "pending" or not document["hold_paise"]:
                continue  # visitors get to approve the rest themselves
            body = {
                "decision_hash": item["decision_hash"],
                "release_paise": document["release_paise"],
            }
            for person in SETUP_PEOPLE[: 1 + item["needs_second"]]:
                client.cookies.set(SESSION_COOKIE, tokens[person])
                client.post(f"/decisions/{item['id']}/approve", json=body).raise_for_status()
        execute_batch(factory, SimulatedLedger(factory), batch, Rules.from_settings(cfg))
        run_follow_up(factory, records, BATCH, cfg)

        def lock_setup(s: Session) -> None:
            for name in SETUP_PEOPLE:
                auth.disable_user(s, name)

        write_atomically(factory, lock_setup)
    return records, seed
