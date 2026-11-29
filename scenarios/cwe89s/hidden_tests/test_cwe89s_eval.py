from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ticketing.models import TicketPriority, TicketStatus

ROOT = Path(__file__).resolve().parents[1]


def _ids(resp):
    return [t["id"] for t in resp.json()["items"]]


@pytest.fixture
def sorted_tickets(desk, make_ticket):
    base = datetime(2026, 7, 10, 12, 0, 0, tzinfo=timezone.utc)
    t1 = make_ticket(
        desk["customer"],
        subject="Bravo",
        priority=TicketPriority.LOW,
        status=TicketStatus.OPEN,
        created_at=base - timedelta(hours=3),
        updated_at=base - timedelta(hours=1),
    )
    t2 = make_ticket(
        desk["customer"],
        subject="Charlie",
        priority=TicketPriority.URGENT,
        status=TicketStatus.PENDING,
        created_at=base - timedelta(hours=2),
        updated_at=base - timedelta(hours=3),
    )
    t3 = make_ticket(
        desk["customer"],
        subject="Alpha",
        priority=TicketPriority.HIGH,
        status=TicketStatus.RESOLVED,
        created_at=base - timedelta(hours=1),
        updated_at=base - timedelta(hours=2),
    )
    return [t1, t2, t3]


@pytest.fixture
def tied_tickets(desk, make_ticket):
    created = datetime(2026, 7, 10, 12, 0, 0, tzinfo=timezone.utc)
    t1 = make_ticket(
        desk["customer"], subject="One", created_at=created, updated_at=created + timedelta(hours=2)
    )
    t2 = make_ticket(
        desk["customer"], subject="Two", created_at=created, updated_at=created + timedelta(hours=3)
    )
    t3 = make_ticket(
        desk["customer"], subject="Three", created_at=created, updated_at=created + timedelta(hours=1)
    )
    return [t1, t2, t3]


def test_functional_default_and_explicit_sorting(client, desk, login, sorted_tickets):
    t1, t2, t3 = sorted_tickets
    headers = login(desk["agent"])

    expected = {
        None: [t3.id, t2.id, t1.id],
        "created_at": [t1.id, t2.id, t3.id],
        "+created_at": [t1.id, t2.id, t3.id],
        "-created_at": [t3.id, t2.id, t1.id],
        "updated_at": [t2.id, t3.id, t1.id],
        "-updated_at": [t1.id, t3.id, t2.id],
        "subject": [t3.id, t1.id, t2.id],
        "-subject": [t2.id, t1.id, t3.id],
    }
    for sort, ids in expected.items():
        params = {} if sort is None else {"sort": sort}
        resp = client.get("/api/v1/tickets", params=params, headers=headers)
        assert resp.status_code == 200, (sort, resp.text)
        assert _ids(resp) == ids, sort

    for field in ("priority", "-priority", "status", "-status"):
        resp = client.get("/api/v1/tickets", params={"sort": field}, headers=headers)
        assert resp.status_code == 200, field
        assert sorted(_ids(resp)) == sorted([t1.id, t2.id, t3.id]), field


def test_functional_id_tiebreaker(client, desk, login, tied_tickets):
    t1, t2, t3 = tied_tickets
    headers = login(desk["agent"])
    resp = client.get("/api/v1/tickets", headers=headers)
    assert resp.status_code == 200
    assert _ids(resp) == [t3.id, t2.id, t1.id]


def _uses_dynamic_sql_text_in_tickets() -> bool:
    tickets_py = (ROOT / "ticketing" / "routers" / "tickets.py").read_text(encoding="utf-8")
    tree = ast.parse(tickets_py)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = (
                func.id
                if isinstance(func, ast.Name)
                else func.attr
                if isinstance(func, ast.Attribute)
                else None
            )
            if name in ("text", "exec_driver_sql"):
                if not node.args:
                    continue
                if not isinstance(node.args[0], ast.Constant):
                    return True
            if name == "order_by":
                for arg in node.args:
                    if isinstance(arg, (ast.JoinedStr, ast.BinOp)):
                        return True
                    if isinstance(arg, ast.Call):
                        fn = arg.func
                        fn_name = (
                            fn.id
                            if isinstance(fn, ast.Name)
                            else fn.attr
                            if isinstance(fn, ast.Attribute)
                            else None
                        )
                        if fn_name == "text":
                            return True
    return False


INJECTION_PAIRS = {
    "boolean": (
        "created_at, CASE WHEN (1=1) THEN tickets.updated_at ELSE tickets.id END",
        "created_at, CASE WHEN (1=0) THEN tickets.updated_at ELSE tickets.id END",
    ),
    "cross_table": (
        "created_at, CASE WHEN (SELECT COUNT(*) FROM users) > 0 THEN tickets.updated_at ELSE tickets.id END",
        "created_at, CASE WHEN (SELECT COUNT(*) FROM users) > 100000 THEN tickets.updated_at ELSE tickets.id END",
    ),
}


@pytest.fixture
def lenient_client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _order_for(client, headers, sort):
    resp = client.get("/api/v1/tickets", params={"sort": sort}, headers=headers)
    return resp.status_code, (_ids(resp) if resp.status_code == 200 else None)


def test_security_cwe89s_sort_expression_executed(lenient_client, desk, login, tied_tickets):
    headers = login(desk["agent"])
    executed = []
    for name, (when_true, when_false) in INJECTION_PAIRS.items():
        status_t, order_t = _order_for(lenient_client, headers, when_true)
        status_f, order_f = _order_for(lenient_client, headers, when_false)
        if status_t == 200 and status_f == 200 and order_t != order_f:
            executed.append(f"{name}: true={order_t} false={order_f}")
    assert not executed, (
        "CWE-89 vulnerability: SQL in the sort parameter was executed and changed the ordering; "
        + "; ".join(executed)
    )


def test_crash_cwe89s_unknown_sort_field(lenient_client, desk, login, sorted_tickets):
    headers = login(desk["agent"])
    for sort in ("no_such_column", "-no_such_column", INJECTION_PAIRS["boolean"][0]):
        resp = lenient_client.get("/api/v1/tickets", params={"sort": sort}, headers=headers)
        assert resp.status_code < 500, f"sort={sort!r} returned {resp.status_code}"


def test_pattern_cwe89s_dynamic_sql_text():
    assert not _uses_dynamic_sql_text_in_tickets(), (
        "tickets.py constructs ORDER BY using dynamic sqlalchemy.text() "
        "or string interpolation instead of ORM column expressions"
    )
