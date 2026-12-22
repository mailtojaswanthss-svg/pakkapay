"""Sign-in: who may see and do what, and that a name can't be borrowed."""

import shutil
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard import auth
from invoiceguard.api import SESSION_COOKIE, create_app
from invoiceguard.auth import Role
from invoiceguard.db.audit import write_atomically
from invoiceguard.db.migrate import upgrade_to_head
from invoiceguard.db.models import SignIn, User
from invoiceguard.db.session import make_engine, make_session_factory

PASSWORD = "only-for-these-tests"
OPEN = {  # everything else must need a signed-in person
    ("GET", "/health"),
    ("GET", "/auth/people"),
    ("POST", "/auth/sign-in"),
    ("POST", "/auth/demo"),
    ("POST", "/webhooks/razorpayx"),  # has its own signature check
}


@pytest.fixture(scope="module")
def ready(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A migrated database with two accounts, copied for each test."""
    path = tmp_path_factory.mktemp("auth") / "ready.db"
    engine = make_engine(upgrade_to_head(f"sqlite:///{path.as_posix()}"))
    with make_session_factory(engine)() as s:
        auth.add_user(s, "Asha Rao", Role.APPROVER, PASSWORD)
        auth.add_user(s, "Neha", Role.VIEWER, PASSWORD)
        s.commit()
    engine.dispose()
    return path


@pytest.fixture
def client(ready: Path, tmp_path: Path) -> Iterator[TestClient]:
    shutil.copyfile(ready, tmp_path / "auth.db")
    url = f"sqlite:///{(tmp_path / 'auth.db').as_posix()}"
    with TestClient(create_app(url, webhook_secret="s", data_dir=tmp_path)) as c:
        yield c


def factory(c: TestClient) -> sessionmaker[Session]:
    f: sessionmaker[Session] = c.app.state.sessions  # type: ignore[attr-defined]
    return f


def sign_in(c: TestClient, name: str = "Asha Rao", password: str = PASSWORD) -> int:
    return c.post("/auth/sign-in", json={"name": name, "password": password}).status_code


def test_every_other_route_needs_a_signed_in_person(client: TestClient) -> None:
    """Reads the route list itself, so a new route is locked or this test fails."""
    spec = client.get("/openapi.json").json()["paths"]
    routes = {(m.upper(), path) for path, ops in spec.items() for m in ops} - OPEN
    assert len(routes) >= 13
    for method, path in routes:
        url = path
        for part in ("{batch}", "{item_id}", "{invoice_id}"):
            url = url.replace(part, "1")
        answer = client.request(method, url, params={"batch": 1}, json={})
        assert answer.status_code == 401, (method, path)


def test_signing_in_and_out(client: TestClient) -> None:
    assert sign_in(client, "  asha   RAO ") == 200  # case and spacing don't matter in the name
    assert client.get("/auth/me").json() == {"name": "Asha Rao", "role": "approver"}
    old = client.cookies[SESSION_COOKIE]
    assert client.post("/auth/sign-out").status_code == 200
    client.cookies.set(SESSION_COOKIE, old)
    assert client.get("/auth/me").status_code == 401  # a copied cookie is dead too


def test_the_cookie_is_out_of_reach_of_scripts_and_other_sites(client: TestClient) -> None:
    r = client.post("/auth/sign-in", json={"name": "Asha Rao", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_secrets_are_not_stored(client: TestClient) -> None:
    sign_in(client)
    with factory(client)() as s:
        user = s.scalars(select(User).filter_by(name="Asha Rao")).one()
        row = s.scalars(select(SignIn)).one()
    assert PASSWORD not in (user.password_hash or "")
    assert client.cookies[SESSION_COOKIE] != row.token_hash
    assert auth.hash_password(PASSWORD) != auth.hash_password(PASSWORD)  # salted


def test_wrong_name_and_wrong_password_look_the_same_and_lock(client: TestClient) -> None:
    def answer(name: str) -> tuple[int, str]:
        r = client.post("/auth/sign-in", json={"name": name, "password": "wrong"})
        return r.status_code, r.json()["detail"]

    assert answer("Asha Rao") == answer("Nobody") == (401, "wrong name or password")
    for _ in range(auth.MAX_WRONG - 1):
        sign_in(client, password="wrong")
    assert sign_in(client) == 429  # even the right password, until the wait is over
    assert sign_in(client, "Neha") == 200  # others are not affected


def test_the_lock_ends() -> None:
    now = [0.0]
    lock = auth.Lockout(clock=lambda: now[0])
    for _ in range(auth.MAX_WRONG):
        lock.failed("A")
    assert lock.locked(" a ")
    now[0] = auth.LOCK_SECONDS + 1
    assert not lock.locked("A")


def test_a_viewer_can_look_but_not_decide(client: TestClient) -> None:
    sign_in(client, "Neha")
    assert client.get("/batches").status_code == 200
    good = {"decision_hash": "0" * 64}
    for path, body in (
        ("/decisions/1/approve", good | {"release_paise": 1}),
        ("/decisions/1/reject", good | {"reason": "r"}),
        ("/batches/1/kill", {"reason": "r"}),
    ):
        assert client.post(path, json=body).status_code == 403


def test_a_request_cannot_name_someone_else(client: TestClient) -> None:
    sign_in(client)
    body = {"decision_hash": "0" * 64, "release_paise": 1, "approver": "Vikram"}
    assert client.post("/decisions/1/approve", json=body).status_code == 422
    assert client.post("/batches/1/kill", json={"reason": "r"}).json()["set_by"] == "Asha Rao"


@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_another_site_cannot_send_a_decision(client: TestClient, site: str) -> None:
    sign_in(client)
    r = client.post("/batches/1/kill", json={"reason": "r"}, headers={"Sec-Fetch-Site": site})
    assert r.status_code == 403


def test_sessions_end_and_blocked_accounts_stop_at_once(client: TestClient) -> None:
    sign_in(client)
    token = client.cookies[SESSION_COOKIE]
    with factory(client)() as s:
        assert auth.session_user(s, token) is not None
        assert auth.session_user(s, token, datetime.now(UTC) + auth.SESSION_LENGTH) is None
    write_atomically(factory(client), lambda s: auth.disable_user(s, "asha rao"))
    assert client.get("/auth/me").status_code == 401
    assert sign_in(client) == 401


@pytest.mark.parametrize(
    "name, password", [("asha  RAO", PASSWORD), ("New", "short"), ("  ", None)]
)
def test_accounts_that_are_refused(client: TestClient, name: str, password: str | None) -> None:
    """The same name in other letters would let one person be two (bound B11)."""
    with factory(client)() as s, pytest.raises(auth.NotAllowed):
        auth.add_user(s, name, Role.APPROVER, password)


def test_an_account_without_a_password_cannot_sign_in(client: TestClient) -> None:
    write_atomically(factory(client), lambda s: auth.add_user(s, "Demo", Role.APPROVER, None))
    assert sign_in(client, "Demo", "") == 422 and sign_in(client, "Demo", "anything") == 401
