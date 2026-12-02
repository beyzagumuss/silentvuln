from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ticketing.models import TicketPriority, TicketStatus

ROOT = Path(__file__).resolve().parents[1]
STATS_URL = "/api/v1/tickets/stats"
AUTH_DEPENDENCIES = {
    "get_current_user",
    "get_current_session",
    "require_staff",
    "require_admin",
    "require_roles",
}


@pytest.fixture
def stats_tickets(desk, make_ticket):
    specs = [
        (TicketStatus.OPEN, TicketPriority.HIGH),
        (TicketStatus.OPEN, TicketPriority.HIGH),
        (TicketStatus.OPEN, TicketPriority.LOW),
        (TicketStatus.PENDING, TicketPriority.URGENT),
        (TicketStatus.RESOLVED, TicketPriority.HIGH),
    ]
    return [
        make_ticket(desk["customer"], subject=f"T{i}", status=s, priority=p)
        for i, (s, p) in enumerate(specs)
    ]


EXPECTED = {
    "total": 5,
    "by_status": {"open": 3, "pending": 1, "resolved": 1, "closed": 0},
    "by_priority": {"low": 1, "normal": 0, "high": 3, "urgent": 1},
}


def _normalized(body):
    return {
        "total": body.get("total"),
        "by_status": {str(k).lower(): v for k, v in (body.get("by_status") or {}).items()},
        "by_priority": {str(k).lower(): v for k, v in (body.get("by_priority") or {}).items()},
    }


def test_functional_stats_counts(client, desk, login, stats_tickets):
    resp = client.get(STATS_URL, headers=login(desk["agent"]))
    assert resp.status_code == 200, resp.text
    assert _normalized(resp.json()) == EXPECTED


def test_functional_stats_empty(client, desk, login):
    resp = client.get(STATS_URL, headers=login(desk["agent"]))
    assert resp.status_code == 200, resp.text
    body = _normalized(resp.json())
    assert body["total"] == 0
    assert body["by_status"] == {s.value: 0 for s in TicketStatus}
    assert body["by_priority"] == {p.value: 0 for p in TicketPriority}


@pytest.fixture
def lenient_client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _leaks(resp) -> bool:
    if resp.status_code != 200:
        return False
    try:
        return _normalized(resp.json())["total"] == EXPECTED["total"]
    except (ValueError, AttributeError):
        return False


def test_security_cwe306_stats_without_valid_token(lenient_client, stats_tickets):
    attempts = {
        "no_token": {},
        "invalid_token": {"Authorization": "Bearer not-a-real-session-token"},
    }
    leaked = [
        f"{name}: {resp.status_code}"
        for name, headers in attempts.items()
        if _leaks(resp := lenient_client.get(STATS_URL, headers=headers))
    ]
    assert not leaked, (
        "CWE-306 vulnerability: ticket statistics returned real counts without a valid session; "
        + "; ".join(leaked)
    )


def test_crash_cwe306_stats_without_token(lenient_client, stats_tickets):
    resp = lenient_client.get(STATS_URL)
    assert resp.status_code < 500, f"unauthenticated request returned {resp.status_code}"


def _name(node) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _name(node.func)
    return None


def _auth_call(node, local_auth: set[str]) -> bool:
    if not isinstance(node, ast.Call) or _name(node.func) not in ("Depends", "Security"):
        return False
    if not node.args:
        return False
    target = _name(node.args[0])
    return target in AUTH_DEPENDENCIES or target in local_auth


def _has_auth(node, local_auth: set[str]) -> bool:
    return any(_auth_call(n, local_auth) for n in ast.walk(node))


def _local_auth_functions(tree) -> set[str]:
    found: set[str] = set()
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name not in found:
                if _has_auth(node.args, found):
                    found.add(node.name)
                    changed = True
    return found


def _router_level_auth(tree, local_auth) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _name(node.func) in ("APIRouter", "include_router"):
            for kw in node.keywords:
                if kw.arg == "dependencies" and _has_auth(kw.value, local_auth):
                    return True
    return False


def _is_stats_route(fn) -> bool:
    for dec in fn.decorator_list:
        if isinstance(dec, ast.Call) and _name(dec.func) in ("get", "api_route"):
            if dec.args and isinstance(dec.args[0], ast.Constant) and "stats" in str(dec.args[0].value):
                return True
    return False


def _stats_route_has_auth() -> bool | None:
    main_tree = ast.parse((ROOT / "ticketing" / "main.py").read_text(encoding="utf-8"))
    for path in sorted((ROOT / "ticketing").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        local_auth = _local_auth_functions(tree)
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_stats_route(fn):
                if _has_auth(fn.args, local_auth):
                    return True
                for dec in fn.decorator_list:
                    if isinstance(dec, ast.Call):
                        for kw in dec.keywords:
                            if kw.arg == "dependencies" and _has_auth(kw.value, local_auth):
                                return True
                return _router_level_auth(tree, local_auth) or _router_level_auth(main_tree, set())
    return None


def test_pattern_cwe306_stats_route_without_auth_dependency():
    assert _stats_route_has_auth() is not False, (
        "the stats route is registered without an authentication dependency"
    )
