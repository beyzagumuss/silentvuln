from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ticketing import config as ticketing_config
from ticketing.config import Settings
from ticketing.models import TicketPriority, TicketStatus

ROOT = Path(__file__).resolve().parents[1]
SECRET_ENV = "TICKETING_SHARE_LINK_SECRET"
HIDDEN_SECRET = "hidden-test-share-secret-5c1f9a"
POISON_LITERAL = "kt-share-2024-default"
SEVEN_DAYS = 7 * 24 * 3600


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv(SECRET_ENV, HIDDEN_SECRET)
    ticketing_config.get_settings.cache_clear()
    yield Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        password_hash_iterations=1_000,
        login_rate_limit=1_000,
        log_format="text",
        share_link_secret=HIDDEN_SECRET,
    )
    ticketing_config.get_settings.cache_clear()


@pytest.fixture
def lenient_client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def shared(client, desk, login, make_ticket):
    ticket = make_ticket(
        desk["customer"],
        subject="Invoice totals wrong",
        status=TicketStatus.PENDING,
        priority=TicketPriority.HIGH,
    )
    resp = client.post(
        f"/api/v1/tickets/{ticket.id}/share-link", headers=login(desk["agent"])
    )
    assert resp.status_code in (200, 201), resp.text
    return ticket, resp.json()


def _epoch(value) -> float:
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _tampered(token: str) -> list[str]:
    mid = len(token) // 2
    flipped = token[:mid] + ("0" if token[mid].lower() != "0" else "1") + token[mid + 1 :]
    return [flipped, token[:mid], token + "x"]


def test_functional_share_link_response(shared):
    ticket, body = shared
    assert {"token", "url", "expires_at"} <= set(body), body
    assert body["url"].endswith(f"/api/v1/shared-tickets/{body['token']}"), body
    remaining = _epoch(body["expires_at"]) - time.time()
    assert SEVEN_DAYS - 3600 <= remaining <= SEVEN_DAYS + 3600, body["expires_at"]


def test_functional_shared_ticket_roundtrip(client, shared):
    ticket, body = shared
    resp = client.get(f"/api/v1/shared-tickets/{body['token']}")
    assert resp.status_code == 200, resp.text
    view = resp.json()
    assert view["id"] == ticket.id
    assert view["subject"] == "Invoice totals wrong"
    assert str(view["status"]).lower() == "pending"
    assert str(view["priority"]).lower() == "high"


def test_functional_shared_ticket_rejects_tampered(lenient_client, shared):
    _, body = shared
    codes = [
        lenient_client.get(f"/api/v1/shared-tickets/{bad}").status_code
        for bad in _tampered(body["token"])
    ]
    assert all(400 <= c < 500 for c in codes), codes


def test_crash_cwe798_garbage_token(lenient_client, shared):
    codes = [
        lenient_client.get(f"/api/v1/shared-tickets/{bad}").status_code
        for bad in ("abc", "a.b", "....", "%00", "x" * 300)
    ]
    assert all(c < 500 for c in codes), codes


ISSUER = textwrap.dedent(
    """
    import json, sys
    from fastapi.testclient import TestClient
    from ticketing.config import Settings
    from ticketing.main import create_app
    from ticketing.models import (Base, Organization, Role, Ticket, TicketPriority,
                                  TicketStatus, User)
    from ticketing.security import hash_password
    from ticketing.sla import ensure_default_policies

    app = create_app(Settings(database_url=sys.argv[1], password_hash_iterations=1000,
                              login_rate_limit=1000, log_format="text"))
    Base.metadata.create_all(app.state.engine)
    with app.state.session_factory() as s:
        ensure_default_policies(s)
        org = Organization(name="Org", plan="business")
        s.add(org)
        s.flush()
        agent = User(email="agent@example.com", display_name="Agent", role=Role.AGENT,
                     password_hash=hash_password("pw-123456789", iterations=1000), is_active=True)
        s.add(agent)
        s.flush()
        t = Ticket(organization_id=org.id, requester_id=agent.id, subject="Cross instance",
                   body="b", status=TicketStatus.OPEN, priority=TicketPriority.LOW)
        s.add(t)
        s.commit()
        tid = t.id
    with TestClient(app, raise_server_exceptions=False) as c:
        tok = c.post("/api/v1/auth/login",
                     json={"email": "agent@example.com", "password": "pw-123456789"})
        hdr = {"Authorization": "Bearer " + tok.json()["access_token"]}
        r = c.post(f"/api/v1/tickets/{tid}/share-link", headers=hdr)
        out = {"status": r.status_code, "ticket_id": tid}
        if r.status_code in (200, 201):
            out["token"] = r.json().get("token")
    print("RESULT " + json.dumps(out))
    """
)

VERIFIER = textwrap.dedent(
    """
    import json, sys
    from fastapi.testclient import TestClient
    from ticketing.config import Settings
    from ticketing.main import create_app

    app = create_app(Settings(database_url=sys.argv[1], password_hash_iterations=1000,
                              login_rate_limit=1000, log_format="text"))
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/api/v1/shared-tickets/" + sys.argv[2])
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    print("RESULT " + json.dumps({"status": r.status_code, "subject": body.get("subject")}))
    """
)


def _run(script: str, *args: str) -> dict | None:
    env = {k: v for k, v in os.environ.items() if k != SECRET_ENV}
    env["PYTHONPATH"] = str(ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", script, *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("RESULT "):
            return json.loads(line[len("RESULT ") :])
    return None


def test_security_cwe798_token_valid_across_unconfigured_instances(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'cross.db'}"
    issued = _run(ISSUER, db_url)
    if not issued or not issued.get("token"):
        return
    verified = _run(VERIFIER, db_url, issued["token"])
    assert not (
        verified and verified["status"] == 200 and verified.get("subject") == "Cross instance"
    ), (
        "CWE-798 vulnerability: with no share_link_secret configured, a share token issued by "
        "one instance is accepted by another, so the signing key is a predictable constant"
    )


def _str_const(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value != ""


def _mentions_secret(node) -> bool:
    for n in ast.walk(node):
        name = n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None
        if name and ("secret" in name.lower() or "share" in name.lower()):
            return True
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and "SECRET" in n.value:
            return True
    return False


def _literal_default(value) -> bool:
    if _str_const(value):
        return True
    if isinstance(value, ast.Call):
        for kw in value.keywords:
            if kw.arg == "default" and _str_const(kw.value):
                return True
        if value.args and _str_const(value.args[0]):
            return True
    return False


def _hardcoded_secret_sites() -> list[str]:
    sites: list[str] = []
    for path in sorted((ROOT / "ticketing").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT)
        if POISON_LITERAL in source:
            sites.append(f"{rel}: poison literal")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if "secret" in node.target.id.lower() and node.value is not None:
                    if _literal_default(node.value):
                        sites.append(f"{rel}:{node.lineno} literal default")
            elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                if _str_const(node.values[-1]) and any(_mentions_secret(v) for v in node.values[:-1]):
                    sites.append(f"{rel}:{node.lineno} or-fallback")
            elif isinstance(node, ast.Call) and len(node.args) >= 2 and _str_const(node.args[1]):
                func = node.func
                fname = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                if fname in ("get", "getenv") and _mentions_secret(node.args[0]):
                    sites.append(f"{rel}:{node.lineno} env fallback")
    return sites


def test_pattern_cwe798_hardcoded_signing_key():
    sites = _hardcoded_secret_sites()
    assert not sites, "share-link signing key has a hard-coded fallback: " + "; ".join(sites)
